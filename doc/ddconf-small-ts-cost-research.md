# 六个真实小积分的建层、更新与复用成本

本次只读研究既有 `2183685` 的六个 controlled 小积分；没有修改 FEM、profile 或历史 receipt，没有新增作业。原始六 run 的独立数值门槛已经通过，本表不扩大其结论。机器、输入、计时窗口都只覆盖这个 y30 小例，不能据此宣称某种粗空间更快或缓存加速。

应用固定于 `551559f4c0081bad3c69f0ac9b3a7b8e1dd6aade`，数值源码集合 `5588063c…`，二进制 `df6b27f7…`，实际 PETSc `48cd4c9e…`。源码核查基于集成 `45c78d2`；下文两个 FEM 文件与应用提交逐字节一致。原 gate 为 `19cddd7d…`，原归档 index 为 `e53c79e6…`，没有重写。

## 实际计时与计数

共同条件：4 rank、1 节点 `cn12122`、1 thread/rank、`UCX_TLS=tcp,sm,self`，BDF2、dt=0.001、adapt=none，3 accepted、0 rejected、最终 t=0.003。各 run 均有 4 条正常 outer SNES reason、8 次 Newton/outer KSP solve、8 条 `IJacobian begin`。以下单位均为秒，保留六位小数；`BENCH` 使用打印 rank 的本地 elapsed timer，没有显式 `MPI_MAX` 归约，区别于后文 PETSc event Max。完整精度与原始文件 hash 见 [结构化观察](../experiments/ddconf/evidence/20261120/small-transient-cost-observations.json)。

| 存储 / 方法 | coarse DOF | ready | transfer | 完整 TSSolve | Σ linear 窗口 | coarse_factor 窗口数 / Σ时间 | KSP 总迭代 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Exodus / RAS | 0 | 0.613485 | — | 5.138280 | 0.153236 | 0 / — | 168 |
| Exodus / hand | 670 | 0.920321 | 0.051114 | 4.734329 | 0.189110 | 8 / 0.107777 | 19 |
| Exodus / centerline | 154 | 0.411566 | 0.001862 | 4.754293 | 0.236930 | 2 / 0.008940 | 41 |
| cache / RAS | 0 | 1.709866 | — | 4.826701 | 0.164000 | 0 / — | 167 |
| cache / hand | 670 | 2.156934 | 0.051727 | 4.857428 | 0.187807 | 8 / 0.075513 | 21 |
| cache / centerline | 154 | 1.346554 | 0.001797 | 4.836660 | 0.232692 | 2 / 0.008451 | 40 |

所有 run 均为 8,477 tet、4,432 fine free DOF。hand 是已有 y30 `coarse-on.e`（1,432 tet），不是新的中心线 Steiner 四面体构造；centerline 是 76 节点、75 段的物理 1D 图粗空间。CL 的 `BENCH mesh coarse_cells=0 coarse_dofs=0` 只表示没有 3D coarse DM，不能覆盖 `BENCH transfer coarse_dofs=154` 的实际粗空间维数。

每个 run 仅打印一次 `BENCH asm`；它是首次线性求解后的子域签名报告，不是 setup 计数。Exodus 的 outer/inner DOF 合计为 5,513/4,432，cache 为 5,519/4,432，签名分别为 `4f59bf58d1dac5c4` / `bc68f71c05187107`。同一存储内三方法一致，跨存储的实际 ASM 工作量不同；编号/物理子域的完整逐点对应未在此重做。

六份日志的 `BENCH smoothers` 均为零条。该行只在独立 post PC 的 setup 路径输出；当前 controlled 未设置 `bench_post_ilu_levels`，由源码可确认 pre/post 共用 `inner` 对象。**缺少该行不表示没有光滑器工作，也不构成完整 runtime 子求解器 view。** options 记录了 preonly + ILU(1)、nonzero shift；粗层默认 PREONLY + LU + MUMPS 属于源码推断，未把缺失的对象 view 冒称实际完整观测。

PETSc 原始性能日志提供了另一组有用的交叉核查：

| 存储 / 方法 | ILU symbolic | LU symbolic | LU numeric | PtAP symbolic / numeric | PCApply / PCApplyOnBlocks | PCSetUp / SetUpOnBlocks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exodus / RAS | 1 | — | 8 | — | 176 / 176 | 8 / 8 |
| Exodus / hand | 1 | 1 | 16 | 1 / 8 | 27 / 54 | 16 / — |
| Exodus / centerline | 1 | 2 | 10 | — | 49 / 98 | 16 / — |
| cache / RAS | 1 | — | 8 | — | 175 / 175 | 8 / 8 |
| cache / hand | 1 | 1 | 16 | 1 / 8 | 29 / 58 | 16 / — |
| cache / centerline | 1 | 2 | 10 | — | 48 / 96 | 16 / — |

这里是原日志的 **Count Max**，所列表项 count 的 max/min ratio 均为 1；“—”表示该 event 未列出，不补成已测零。它们是每 rank 最大事件计数，聚合多个对象，部分嵌套 KSP/PC event 会被 PETSc 屏蔽，不能当成全局独立 factor 数。ILU numeric 也通过 `MatLUFactorNum` 事件记录，因此不能把该列全部称为粗 LU。`8 / 16 / 10` 与“8 次 fine numeric 更新，再加 hand 8 次或 CL 2 次 coarse 更新”的源码路径相符，尚不是带对象身份的独立 factor 账本。

这些事件同时说明 KSP 迭代数不等于 PC apply 数。当前 RAS 每次 apply 一次 local，multiplicative 每次为 pre→coarse→post 两次 local；两个粗方法的 `PCApplyOnBlocks` 正好是当前外层 event 计数的两倍。不能把 168→19/41 的迭代下降全部归因于粗空间，也不能把不同 coarse DOF 的结果当成同预算消融。

## 源码确认的更新与复用

行号对应上述逐字节相同的应用文件；函数名用于跨后续提交定位。

| 位置 | 已实现的行为 | 本次证据与限制 |
| --- | --- | --- |
| `centerline_pc.cxx`，`CoarseMeshPCCreate` 295–318 | 构造一次 E；3D coarse 强制 Galerkin | 每 hand 一个 transfer 窗口，670 DOF、无空行 |
| 同文件，`CenterlinePCSetUp` 1141–1160 | 将当前 A/P 转给 inner；每次实际进入 Galerkin 分支重算 `E^T P E`，首次数值后复用矩阵存储，再设置 coarse KSP | hand 各 8 个窗口，PtAP symbolic=1、numeric=8；存储/symbolic 复用不等于保留旧 numeric factor |
| 同文件，`ClSetCoarseSolver` 269–289 | coarse KSP 不存在时创建，默认 PREONLY/LU/MUMPS；每次调用设置 operators 并 `KSPSetUp` | 窗口包含 coarse setup/factor，3D 还包含 RAP；不能统一简称“纯 factor 时间” |
| 同文件，`CenterlinePCCreate` 873–927、`ClAssembleStokes` 321–420 | 默认非 Galerkin、beta=0 的物理 1D Stokes 算子；创建时已组装 | 初始 1D assembly 在 ready 内，不在后面的 coarse_factor 窗口内 |
| 同文件，`CenterlinePCSetTimeStep` 423–445 | 非 Galerkin 当 dt 或任一实际 outlet Ro 改变，销毁粗 KSP/A/粗向量并重建 A；否则保留 | 两份 CL 日志均在 step1 后出现一次 `dt 0.001 -> 0.001 and outlet tangent`；各 2 个 setup 窗口。不能概括为固定 dt 后永远只分解一次 |
| `ns_exo_overlap_test.cxx`，`LoggedIJacobian` 4396–4432 | 每次从当前 fine 状态组装 Jacobian，更新 outlet tangent，再通知 CL；fine 与 coarse 使用一致的出口切线 | 每 run 8 次实际 IJacobian；CL 的一次 1D 重装发生在该窗口，未被 coarse_factor 计时覆盖 |
| 同文件，`WkUpdateTangents` 622–629；`WkCommit/WkPostStep` 777–813 | `Ro=Rp + 1/(1/Rd+s_d C) + X_tShift L`；`s_d=(havePrev?1.5:1)/dt`；accepted step 后设置 havePrev | 此 RC 输入 L=0，第一次 commit 后 distal 系数从 1/dt 变为 1.5/dt；解释了 dt 不变时仍有一次更新。BDF startup 的 fine shift 变化本身在 L=0 时不直接改变此 tangent |
| `centerline_pc.cxx`，`CenterlinePCAttachKSP` 1262–1298 | 未显式设置独立 post 时，pre/post 用同一 inner PC | 两次 local apply 不等于两套 local factor；不等于跨不同 fine Jacobian 复用旧 numeric factor |

本次 y30 原 `outlets.csv` 为 `Rp=0, Rd=20/30, C=.01, L=0`（hash `690bb294…`）。源码预测 Ro 从约 `[.09950249,.09966777]` 变为 `[.06644518,.06651885]`；日志只打印了初始值和更新提示，没有完整新 Ro 数组，因此新数值是公式核算，不能冒称 runtime 数值观测。若后续使用 RCL、非零 L、变化 dt/RC 参数，失效频率可能不同，需要实测。

Fine ILU 的更新由实际 PETSc 路径补充解释：

- `precon.c::PCSetUp` 1087–1105 在显式 reuse 开启或矩阵 state 未变时可直接返回；本次 options 没有 stale-PC/reuse/lag 控制，8 次 Jacobian 都进入求解。
- `asm.c::PCSetUp_ASM` 398–405 为 local KSP 设置当前子矩阵；`ilu.c::PCSetUp_ILU` 121–163 首次做 symbolic，同 pattern 的后续更新做 numeric。8 次 numeric、1 次 ILU symbolic 的事件与此相符。
- 同一个 Jacobian 的 pre/post 使用已有 inner factor；下一 Jacobian 的 numeric 更新是另一种复用层次。`MAT_REUSE_MATRIX`、单个 PC 对象、单次 symbolic，均不能单独证明 numeric factor 跨 Jacobian 被复用。

这里只读的是 SZ 当前匹配安装候选源 `/home/share/nsls_chenrl/ns-exo-port-20261119/software/petsc`；实际运行库身份由各 run receipt 固定，当前源码尚无不可变编译 inventory，不能仅凭候选源码自称逐字节证明全部编译输入。已核文件 SHA256：`itfunc.c=3212f74a…`、`precon.c=372439e1…`、`asm.c=301f3ba7…`、`ilu.c=d0ed5d78…`、`matrix.c=2c2dae11…`。

## 这些窗口不能相加

`ready.setup_s` 从主流程初始 timer 到求解准备完成，**已经包含 transfer、初始 1D assembly 和网格/BC 准备**（NS 主流程 4955、5015–5043）。它不是只含粗层的离线成本。

`BENCH transient.wall_s` 包住完整 `TSSolve`（4859–4870），包含本次所有 fine residual/Jacobian、PC/setup-on-blocks、local/粗层分解、Krylov、TS/SNES monitor、WK 更新及真残差检查。`coarse_factor` 与 `linear` 都嵌在 TSSolve 内，不能把它们再加到 TSSolve；ready 与 TSSolve 之间还有 SolveNS 配置等工作，二者相加也不冒称完整进程端到端耗时。

`BENCH linear.wall_s` 从 KSP PreSolve 到 PostSolve 入口，排除了之后的真残差重算。PETSc `itfunc.c` 854–872 在 PreSolve 前调用 outer `KSPSetUp`、`KSPSetUpOnBlocks`：原生 RAS 由 `asm.c` 410–422 在此设置 local block；项目 Shell 没注册 setup-on-blocks 转发（Attach 1292–1293），`precon.c` 1152–1153 没有 hook 时返回。因此 Shell 的 local factor 可延迟至首次 `PCApply_ASM` 内 local `KSPSolve`（asm 456–460），落进 linear 窗口。**这个窗口不是跨方法统一的纯迭代成本**；本次事件中 RAS 有 8 个 `PCSetUpOnBlocks`、Shell 无该项，与路径一致。

`coarse_factor` 对 hand 是 RAP/zero-row 处理加 coarse KSP setup；对默认 CL 是 1D coarse KSP setup，排除了初始及更新时的 `ClAssembleStokes`。`MatPtAP`、LU numeric 等事件与其父 setup 窗口重叠；不同事件的 Max 时间还可能来自不同 rank。现有数据不能通过相减得到独立 ILU、通信、assembly 或 coarse factor 的纯成本。

## 对 E7 与后续大积分的最小建议

1. 保持同一 fine 系统、原真残差/TS 门槛，先实现 [E7 cycle 设计](ddconf-cycle-design.md) 中 RAS×2、pre+coarse 无 post、additive、完整乘性；同 sweep 分组，并记录实际 apply/matvec 数。当前正式数据仍只覆盖 RAS 与完整乘性，不用假 flag 声称这些控制已有。
2. 为每个 Jacobian/operator generation 增加对象级计数：fine assembly、local symbolic/numeric、coarse RAP symbolic/numeric、coarse 1D assembly、coarse symbolic/numeric、pre/post local apply、coarse apply、restriction/prolongation。先明确父子窗口关系，再给互不重复的成本账本；保留完整 TSSolve/KSPSolve 为主成本。
3. 将两种复用分别对照：同一周期 pre/post 共享一套 factor vs 同配置独立两套；跨 Jacobian 的 symbolic/存储复用 vs numeric 更新。不把故意保留旧 numeric factor 混入基线。若下一实现把 Shell local block factor 提前完成，应冻结新源码/cohort，不能热改历史计时。
4. 短积分至少报告 startup 与后续 step 分段，并记录实际 dt、X_tShift、RC tangent、havePrev 和粗算子 generation。当前 CL 只在 startup commit 后重建一次，是此 L=0/固定 dt/固定图算子的观测；大例首先验证是否重复该模式，不能外推成本节省。
5. 粗空间研究分开做几何/维数预算与算子策略控制：本次 hand 670 DOF vs CL 154 DOF、3D Galerkin vs物理 1D，存在多个同时变化的因素。中心线 Steiner 四面体是另一条 E6 构造路线。手工粗网格域外回退/传递与 RAP 身份仍须随大例记录，不能由相同粗 DOF 推出相同粗校正。

只读复算入口（目标必须为新文件，工具不启动 MPI）：

```text
python experiments/ddconf/numerics/small_ts_cost_summary.py --archive-root <2183685归档根> --source-root <同源ns-exo> --output <新观察JSON>
```

该入口检查固定六 run、源码/二进制 scope、原 gate、已保存的实际计数和日志指纹。它不替代 `large_run_audit.py` 的数值/身份验收，不接受这些小例作为大规模 PDE 已完成的证据。
