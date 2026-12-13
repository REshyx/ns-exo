# ns-exo 新实验执行记录

本记录只收录本轮在 ns-exo 新写代码、新生成输入或新提交的作业。`work*` 只作为实现参考，不导入其数值结果。开发检查、资源探针与正式科学数据分别标记；只有合并版本、不可变输入、匹配的 build receipt 和公共入口验收通过后，数据才进入正式汇报。

## 2026-11-19：并行实施与基础缺陷定位

三个独立 checkout/分支分别实现公共入口、双节点适配和 E0–E2。集成分支 `codex/ddconf-integration` 已合入入口与构建指纹、不可变 campaign 克隆、分阶段 E3/E5 执行器及 szcs 平台适配。数值分支仍在验证后合并，未将调试数据标为正式结果。

入口、构建指纹、输入冻结、campaign 和平台独立检查均在 Linux Python 中通过。检查覆盖失败结果保留、不覆盖运行、外部参数/输入变化、二进制或 PETSc 错配、未知残差、未完成时间积分及批次失败继续。公共入口记录配置前缀与 `ldd` 实际选中的 PETSc，避免使用另一个安装的同名库。

### 平台探针

szcs 开发根目录：
`/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-platform-dev-20261119/probe-bootstrap/`。

| 新作业 | 范围与结果 |
| --- | --- |
| 2180098 / 2180122 | 原生 HMPI Donau PLM 未启动成功，保留失败证据。计算节点有 drun；不能将问题归结为全局缺少 drun。 |
| 2180125 / 2180156 | rsh 两节点 collective 正确，rank 在作业 cgroup 中，但 generic cpu 资源给出的亲和范围很宽。作为启动诊断，不作为性能隔离证明。 |
| 2180167 | PMIx step 明确拒绝 generic cpu 资源的核心亲和选项。 |
| 2180172 | 改为 typed `core=1` 后，直接 drun PMIx 两节点成功。 |
| 2180192 | 完整 `submit.py → launch.sh → drun PMIx → rank wrapper → collective → collector` 通过；4 rank、2 host，各 2 rank，MPI 初始化后独立物理核，Allreduce=6，4 个 rank 均有运行期采样。 |

默认启动采用 typed core + PMIx。作业的 cpuset 控制文件读取被站点拒绝，证据保留 EACCES、可读 `/proc` CPU masks 和 job/step cgroup 路径；性能实验需明确记录独占策略。这些小探针不建立 Navier–Stokes 可扩展性结论。

### E0 开发检查

数值开发根目录：
`/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-agent-numerics-20261119/`。

新单 rank 作业 2180260 在单位立方体 n=3 上通过稳态 P2–P1 制造解的首个检查：
`u=(y(1-y)z(1-z),0,0)`、`p=0`、`nu=0.1`，精确流量 `1/36`。
速度 L2 误差约 `5.61433e-4`、压力 L2 误差约 `3.63358e-4`、出口流量 `0.0276920`、流量相对偏差约 `0.3086%`、守恒误差约 `2.5e-16`、Jacobian 方向差分相对误差约 `1.15e-8`。这是单分辨率开发验证，尚不代表收敛阶或瞬态/RC 正确性已完成。

PMIx 双 rank 新作业 2180281 能完成同一问题；发现直接调用原有 L2 统计在含 halo 的并行网格上与串行不一致，正在检查并改为只积分 owned cells。相关旧统计不用于并行误差比较。

常数压力方向诊断还表明：固定绝对 traction 时 `J*(0,1)` 非零，压力块常数模与完整 Schur 常数模不同。正在验证并纠正 field 上不适用的精确 nullspace hint。

### E1 开发检查

TetGen 1.6 adapter 在受控 PLC 上分别控制普通内部点、中心线点和同点集约束边。检查体积、单元质量、点集与边保留。除常规箱体外，新增必须通过的负对照：13 点的内部三角双锥，其轴边在不约束时不存在；约束后该边出现，点集和体积不变。开发结果为 31 / 32 个 tetrahedra，证明代码确实传递了边约束，不能据此宣称迭代或患者几何效果更好。

### E2 开发检查与修复门槛

n=7 fine / n=3 independent coarse 的同一 fixture：新串行作业 2180212 的压力常数与仿射误差约 `2.22e-16 / 8.88e-16`；四 rank、两节点未通过。定位日志未报告 owned 顶点或 wrap 界面遗漏，不能用几何定位成功代替代数传递检查。

失败矩阵新导出作业 2180245 的原始文件保留在 `runs/ddconf/e2-debug-np4/transfer-*.bin`。独立 stdlib 二进制审计得到：矩阵 1268×100，512 个压力行中 270 行和为 1、242 行和大于 1（86 行为 2，2 行为 3）；未见压力/速度列串扰。不能通过行归一化来恢复被污染的仿射再现。

根因候选为 generic interpolator 遍历 halo 单元，向其他 rank 拥有的行插入不同局部 NEAREST 支撑，留下非零列并集。修复分支 `codex/ddconf-owned-transfer` 保留 PETSc 基函数与定位算法，只允许行拥有者写值，仍保留远程列。必须在相同 fixture 上做旧路/新路、1/2/4 rank 及多节点再现检查后才能合并并进入 E3。

独立检查命令：

```bash
python3 verify/analyze-ddconf-transfer.py /absolute/path/to/transfer
```

该工具自行读取实际 P、coarse/expected/actual vectors 与 field IS，重新计算矩阵乘积，不调用 PETSc 测试函数；失败退出非零。当前只接受 real-double/int32 的 PETSc binary，其他格式显式拒绝。

## 后续执行顺序

1. 完成 E0 的 owned 积分、两个分辨率与压力约束语义；完成 E2 并行回归。
2. 合并数值修复并在两平台冻结独立 campaign checkout，从合并源码强制重编译，公共入口重跑 E0–E2。
3. 重跑 E3 小几何五方法和患者 medium 基础对照，再进行 Fine1 固定网格扩展。E5 分开记录 setup、冻结线性系统与时间积分。
4. 先审计入口全覆盖、BC 数据复制内存、实际网格与自由度，逐步提升 szcs 进程数。现有 Fine1 是 4,695,495 tetrahedra，不当作已经超过 Liu 表中规模的新大网格。

## 基础开发验收闭合与正式 campaign 准备

E0 新作业 2180363/2180364/2180365 在 1/2/4 rank 上使用非零压力 `p=1-x`：n=3→5 的速度 L2 为约 `5.61433e-4→1.25879e-4`，阶约 2.92698；压力 L2 为约 `3.63358e-4→5.87400e-5`；流量偏差 `0.308642%→0.04%`，守恒小于 4e-16。owned 积分覆盖 162/750 个实际单元；解按坐标、分量匹配后的差小于 1.34e-15。生产 traction/Dirichlet/RC 六路 nullspace 前后检查也完成：移除 field hint 不改变这些 ASM 冻结系统的 Jacobian 或真残差，完整 Schur 均不具有常数压力零模。这不是 RC 独立 ODE 精度证明。

E2 根因已复核到 pinned PETSc `plexgeometry.c`：分布式 DMPlex hash 在约 1033–1053 行跳过 PointSF leaf cells，非 hash 路径也跳过 halo；NEAREST 原地改变坐标。owner-row 过滤仅解决外 rank 行污染。包含本地 owned+halo 的独立 COMM_SELF 搜索将 221 个移动点降至 41 个，仍因 halo 一层不覆盖所有 fine owned 顶点而失败（新作业 2180493 保留）。

最终 P1 路径逐个 owned 顶点求物理重心坐标、保留原 coarse 全局列号及真实 BC；对本地仍移动的点，以各 rank coarse bbox 路由并批量查询远程精确支撑。它不增加 coarse overlap 或修改原网格 SF。2180547/2180548/2180549 分别在 1/2/4 rank（4 rank 为两节点）通过：常数误差约 2.22e-16、压力仿射约 1.11e-15、显式无粗边界约束的速度仿射约 8.88e-16。两种 BC variant 的固定 coarse 非仿射模式跨分区差小于 4.72e-16。np4 的 41 个移动点经 109 个候选请求全部补回，最终 512 个 owned 点无投影；独立二进制乘法也确认 512 个压力行和全部为 1。

新增边界探针 2180555/2180559 验证空 coarse 进程、零查询进程仍服务、BC 列 -1、远程列及全空 collective；全局 coarse 域外点保持候选并明确 unresolved。通信统计分开记录应用载荷、bbox/counts 逻辑字节及通信 walltime，不宣称通信最优。正式验证路径目前限定 vertex P1/TET4；高阶 generic 仅作为显式诊断，不自动纳入已修正的结论。

公共入口完整 smoke 在独立 checkout 完成，campaign `public-smoke-v1`：2180551（E0，4 rank 两节点）与 2180552（E1）均通过、role=validation、formal_accepted=false。构建和每个 solver child 的 `ldd` 实际 PETSc 哈希一致，输入、源码及冻结二进制前后不变。真实使用发现并修正 tool name 后参数被 argparse.REMAINDER 吞掉的问题；正式命令现在可直接按 README 调用。

Fine1 全入口只读审计确认 1,010,795 节点、4,695,495 单元；四入口 138/113/111/93 个节点均精确覆盖，零向量全部在 rim。当前双精度/int32 BC 数组 payload 为 69,838,260 bytes/rank；512 rank 合计约 35.76 GB，仅是 BC 数据，不包括网格、矩阵、因子或库。基准新增 Linux 各 rank RSS high-water 记录；其和不是同时刻节点峰值，可能重复计算共享页。

离线 red-refine 工具已通过真实 Dawn netCDF 和 Exodus C API 的小案例回归（6→48 正 tetrahedra、8→27 共享节点、边界、P1 场和通量保持）。37,563,960 tetrahedra 目前仍是 Fine1 一次细化的计划数；实际大生成、节点、free DOF 与 PDE 验收仍需在分配内执行。均匀细化提高分辨率，不增加解剖分支复杂度。

## 2026-11-19 22:10（UTC+8）：正式 pilot 闭合、输入准入与第二轮冻结

以上记录保留当时的开发状态。正式 E0–E2 的本轮验收现已闭合，见
`ddconf-formal-results.md`。三个独立分支均已合入 `codex/ddconf-integration`；
随后再次并行分工，分别负责大输入统一入口、szcs 传输与资源适配、实际 runtime identity。
原始 work* 不作为任何正式数据来源。

- szcs v3 正式 cohort 源码 b153f7c；MMS 2180714、构造 2180715、P1/TET4 传递
  2180718/19/20 全部通过。压力辅助回归原失败 2180716 原样保留，显式
  right/unpreconditioned、同数值源码与同门槛的新作业 2180783 通过。
- y30/y65 与 medium P16 的新冻结系统对照已完成。小网格全部收敛但尚无计时优势；
  medium 的 RAS 600 次未达标，手工/中心线/ParMMG 为 6/15/58 次达标。
  小型审计已入 `experiments/ddconf/evidence/20261119`，包括各方法准备时间与失败状态。
- wrap centroid 的 partial-hit `NONE` 映射缺陷已独立复现并修复为 `REMOVE`，
  实际 PETSc 探针 2180877 通过。v3 原数据不热改；最终性能排序须用修正版本重跑。
- 原 Fine1 P32 已完成：RAS 600 次不达标；手工准备 533.687 秒后，在 assembly 完成前
  达到 600 秒墙钟上限；中心线 21 次通过；ParMMG 30 次 breakdown，真残差不达标。
  P128 作业 2180853 连续在 BC 广播路径发生 HUCX UD timeout，未进入网格/求解阶段。
  只停止该自有作业，保留原始证据；后续以独立 128 rank 通信探针定位传输配置。
- 大生成 2180821 已通过：7,183,990 点、37,563,960 四面体，975,748,264 bytes，
  SHA256 `585d00735179fd10571905bbf3bc0200b178e17a33c5521bfb4f1c92fb1094fe`。
  体积和所有入口通过；首次严格生成 2180703 遇原始 off-inlet NaN 失败，原样保留。
  新生成显式复现现有 runtime 的 off-inlet 非有限值归零语义，入口非有限值始终拒绝。
  BC 闭包六文件与原输入逐字节相同。拓扑派生 23,151,328 free DOF 仅为预测，未冒充 PETSc 测量。
- 普通可调度资源上限采用 450000 MB / 592 cores，另存物理总量、huge page 和 OS reserve；
  P128 大输入先申请 384 GiB，BC payload 约 58.37 GiB，求解阶段其他内存仍待测量。
- 大输入 v5 独立冻结源码 875ec1a，新构建 binary SHA256
  `225cb6b2f95aa4d99a7f760ed4a9fe3f0ff7468b7c8d4f2ea01e20ef41ccb379`；
  wrap 修复后 E2 2180999 通过。E0 2180997 在原门槛下回归中。
  P128 正式 mesh phase 尚未提交，先等待已验证的传输配置与新 runtime 证据接口合并。
- Dawn v4 的 23277751/52/55/56 仍为 Priority 排队，未把排队状态写成通过。
  降低 walltime 的尝试被 Slurm TimeMin 约束拒绝，作业配置保持原值。

22:12 追加：实际 runtime identity 与平台逐 rank transport capture 已合入 ac1b987，
targeted runtime、campaign 和 19 项 platform checks 全通过。旧 v3 数据的数值验收保持，
未记录的实际 transport 标 unknown，重复计时不合并。通信作业 2181149 在单节点
128 rank、显式 `UCX_TLS=sm,self` 下，对 1 MiB / 24,259,080 / 172,415,760 bytes
三组 MPI_DOUBLE 广播逐值检查通过；后两项对应旧/新 Fine1 BC 坐标数组大小。
默认配置探针 2181148 在 1 MiB 即复现 RoCE UD timeout，保留为独立平台失败。
共享内存配置有严格单节点 guard，不能用于多节点扩展。

Dawn 在确认只有自有 pending E1/E2 后，将其 TimeMin 先调到 2 分钟，再将 TimeLimit
调到 5 分钟，后续 `scontrol` 已确认更新，便于 backfill；输入、源码和验收未变。
E0/压力辅助作业保持原限额。

后续顺序：合并实际 transport 环境记录和比较身份；用新冻结 checkout 显式记录已验证的
单节点传输配置，先验收 37M 网格导入/分区/边界、实际 free DOF 与内存，再推进达标线性系统。
单节点通信成功不代表跨节点成功；强扩展曲线须待跨节点传输门槛和多次达标后绘制。

## 2026-11-19 22:30（UTC+8）：Dawn 验收到齐与新构造作业

Dawn v4 四项正式作业均在 22:18 开始并完成，23277751/52/55/56 为
MMS / E2 / 压力辅助 / E1，全部 `COMPLETED 0:0`，公共入口数值与来源验收均通过。
独立 stdlib CSR 读取器在 Dawn 对两种 E2 variant 重算，512 个压力行和为 1、无跨场串扰，
常数/仿射最大误差约 2.22e-16 / 8.88e-16。小型审计入库
`dawn-foundation-v4-audit.json`；完整新证据打包哈希
`ea8e51077a0e0eee09fb9b1912410c5c2952460f4c7f2b5d17d255b3233d41a4`。

从本轮 Dawn v4 和 szcs v3 的新 MMS 导出各读取 n=3/5 的 solution、xyz、component
PETSc 向量，校验归档 SHA 后按坐标/分量匹配，不比较全局编号。数值源码集合均为
`8556fbb...`，无缺失/额外 DOF，速度最大差 2.69e-16、压力最大差 2.22e-15。
这是架构移植的正确性检查，不把不同二进制、库或缺失 transport 的计时拼在一起。
结果与每个输入文件 SHA 在 `cross-platform-e0-dof-comparison.json`。

两节点新通信探针 2181240 也已严格通过：实际 64+64 rank、独立绑核，显式
`UCX_TLS=tcp,sm,self`，三组广播均逐值检查 128 rank，384 份回执齐全且零 mismatch。
三探针的成功、失败与回放配置已入平台 evidence 目录；此轮三作业预算已结束。

v6 独立冻结源码 `ac1b987`。其 `src`、Makefile 与 PETSc 配置和 v5 `875ec1a`
逐文件一致，显式 `verified_binary_reuse` 保存原编译身份与此次 copy+audit 身份；
公共 build receipt 验证通过，二进制仍为 `225cb6b...`，未伪称再次编译。
build receipt SHA256 `3fea495e6694d5b5fb86db22b6f41a79671811a146f2f73eec2e37846ea6ee78`。

新 37M 构造作业 2181350 已提交：单节点 P128，3072 MiB/rank、384 GiB、1800 秒；
显式 `sm,self`，执行时再次验证 MemAvailable 与普通可调度上限。
其范围仅为 `phase=mesh`：实测导入/分区、BC/离散化、实际 free DOF 和 RSS，不进入
linear，不当作 PDE 成功。与仍在回归的 MMS 2181271 并行执行，各自保留验收状态。
后续 PDE linear 资源与时间预算待新 mesh 实测后审查。

root 另准备修正源码上的 y30/y65 五方法各三次重复，共 30 child，P4 单节点、
controlled、显式 `sm,self`；preview、14 文件闭包与 build receipt 预检通过，尚未提交。
跨节点 P256 的 TCP 计划只作 preview，实际 free DOF / RSS / 时间门槛保持待定。

22:46 追加：v6 单 rank MMS 隔离作业 2181442 已正式通过，parent 110.327 秒，
n=3/5 各三次 Newton 收敛、L2 阶 2.92698，原 inner 300 秒门槛未改。
四 rank 的 2180997/2181271 n5 超时仍保存；新旧编译命令逐字相同，全部四 rank MMS
均非独占，请求的节点/亲和及其他负载差异尚不足以给出确定原因。不得将超时归为
已证明的数值退化或网络故障。新 compact audit 已入 `new-source-mms-isolation.json`。

据同源 MMS 单 rank 与新 E2 的验收，post-wrap 小几何正式重复批次 2181690 已提交：
y30/y65 × 五方法 × 三次，共 30 child；P4 单节点独占、2 GiB/rank、1800 秒 allocation、
每 child 120 秒、controlled、显式 `sm,self`。仅比较此新 source/binary/runtime cohort。
此前 preview/release/脚本哈希保持，未覆盖任何 v3 数据。

E6/E7 两份细致源码研究已分别合入，明确实际可执行功能与未来接口；下一仪表分支
只补准确可界定的构造时间和 HWM，不改变数学/分区算法，也不修改正在运行的 v6。

## 2026-11-19 23:05（UTC+8）：重复对照闭合与大构造超时

2181690 已 `SUCCEEDED 0`，cn12055、exclusive=true，30/30 子实验正式验收。
独立复核全部日志、有效选项、配置、真残差、冻结 binary/依赖/输入前后 hash、
runtime 与 RAS 参照通过，十组各三次同政策重复。两小例迭代下降稳定，但完整
KSPSolve 与已记非重叠阶段合计的中位数均未胜过 RAS；不用迭代数替代成本。
新 JSON/逐次 CSV/分组 CSV 已入 evidence，不与 v3 计时混用。

2181350 则按原 public1740 秒达到构造上限，调度 wall1760 秒，reported maxMem
105,989 MiB。无 OOM 或 UD 异常证据，日志仍在 CreateMesh，没有实际 free DOF，
无 SNES/TS/KSP。输入级 37M 成功与 PDE 验收继续分开，P256 linear 预案保持未提交。
完整失败、原时限和来源完整性由独立审计保留。

仪表分支已合入：干净 fresh build 和唯一验证 2181778 通过，8 条 construction stage
及 HWM 有效，8477 cells/4432 free DOF/layout 与 y30 旧路径一致。文档明确 BC
read/broadcast/grid 与 fine load/build/initial partition 为 combined，不冒称纯 IO。

实际 SZ HDF51.14.6 支持 parallel；PETSc native storage3.0.0 可保存完整拓扑、坐标与
output labels。后续先做一次写入、1/2/4 rank 读取的几何/SideSets/BC/自由度验收，
再测试显式 `bc_source_mesh` 双输入。默认 Exodus 不变，当前 frozen v6 不热改；
缓存并不消除 BC 数据按 rank 复制，也尚未证明大规模加速。不能直接用 Exodus
`interpolate=false` 再分区：当前 reader 会跳过 SideSets，后续插值不会自动补回。

23:25 追加：独立 cache converter 和显式 BC source 两分支已合并；2182312 的全部
十个子 launch 与独立准入/几何/BC/FE/J/RHS/真残差检查通过，详见 formal-results。
这一验证是小 y30、单节点、原存储/容差、无格式 fallback，没有提交大转换。
最终合并后 bc-source、frozen-compare、mesh-cache、runtime、campaign 五套 targeted
fixtures 全通过。原 v6 未改写，三个子 agent 的代码和 JSON 审计都按独立分支合入。

当前大规模后续点是 streaming-exhaustive-v1 而不是提高 toy probe 上限：独立 raw
Exodus oracle、同次转换中的 prewrite DM、一次分布式重载，二进制分桶外归并，
小 JSON 留摘要；新 schema 如实记录实际 ranks 和证明范围。具体资源/边界已写入
`experiments/ddconf/LARGE_CASES.md`，当前没有大 HDF5 cache 或成功大 PDE 点。

23:30 追加：最后集成代码 c148296 已同步两平台，Dawn/szcs 各自 fresh `ns_fem`
build 通过，数值源集合均为 `5588063c...`，SZ binary 与联合验证的 `df6b27f...`
逐字节一致。源码 clean、实际加载 PETSc 与各自配置匹配；构建审计已入
`integrated-canonical-builds.json`。最终证据入口为 `evidence/20261119/INDEX.md`。
这些是集成构建检查，不改写旧 frozen 数据，也不冒充新大 PDE 验收。

## 2026-11-20 03:25（UTC+8）：大原始准入闭合与真实小积分

当前大作业为2183395，冻结APP源码551559f、数值源码558806、binarydf6b27，
A37/B61显式EVP工具通过新小gate2183332后才使用。旧2183085因已测慢分区而
人工替换取消，保留全部中间文件、原生137/10003终态；它不是超时或PDE失败，
更没有完整原始oracle/缓存通过。各前序失败继续见20261120证据索引。

2183395的独立原始oracle已完整通过：parent3885.246s，真实N7,183,990、
E46,615,570、F76,995,540、T37,563,960、boundary3,735,240；规范E/I/L总计
82,552,396,960B、体积10.158914367482149。原始输入前后SHA一致，全部面关联、
边界唯一覆盖、标签及几何验收通过；710个私有临时项按journal成功清理，
规范数据全部保留。Euler0仅是这些计数的结果，不推断分量数或解剖环路。

同作业随后进入B61实际PETSc构造：拓扑Load至691.639715s完整完成，
其中插值593.123557s，SideSets3,735,240条全部处理；至此driver HWM约19.30GiB。
现在仍在prewrite输出阶段，后续HDF5发布、外排序、原始/转换全字节baseline均未
验收。因此实际FEM自由度继续null，P128/P256大reader、主程序构造、线性及积分
仍未标为成功。统计区分driver HWM、阶段MPI max/sum与native含页缓存的字段。

小exact-layout2183444/2183445已分别完成真实1×128、2×128缓存load/emit/sort/
全字节对照，实际tcp,sm,self与逐rank绑核通过。新metadata-only联合[128,256]
证书经公共入口选择128/256通过，未证明512拒绝。这些只覆盖8477tet小文件。

独立小APP551又完成2183685六个原controlled真实三步：RAS、3D手工实现与1D
centerline各原Exodus/cache，全部accepted3/rejected0/time.003、原KSP真残差、
四次SNES及累计计数严格通过。手工输入为packaged y30 coarse-on，不是新patient
或等预算Steiner消融。原/缓存ASM工作量5513/5519、inner均4432，末norm差仅诊断。

为核查这项差异，单独profile diagnostic_tight_ts仅联合收紧KSP/SNES四个rtol/atol，
2183754两组真实RAS三步通过：末norm差由1.413358降到1.102113e-6，
每种存储自身布局保持原值。支持该标量对求解容差敏感，不能据此证明唯一原因或
完整场相等；Q/P原%g显示精度相同也不作精确相等结论。正式controlled保持原样。
该诊断的两次pre-MPI失败2183737/2183739分别为缺sparse依赖和误用E0标签，
原记录、失败SDK和日志完整保留；新提交前已补完整import与实际公共CLI dry-run。

后续12个P128/P256首轮求解项已写入prospective计划；cache/admission/freeDOF与
各child时限在实测之前保持null。P128早期mesh可用原[128]容量证书，最终两P正式
linear/transient统一引用新的[128,256]证书和manifest。通过首轮后补预声明重复，
失败或未运行行保留，不用失败耗时作speedup分母。

## 2026-11-20 04:16（UTC+8）：大缓存转换完成，比较尚待验收

2183395 的 conversion-execution 已 passed/exit0，阶段 wall3970.730532s。
B61 的实际非重叠 CPP 窗口为 load691.639715s、stream2004.035119s、
HDF5 write1238.162927s；嵌套插值593.123557s不重复相加。
完整检查点 HWM 在 DM 销毁前为20,726,431,744B，不能替代全作业逐rank峰值。
原始 source 前后SHA585d0073保持不变；原子发布 topology.h5 为5,650,099,066B、
SHA5c05a4cb88362596ccba67b52e931b70e97ecb1f723f977599d433bc1099212b。
E/I/L共82,552,396,960B完整关闭；现已转入A37外排序，raw/prewrite全字节baseline
尚未验收。外层原生job仍在运行，不能把本阶段成功写为整个prepare成功。

独立归档含12份小receipt与38份原生/log/stat观察，root核对全部SHA及source/cache/
stream计数闭包通过，未下载mesh payload；证据见b61-v9-conversion-audit.json。
源代码与冻结APP没有热修改，旧失败全部保留。P128/P256大reader、主程序mesh、
实际free DOF、冻结linear与三步transient仍无通过数据。

## 2026-11-20 04:27（UTC+8）：正式PDE前发现稳定化张量身份问题

B/C与root独立源核确认：旧FEM用体积first-match回查单元G，并用不含DM身份的
thread_local lastVol复用。两个det(edge)=1的tet，一个边矩阵为单位阵，另一个为
diag(2,.5,1)，具有相同体积但不同的P1 ΣgradNi gradNi^T；旧逻辑可把第二个单元
错误映射到第一个G。这是可构造的确定性正确性缺陷，尚未当作实际大网格耗时或
旧标量差异的已证明原因。PETSc实际分配n+3附加constants，n+2确为cell volume；
初查中的越界猜测经独立API源码核验排除，不记录为越界缺陷。

数值agent已转独立codex/ddconf-stabilization-review，保留原G/tau/物理/容差，
研究按当前cell的9分量P0 auxiliary field直接传递G。修复后先做独立解析反例、
真实PETSc回调、多DM/多rank和稳定化Jacobian检查，再重做存储等价与小积分。
现有551小例的真残差、三步及物理J/RHS记录仍原样保留；它们证明原实现下收敛
或两存储等价，不独立证明该实现的稳定化张量身份正确，不能替代新修复门槛。

large-stream-v9-first-pass.json的12个未执行求解项已置held，原551身份及预期行
均保留；未来正式PDE使用独立新APP/数值cohort。几何prepare、A37/B61及P128/
P256 reader证明不依赖这段FEM回调，可继续复用完整原始oracle/prewrite/缓存；
当前frozen551、活跃job2183395和所有旧数据不热修改，不把几何通过当PDE成功。

## 2026-11-20 05:52（UTC+8）：修复后小积分闭合，37M读取完成待准入

2183395现已原生SUCCEEDED：完整prepare11052.090s，独立raw、同次prewrite/HDF5、
外排序及82,552,396,960B逐字节baseline全部通过。新P128reader的001/2185517因
cn12062缺失site host hook而未启动；002/2185557因节点偏好无可用节点持续PENDING，
root核owner/name/state后人工取消，原生终态与全部原命令保留。003/2185618只增加
literal !cn12062节点排除，冻结551/A37/B61没有热改，在cn12060通过真实128独立CPU、
TCP环境与闭合load/emit。reader wall763.543760s，load672.142691s，emit17.129071s，
完整owned tet37,563,960、E/I/L82,552,396,960B，每rank HWM最大557,486,080B。
此时正在外排序；尚无全两pair比较、P128 admission、主程序mesh或实际free DOF。
reader的HWM不代替含BC副本/ParMETIS/overlap/FE的主程序内存。

稳定化修复的首轮helper2185461在P4空rank坐标场lazy collective错序而超时，
失败原样保留；96649af通过所有rank预建坐标场修正，2185501的18个P1/P2/P4
正阶段及API负例通过，B独立审计已合入。新APP固定4c6568e、数值集合f623735c、
solver92332297、实际PETSc48cd4c9e，独立构建与输入复制完成，不覆盖旧APP。

新真实小TS2185581已SUCCEEDED并独立审计：RAS/hand/1D centerline各Exodus/cache，
六组均accepted3/rejected0/time.003；24次完整SNES、48次外层KSP全部满足原门槛，
没有放宽容差。hand仍有1291投影、最大snap0.032013cm，独立记录，不称严格几何
支撑或新Steiner消融通过。协议源核54个完整函数一致，但FEM整体和九个稳定化
回调有改变，因此这些是本轮新结果，不用旧551数值数据代替。

生产consumer2185605原生FAILED：七个实际MPI子项均exit0，但控制器错误期待
WK_AUDIT，真实源打印BC_AUDIT wk，导致后处理提前停止。另存readonly派生审计
已核新物理J/RHS、四own/cross原真残差、两FD、三出口与输入/库身份通过；它不
覆盖原native/gate失败。数值agent修复日志识别后将以新不可变SDK、新campaign和
新prepare完整重跑全部门槛，由root审查后唯一提交。

新的large-stabmetric-v1-first-pass.json固定修复APP与已测cache，保留P128/P256×
三方法×linear/三步transient共12行未执行项；旧551首轮计划继续held。实际准入、
最终共同manifest、free DOF及逐次资源/时限在测得或审核前不填作成功。先独立
主mesh容量，再原profile冻结线性，再对应方法/P的三步积分；失败和未执行均保留。

## 2026-11-20 06:56（UTC+8）：新数值与新validator小资格闭合，串行大准入运行

新f623生产consumer的001/2185605因控制器误读BC前缀FAILED；修正后的002/
2185701及003/2185741都因实际KML路径与NEON build不同而严格拒收，七个MPI
子项均正常退出也不覆盖整体失败。003固定cn12162仍选择SVE512/SME，说明节点名
及native72F5字符串不足以证明库或CPU同型。三份完整原件与只读数值诊断分别保留。

第四次2185813使用独立NEON profile a0c1b98c，原APP4c/f623/923/lib48和数学参数
不变，native0/0、全部七MPI及profile前后闭包通过。独立重读253份原件，物理
4432DOF的J最大差1.33226762955e-15、RHS差0、四own/cross真残差均小于原
3.41287320182e-5；两严格FD、三出口、完整入口/BC、两原profile审计闭合。
这与已独立通过的2185581六组真实三步共同构成新数值小门槛，不外推大PDE。

64KiB输出缓冲候选40a及显式独立APP控制器ac46已审查合入，未热改原A37/B61。
新895c validator的C6/2185842在固定NEON/TCP下完整SUCCEEDED，11实际MPI、
五类具体data拒绝、六current-validator操作与全部新APP4c consumer通过。
3880份原件归档，独立逐byte回放141632288B小规范流，数值/源码/库/profile
闭包通过。它只给新writer小资格，没有大I/O加速或P-specific admission。

原2185618已闭合P128 reader但仍按原4500s sort门槛执行，不延时、不取消、
不改源码。新serial resume入口d4f经过10项有界检查、真实003外层closed
metadata-only plan，以及895借旧gate拒绝的控制后，root于22:44:16Z唯一提交
2186080。它复用全部已闭合82,552,396,960B reader记录，0新MPI/0source转换，
1scheduler replica/16core/65536MiB，controller7200/native7800，sort4500/
comparison1800/admit120，全部两pair读4R=330209587840B，前后输入/源码/库
身份及module/bootstrap/native三层均须通过。两job实际同DTFS重叠，不作孤立
buffer速度比；所有旧/新部分文件保留，仍无37M admission或实际free DOF。

独立CPU/每host库SDK001已软件验证48项，但首次实际资源试验2186117在cn12104
FAILED job2：只有PMIX_RANK0..3，无LOCAL变量，四worker均在LOCAL入口拒绝；
原rank绑定core0..3/TCP/cgroup仍有原件，不能称整个launcher/CPU观察通过。
sysfs cpuset逐rankEACCES按unknown记录，不能冒称混CPU或已核内核隔离。没有
执行ns_fem/PDE、没有改SDK001或失败。后续SDK002以明确per-host原子选举
采库witness，保留未知local_rank；CPU类别、可读cpuset、native资源合同和
最终同硬件性能资格分别验收，正式主程序前仍须实际小验证。

## 2026-11-20 07:09（UTC+8）：原P128排序如实超时，独立缓冲恢复继续

2185618于23:02:10Z原生FAILED/system10001/job1，sort-reader明确为
stage_timeout，wall4500.677708s/原stage cap4500；当时allocation仍余5504s，
不是11400s原生总时限耗尽。MPI reader763.543760s与全部128rank读取通过仍
单独保留，但最后只到sort-E-b007，没有完整sorted/geometry/compare/admission。
384输入shards的82,552,396,960B已读校验不是准入。19份328736B小原件逐SHA
独立复核并合入；214个86,517,817,432B partial只stat列清单，不删除或改写。
owned cleanup无remaining/tracking errors。不能归类invalid mesh或PDE失败。

独立2186080继续使用新895/64KiB writer，原失败不回写。其module result、
新P128 admission、bootstrap result和原生SUCCEEDED四重闭合才采纳。与旧作业
共享DTFS重叠1073s，因此不以两次耗时给孤立buffer速度比。P256新草稿已换
895/C6资格与NEON profile，实际被采纳P128 sorted/result及其预算仍为null。

首次真实硬件探针2186117的18份109937B原件已独立复核并合入；原SDK001
不动。新SDK002在独立分支修本地rank缺失接口，host witness按实际globalrank/
PID/config原子选举。CPU同型、实际绑核、内核mask可读性及明确native资源
合同分别保留，不将cpuset EACCES改作true，也没有数值MPI或PDE成功声明。

## 2026-11-20（UTC+8）：实际CPU/七库观察闭合，登录侧native采证独立适配

SDK002/cfd8b7b以O_EXCL host选举保留空local_rank，root合入后独立WSL68项通过。
其首次实际2186228在native capture查找djob前FAILED，未发布config、未启动
launcher/worker；随后2186237显式PATH与公共CLI变量后，实际确认计算镜像的
/opt/batch/cli/bin/djob不存在，bootstrap即拒绝、OUT未创建。两次原件分别8份/
22803B、3份/5108B独立核SHA合入，0query/worker/PDE。未改系统或复制CLI配置。

新2186251明确预声明kernel-policy observation-only，在cn12093原生SUCCEEDED，
start23:23:15Z/end23:23:36Z。四worker、原PID/单核/transport与唯一host election/
七个当前KML文件身份通过；实际CPU类0x48/0xd22/0x0/rev0/arch8、57features，
class SHA70156668。全部kernel mask仍EACCES/unknown，isolationfalse与
hardware_qualificationfalse保持。C与root各自只读重核38份377536B原件，root
46项审计及实际raw回放通过；没有执行PDE或主程序覆盖证明。

基于上述完整class独立生成未来expected CPU声明2035B/SHA939f5840，路径
APP/runs/ddconf/controls/cpu-class-d22-001/expected-cpu-class.json；不是未来
P128/P256已同型的结论。所有12个正式solver行、实际free DOF及最终大证书/
manifest仍为未执行或null。strict runtime/最终计划材料化/三步前置分支已审查
合入，root45+29项控制通过；观察模式数值结果单列，ratio和pooling均不得生成。

新登录侧observer独立分支已合入，17项有界检查仅使用synthetic native与真实
本地mock subprocess。显式external_login_observer_v1由作业内发布绑定自己
job/source/SUB/allocation/nonce的请求，登录侧一次只读查询自有RUNNING job，
最后原子不覆盖发布完整证据。实际user/UID/CLI/source均留证；compute-local
Python只保descriptor，不拿login同路径文件替代。SDK003须新source pin及真实
小握手，SDK002及所有失败不热改。大准入2186080继续原4500s sort门槛，尚未
完成全部geometry/两pair compare/admission，不能提前采纳或进入大PDE。

## 2026-11-20（UTC+8）：P128大几何准入闭合，P256两节点重跑

2186080于00:05:59Z原生SUCCEEDED 0/0；串行resume模块、bootstrap、新P128
admission及独立原件复核全部闭合。sort3771.270986s、两组完整逐byte比较
1049.605720s、admit22.370510s；R82,552,396,960B，两pair实际读4R。
358份proof与9份bootstrap身份独立核SHA，证书22780B/SHA4e19138b原样放入
APP4c，旧2185618与86.5GB失败partial保留。DTFS重叠期间的两次sort不计算
孤立buffer提速。几何输入通过不提供FEM自由度、构造内存或PDE结论。

严格小资源握手005/2186342因RUNNING native省略冗余affResource字段拒绝，
原90s等待失败保留。新SDK004只在提交core1、实际core1/内存/布局/独占及
原始affinity证据齐全时处理该序列化差异，已知矛盾仍拒绝；006/2186385
真实小握手及独立回放通过。kernel mask仍EACCES/unknown，native明确独占
独立验收；不据四rank结果推定未来大run的硬件或main CPU覆盖。

容量SDK001实际P128 prepare、public/native preview和源身份审阅通过后，
root于00:17:26Z唯一提交2186437；它在00:17:59Z FAILED，尚未进入public
main。128rank资源探针本身通过，但容量replay用通用fp遗漏resolved_path，
冻结SDK002拒绝election/config身份。只读诊断改用SDK原fingerprint后十项
结果与原128rank结果一致，不能改写失败。301份6,019,000B原件及fresh
finalize-failed结果保存，容量仍false，实际free DOF/HWM保持null；另开新源
做最小修复并冷回放，随后再独立审阅新attempt。

P256 reader002的8份controls、18份immutable身份、3个clean repo、精确
native preview和有限预算经独立审阅。root于00:23:50Z唯一提交2186458，
2×128/core1/3072MiB/TCP/NEON/独占，controller12600s/native13200s。
首采两节点cn12040/cn12104各128rank、全256独立CPU及TCP环境通过，已进入
HDF5 load；只证明启动与读取阶段。必须完成reader、新895 canonical、三组
全量比较和新[128,256]证书才准入；不重做oracle或转换，也不以不同profile的
P128/P256 reader耗时计算扩展性。root首次小review缺远程review文件即停止，
失败另存后上传原件重审，没有额外提交或大payload扫描。

合入外部native审计与SDK004源白名单后，root独立WSL检查通过：容量90项、
握手35项、SDK003 23项、SDK004 22项、runtime46项、最终计划30项。
这些软件检查不代表大构造或PDE。12个正式solver行仍未执行，最终共同
manifest、[128,256]证书和actual free DOF仍待实测。

容量修复17afc722只将election的fp换成已导入冻结SDK002 common.fingerprint，
不改validator或资源/时限。root独立发布新capacity SDK002，controller
31efa0b5、source-index4190B/d9338aee，三份auditor及其它依赖保留SDK001原
字节。90项Linux检查及原004/P128元数据22项冷回放通过，五类缺失/错误身份
仍拒绝。root首次测试误写不存在的p4-observation-004路径，失败001和首次
publication false完整保留；未改源，以实际p4-observe-004另做test002，
qualification-receipt-002为5988B/c558526e并完整PASS。没有新增MPI或大文件
扫描。root合入后的SDK004 actual006只读CLI回放亦通过，仍只为小资源资格。

P128002 actual prepare使用新SDK002成功：materializer18.845s、public dry-run
11.988s、native preview0.106s，均exit0/cleanuptrue，完整5(S+H)复核保留。
root再核78份小输入与9源文件、public scope和完整native命令；相对失败001
的request只改campaign/submission_dir/auditor.path。root-final-review
5529B/c83b2cd8。于00:34:23Z唯一提交2186480，SUB6697B/43da0c89，主程序
3600s/public4800s/native5400s及3072MiB/rank不变。独立子agent接手监控，
目前不采纳任何主构造或PDE结论。

正式solver controller77f8bf7已完整审查后合并dc7e161；prepare/run/finalize
限定原controlled/multiplicative/weight1，不允许额外物理/容差覆盖。真实共同
[128,256]证书、同P的31ef容量二次finalize和SDK004严格runtime缺一即拒绝；
TS在prepare与执行前各核对应实际linear。仅选中行严格通过才发布canonical
runtime证明，其余11行的missing/failed保留。root独立WSL54项控制及30项
材料化回归通过；没有实际大prepare/submit/solver成功。小P4的实际跨两次
drun端到端验证另开validation分支，不放宽大入口合同。

2186458的P256 reader阶段独立闭合：896.022007s<3600，load825.367827s、
rank0 stream8.424373s；这些子窗口不等于MPI makespan。完整owned正tet
37,563,960、E168,359,060/I150,255,840/L381,752,560、payload R精确。
全rank最大process HWM461,705,216B，rank0另为343,396,352B，不混口径。
1036份5,242,694B小原件独立核SHA，768payload只stat；input前后cache5c05、
PETSc48cd/crypto8a117、两节点各128独立CPU及TCP通过。现正按原5400s
门槛排序；整体native、完整canonical、三pair比较及联合admission均未通过。
旧P128与新P256 profile不同，不把两个reader耗时作为扩展性对照。

最终材料化必须另存冻结declaration snapshot与共同manifest/证书，审计计划
绑定该不可变快照；本tracked进展清单继续更新，不作为被绑定后仍可修改的
运行输入。快照在全部实际前置闭合前不生成successful声明或计划。

2186480于00:49:56Z原生SUCCEEDED 0/0（cn12108）。public result、独立mesh
audit、controller/source-input closure与fresh finalize全部通过。实际主mesh
37,563,960tet、23,151,328freeDOF；ready.setup821.586871s，launcher
837.034s/public898.584s/controller915.511s分别保留。complete进程HWM
min1,086,590,976/max1,310,859,264/sum157,079,494,656B。阶段最大rank窗口
与原mesh_time的rank0窗口分列；fine_overlap是parent内部窗口，不重复求和。
完整477份9,069,451B原件归档，root独立逐SHA核验；随后root用原31ef
controller另做fresh finalize，210927B/SHAf1023ba2与子agent结果逐字节一致。
原生冗余affResource缺失采用已审core1合同证据，kernel unknown和performance
false原样保留。此次只完成构造，没有PC、矩阵、KSP或TS。

这证明新cache管线在该P128案例上可完成构造；不从旧1740s未完成试验计算
速度比，不把mesh峰值当solver上界。P256 main仍须对应准入后单独完成；
正式12个solver行继续未执行，PDE的内存与有限时限由实测和独立源码评审确定。

小P4严格链路源码3517ac9/9abef3e已合入并独立20→25项及54项回归通过。
SDK发布先后因Git先决objects、当前branch fetch和遗漏cold fixture的dawn-env
失败；首次prepare漏CLI resolved_path也在MPI前拒绝，四份失败原件保留。
后用精确Git blobs快照SDK005，347份文件、10个import叶及75个inputs经root
核SHA/public-native完整重构，root review11078B/16c63468。

root于01:01:36Z唯一提交2186592，P4/1node/core1/2048MiB/exclusive/native900s；
同一脚本立即执行SDK004 login observer一次自有RUNNING查询，exit0/cleanuptrue。
原生01:01:40–01:02:33Z SUCCEEDED0/0。公共E3/validation/y30-ts-cache/RAS/
linear维持controlled原参数，trueR1.8489991051e-5低于原target3.4128732018e-5。
两个MPI阶段、主CPU覆盖/七库/expected class、closure2、候选runtime及数值/
原生最终审计全部通过；kernel仍unknown。root另以原冻结plan重做联合batch，
37737B/b1eddf3d通过。仅为小validation链路，12大formal行不据此打勾。

root把同9ab/347份已验证source原字节另发布正式solver SDK001；source-index
126767B/6f668754，publication5098B/b47f0058，SZ25/54/30/22检查全部通过。
首次建目录漏parent在复制/import前即停止，单独preflight失败保留。另暂存
未来strict runtime合同7784B/eb49846a，来自小pilot合同、只改scope声明各未来
allocation须重验；未生成最终declaration快照、共同manifest或正式计划。
暂存receipt的source_snapshot_created=false指最终declaration快照未创建，
不否认上述已发布的代码快照。实际共同证书和P256主构造仍待对应闭合。

8496cfaf静态资源评审已合入：real-double/32-bit PetscInt、GMRES(30)按增长
分配basis而非按600迭代储存601向量；WK显式dense outer product、ASM/ILU、
RAP和MUMPS为mesh未覆盖的新对象。hand为全MPI communicator的分布式
Galerkin/MUMPS，不能推作root-only factor，也不能推作frontal memory均匀。
ROOT据实测P128和源码给首轮条件预算：core1/3072MiB/128rpn，linear child
7200/public8400/native9600，SDK4 wrapper360(P128)/390(P256)、post120。
这不是fit或收敛保证，P256仍须实际capacity。hand独立失败保留，不自动变更
内存、ordering、solver或容差；三步14400/15600/16800仍仅候选，待对应线性。

P256容量接线3525c723已合入，仅本地草稿，无remote CTL/request/prepare/原生
调用。实际共同certificate的bytes/SHA保持null；ready=false。未来目标为
large-stabmetric-v1-capacity-p256-001/ras-mesh，沿用SDK002/31ef的原
3600/4800/5400及SDK2 observation120/post90/wrapper270。19项静态合同
检查通过不代替实际prepare。原容量SDK只检DOF正值，故ROOT另要求真正P256
完成后核对freeDOF=23,151,328及cells=37,563,960；不等则保留原件并停止
solver准入，不把reader元素数或P128数据写成已测P256。

2186458最终于02:12:33Z原生SUCCEEDED0/0，bootstrap及reader/sort/compare/admit
四阶段通过。P256 sort3849.593921s<5400，完整E/I/L与5项geometry通过，
HWM284744KiB；3pair1706.277364s<2400，比较3R=247,657,190,880B并在
同读取循环逐byte/SHA验证6R=495,314,381,760B。admit25.160963s、8项全true。
实际新union证书23478B/2d76d741，1836份21,845,615B小原件独立逐SHA复核。
峰值采样aggregate836,157,283,339B，清理后671,053,059,689B，旧失败片段未动。

root独立重放元数据校验，证书原byte复制COMMON/admission.json；actual新共同
manifest4803B/25602855、provenance6313B/a67a58c1、独立冻结declaration
32837B/ade651b4与24行plan34886B/118ae6ac一次成功创建，receipt14022B/
838d1442。这只材料化输入与未来矩阵，未接受未来PDE。冻结文件原bytes已另存
repo frozen/20261120；后续进展仅改本ledger。

P256实际prepare/public/native预览与root80小输入/9源独立检查通过；于
02:21:14Z唯一提交2187120，2×128/core1/3072MiB，原3600/4800/5400不变。
P128三方法actual prepare与root审阅亦通过，分别于02:25:50/02:29:03/
02:29:30Z提交RAS2187146、centerline2187172、hand2187175。各一次自有
RUNNING observer通过；root仅将登录侧pre-request等待审为300s，compute原
90s及所有数学/作业上限不变。首轮setup可能共享DTFS，不与后续顺序重复盲合。

hand2187175在02:30:12Z FAILED10001/job1，public main未创建：SDK004原
hardware producer全128rank及qualification true，但原consumer只接受恰P份
runtime envelope；真实两个2s window各有128份完整envelope、共256份，
导致probe_replay拒绝。全部真实sample/context/CPU/区间逐项诊断有效，原格式
没有PID字段不能伪加；startup/process证据仍独立恰P。原SDK fresh finalize
保持false/a8f9e8c1，canonical未写，不作hand数学或PDE失败。另分支修适配，
必须检查所有window、坏sample不得由去重丢弃，旧源/失败不热改。


P256 main容量2187120于02:44:31Z SUCCEEDED0/0，实测37,563,960tet、
23,151,328freeDOF与P128相同，ready1287.127375387s，完整rank HWM最大
1,151,287,296B。最终独立capacity-final412100B/16f1e982通过，ROOT另存
root-independent-finalize-001逐byte复现；23项跨P身份/物理配置/实测数量检查通过。
914份17,083,216B原件全部保留。mesh只证明构造容量，不证明矩阵/PC/KSP/TS，
首轮并发DTFS背景及terminal usage重置均保留，不从这组mesh时间计算扩展比。

多窗口consumer修复fdfd037只改large_runtime_audit.launch_rows，startup唯一
rank/PID/core不变，所有runtime envelope/sample/context逐项重验，禁止按rank覆盖
隐藏坏窗口；原envelope没有PID，不补造。ROOT实际失败hand冷重放+22控制、
54formal/22SDK004/46runtime独立通过。新immutable formal SDK002 source aa3588d，
index208012B/a5976a0d，publication9392B/fc23567c；SZ六组软件检查全通过。
已有SDK001代码仅consumer一文件变化，APP4c、数值f623、原合同和SDK004不动。
首次打包预检因保守拒绝仓库符号链接在建目标前停止，失败小receipt保留；第二次
显式记录60个link target并检路径，冻结557 regular files，不读链接后的几何payload。
旧SDK、FAILED2187175和未创建public main仍原状；新的hand004计划/运行另建。

ROOT额外逐SHA复核1836份联合geometry原件、914份P256容量原件及343份hand
失败原件，且分别留新独立review；没有新MPI、native query或大payload扫描。


hand004追加计划39693B/7226fb7f和实际prepare51707B/c8d28c72通过；
ROOT唯一提交2187523（03:10:13Z）及自有observer闭合，已public main。
旧hand001保持FAILED；新准备外围postcheck把dry_run拼成dry-run而退出1，另存
原件，实际prepare没有重跑。新hand有71611实际coarse DOF及投影回退统计，
其数值/几何支持和性能仍各自待验，不以静态coarse upper bound替代实测。

P256三方法SDK002的actual prepare/ROOT review均通过，ROOT分别唯一提交
RAS2187551/hand2187571/CL2187583，自有observer均成功。其后首次独立snapshot
03:19:13Z观察到三者均已FAILED10001/job1、主程序尚未启动，原SDK002
one-shot finalize均false/a8f9e8c1，canonical不存在。原生摘要实际使用
cn[12162,12172]等压缩表示；旧consumer仅comma/space split，导致host一致性
拒绝。逐rank、逐host资源表、allocation与typed observation本身一致。
1757份36,166,948B失败原件、57份固定prepare与23份同历史FP的source闭包
完整留存；不把这一协议拒绝算作PDE或构造失败。

新branch01804c2修有界native_task_hosts，仅解释摘要，节点数/唯一性/逐host
资源、alloc/probe/main、所有原资源与mask矛盾检查保留。47正反控制、三真实
256rank/全部window/七库记录/RUNNING native/external handshake冷重放与
小P4完整回归通过。首次冷回放缺共享profile映射另存失败；补source闭包后的
portable cold全通过，三个原FAILED均不重标。实际SDK003 index215272B/87bcac75，
publication11806B/f2e20d3b，SZ原六组及新检查共七组全部通过；数学/APP/SDK004不动。

新独立metadata helper841aeac的39控制与旧30控制通过，实际28行计划51239B/
af138806、receipt6763B/5d3771b7创建成功，原25行及所有原字段逐结构保留，
只追加P256各方法004。SDK003 metadata三请求检查通过，尚不代表prepare或执行。
004实际strict通过才允许对应transient001及002/003重复，旧失败永久保留。

P128 RAS2187146于04:06:15Z结束，构造和矩阵均完成，但原GMRES/ILU1在600次
达到DIVERGED_ITS，真残差0.022790512420644369大于原target4.0588483525900625e-5。
IJacobian4389.934s、完整frozen KSPSolve684.853440005s；这些失败时间不作为
扩展比或提速比分母。原SDK001一次finalize保持false，527份10,898,342B完整
小原件已由ROOT另逐SHA复核，独立PETSc原始event观察另存root-linear-p128-ras-001-events。
DMPlexJacobianFE max70.379s，而MatAssemblyBegin及BuildTwoSidedF max4320.1s，
后两项有极大max/min比；事件嵌套且可能含迟到rank等待，不能相加或相减认定RC或
网络耗时。原DMPlexPointSF负通信/归约计数保留，不用来算带宽。

CL/P1282187172于04:31:01Z原生FAILED；公共child在原7200s TimeoutExpired，
日志只到IJacobian begin，没有system/solve_start/linear/trueR。它是首轮装配期限
失败，线性收敛未评估。原SDK001 one-shot finalize仍false，不扩原时限、不重标。
hand/P128与RAS/hand P256仍按各自原预算观察，不因构造或transfer完成就记PDE通过。

CL/P2560042187849曾因8node_cores额度排队。ROOT有限pre-request等待接续空档
未覆盖04:06:34Z真实request，计算端90s到期，0worker/0main；ROOT003随后只取到
FAILED，SDK004正确拒绝。127份原件与三次原observer执行完整归档。新85b558c
metadata helper仅追加005，不动原28行；提交前独立broker必须先READY且有新鲜
heartbeat和实际存活owner，再唯一submit。SDK003/004、compute90与全部数值参数
不变，不能用晚到FAILED样本替代RUNNING资格。

独立15e12b9 broker的Windows48与SZ Linux49项有界控制通过，含普通synthetic
child及跨session后代收尾；原closed RAS的真实preview/SUB全部22项静态字段匹配。
SDK仅source/synthetic资格，尚不等于新队列、main或PDE成功。新的小P4装配诊断
on/off2188084已原生SUCCEEDED，两个实际J/RHS/step数值一致且四次原真残差通过；
其source07/新binary与原APP4c隔离，不能并入原formal性能组。小例RC结构分配的
观察只指导下一候选，尚未证明37M瓶颈来源或优化收益。

P256 RAS0042187815与hand0042187828于04:44前后闭合。RAS原600次DIVERGED_ITS，
真残差0.023071223871246358，原target4.0588483525900625e-5，失败完整保留。
hand **15次CONVERGED_RTOL**、真残差3.9908389441231858e-5达到原target，原SDK003
finalize32879B/f2af00ca、严格runtime与原数值证据全部通过并首次发布canonical。
完整KSPSolve132.891922998s；回调79.216294157s不能替代完整成本，RAS失败不作分母。
ROOT独立原audit_run与batch选中行重算通过，另核2255个小原件/共享source路径。

CL005经ROOT实际29计划/6 Git blobs/原8证明独立复核后，broker先READY、同login
PID/start ticks和≤5s heartbeat核验，再于04:41:54前后唯一提交2188216。实际一个
冻结observer及时响应request并通过；42个ROOT/broker原件255294B另归档。原004失败
未改，新public main运行；该握手不是linear验收。

首个大hand三步的ROOT资源评审4138B/08f5f99c先行，实际strict linear-prerequisite
32105B/3a5e3f46通过。原参数/2x128/core1/3072MiB/TCP、仅ts_max_steps3，有限
14400/15600/16800预算。ROOT完整复核后同样先broker READY，再唯一提交2188282，
实际observer完成，41个小原件227084B逐SHA归档。public main运行而每次SNES/KSP、
接受3步/拒绝0步/t=.003仍待终态；不由线性成功预认时间积分。

P128 hand0042187523于05:12:08Z原生FAILED，原7200s child期限在首轮IJacobian内
到期；没有system/linear/trueR，原SDK002一次finalize仍false。949小原件完整保留，
不把期限失败解释为已评估粗空间收敛，也没有解锁P128三步。

P256中心线0052188216于05:36:43Z原生SUCCEEDED0/0。原线性48次CONVERGED_RTOL，
真残差3.7410323465188902e-5≤原target4.0588483525900625e-5；完整frozen KSPSolve
178.979194292s，linear hook147.431587880s另列，实际1D coarse7665DOF。原SDK003
一次finalize32317B/6f5fd91f严格numerical/runtime/performance通过，canonical已发布。
ROOT另用原源重算selected29-plan/独立audit_run，51436B/f469070c通过；3293份包含
新1038原件及既有不可变source闭包全部逐SHA核对（60,596,189B），report e2cd6897。
这些是单次冻结线性结果，尚无重复计时/大三步/P128→P256有效时间扩展比。

隔离RC generic2188562在第2回调首次新增stored位置时被原
RC_GRAPH_STATE_NOT_NEWER保护拒绝，P2/P4没有启动；46份失败原件保留。
独立6cf源码诊断2188693仍原生FAILED，实际beforeNZ/replacementNZ/historyMax均2，
原error56/child255不变。5checkpoint完整；cb1 actual symbolic/numeric各1，cb2在
数值插入和PC更新之前拒绝，矩阵/metadata/refs不变；53原件和独立冷回放保留。
诊断的expected-refusal被观察到不等于generic成功，旧2188562未记录的精确states
仍unknown。下一source将通过公开PC失效和项目PtAP重建处理跨Mat状态碰撞，默认
关闭；实际generic1/2/4、生产J/RHS/全CSR/真实小TS逐层闭合后才进入新正式cohort。

原controlled大hand三步2188282于06:07:55Z原生SUCCEEDED0/0。3accepted/0rejected、
t=.003，4次SNES正常完成（4+2+5+3）、14次Newton与137次KSP迭代闭合；14个
原目标trueR全部通过。原SDK003一次finalize39039B/cb0652dc通过，canonical runtime
已发布。ROOT实际重算原source-index全源、28-plan选中行、全部SNES/KSP/steps和strict
runtime通过，64975B/fa9f6df1另存。完整TSSolve2869.562233678s，complete进程maxrank
HWM2137128960B；这不是全进程端到端或场精度/扩展性结论。P128两个装配期限和
两P的RAS600次失败不回写。中心线256三步另以CL005达标为前置，固定有限预算
4346B/ac1b0a54，仅准备新尝试，不由hand轨迹替代。

中心线P256首个TS3的实际prepare51805B/d4c49ed3及ROOT review10256B/2750bdf5
通过后，独立broker先READY并核同login PID/start ticks与新鲜heartbeat。ROOT于
06:27:18Z唯一提交2189132，SUB6802B/3115058f；实际冻结SDK004 observer一次
完成且cleanup=true，broker3465B/792a2529通过。41份227881B小原件独立归档，
compact另存centerline256-ts3-actual-pre-submit-broker.json。主程序已完成构造，
仍在首IJacobian内，尚无KSP或accepted step；沿原14400/15600/16800预算由唯一
monitor观察，只有原SDK003/native和全部数值闭合才可接受。启动不是PDE通过。

新registered generic2189024于06:21:11Z原生FAILED。第2回调HeaderReplace之后，
对未知对称分类调用MAT_SYMMETRY_ETERNAL=false触发PETSc73；图16→22、6个显式零
和对象ID/state变化均保留，所以不是“预检拒绝且矩阵未变”。81原件939764B已归档。
WK472不再为fresh AIJ默认false调用该setter，true仍要求已知对称分类并核readback。

下一SDK008/job2189313于06:50:46Z原生FAILED。P1完整原检查通过；P2的两份rank
JSON和launcher均exit0，但原checker在reference的callbacks3/5/6观察到实际numeric
事件增量0，保持严格拒绝，P4未执行。候选对应回调numeric增量1；不能由全真残差
通过替代factor事件门槛。497原件3337378B完整留存。父矩阵state推进已实际记录，
旧子矩阵state未采保持unknown。配置PETSc源码显示SingleIS hint一次消费后，All
子矩阵REUSE直接复制数值且不推进子矩阵state；该机制与观测相容，下一独立尝试
只为reference重声明同提取策略并采实际child A/P ID/state/全CSR，不改原失败。

shared4527和coarse861明确限制一个去重ASM/default或same-PC alias post；多个
独立ASM及distinct post在任何图替换前精确SUP拒绝。旧软件v3通过不授新header
资格。最终源码、coarse-cache正反例、新generic、生产pair和六真实TS仍逐层验收。

## 2026-12-04/05（UTC+8）：6 周期导出落地与 9 周期续算

出口改为 RCR 标准（提交 `d2d07df`）后，在 T6 上把全身 Fine 的 6 周期序列做成 VTKHDF 时间序列，
并把瞬态续算推进到 9 个周期。导出与续算分在两个作业里做，避免"导出失败连累求解"。

| 新作业 | 范围与结果 |
| --- | --- |
| 39300723 / 39301172 / 39301542 / 39301797 / 39302764 | 12-04 18:20–20:49 连跑五次（`vtkhdf6` 三次、`vtktest` 两次），验证导出链路与两帧自检；不产出最终序列 |
| 39310324 / 39310594 / 39310598 / 39310653 / 39310717 / 39310805 | 03:54–04:54 的 `rcr9*` 试验作业，均被后续作业取代而取消，不作为证据 |
| 39310872 | 04:54 提交：两帧自检 `RC=0`（04:59:49）＋ 全量导出 `RC=0`（05:15:12，480 帧、84,574,754,197 B）；同作业内的续算段 20 秒即退出（`RC=1`），不作数值结论，续算改由独立作业承担 |
| 39311131（`rcr9sol`） | 05:32 从 `ckpt_000533.bin` 续到 step 720，07:56:51 `RC=0`；`accepted=720 rejected=0`、`CONVERGED_ITS`、`t=7.2`，末段 187 步墙钟 2h19m |

导出侧在 12-05 修了三处：`Offsets` 由 int64 改 int32（与 `Connectivity` 同型，否则 ParaView 6.0.1
报 cell array 类型不一致、单元数为 0）、补 `NumberOfPoints/Cells/ConnectivityIds` 与
`Steps` 下的四个零偏移数组、每帧取数前插入 Dirichlet 边界值；同时把每步的入口顶点值写进
`ckpt_*.json` 的 `inlet` sidecar（约 35 KB/步），串行转换器优先用它、缺省回退 80 相位型面表。
对应三条提交：`881ffc8`（sidecar）、`1f1ff1d`（VTKHDF 2.0 记录布局）、`db78e18`（退役
`tools/ckpt2vtkhdf.cxx`、`-dump_values/-dump_list` 与 `DumpStepValues` 一系）。

**如实记录的限制**：现存 84.57 GB 的 6 周期文件是 05:14 的旧二进制写的（`Version [1,0]`、
`Offsets int64[49,346,094]`、无 `NumberOf*`），即修复前的旧布局，进 ParaView 前必须按 `db78e18`
重导一次；9 周期末（C9）出口平均压 91.9 mmHg，距设计工作点 95.03 还差 3.13 mmHg，尚不能称
"已到周期稳态"，逐周期与同相位统计见 `doc/ddconf-rcr-9cycle.md`。szcs 12-04 的
`-mesh_cache_read_ranks`／两段式分区实验作业全部 FAILED，改动只留在该机 stash
（`szcs 12/4 explicit-distribute + cache-read-ranks`），未进入任何提交。

## 2026-12-07 – 12-13（UTC+8）：四机同源、T6/szcs 对齐、RCR 扩展性、wrap 并行化与粗层子通信域

> 这一段的逐日过程稿原先只留在工作区；本节是 2026-12-13 按"结论 + 回执"补记的账本条目。
> 回执：`experiments/ddconf/evidence/20261208/t6-szcs-aligned.json`、
> `20261210/rcr-scalability.json`、`20261211/wrap-parallel-locate.json`、`20261211/coarse-subcomm.json`。

### 12-07：仓库规则与四机现状

`AGENTS.md` v2 生效，`machines/` 落地，`verify/check-repo-hygiene.py` 接入提交前检查。
8192 rank 的 a4 全身算例在 szcs `q_grapes` 完成 20 步（作业 2420273）。
同日审计确认三个平台缺口：T6 不在 `experiments/ddconf/platforms/`（没有 `launch-evidence.json`）、
szcs 的环境文件在仓库外、三台机器三套 env 机制。

### 12-08：T6 vs szcs 同布局对齐（2.2× 不是算法）

16 节点 × 64 rank、同 cache（`fine_layout=c8fbd2a9ada87ff1`）、同输入、同迭代数、冷启动、每配置 2 次：

| 分区 | T6 40 步 | szcs 40 步 | 倍数 | KSP |
|---|---:|---:|---:|---:|
| ParMETIS | 1945.62 s | 4280.06 s | **2.200×** | 3551 / 3551 |
| multistage | 1848.23 s | 4017.12 s | **2.174×** | 3474 / 3474 |

迭代数完全相同 → 差距全部落在每次 KSP（T6 0.548 s vs szcs 1.205 s）。6 组 rtol×restart 矩阵里倍数稳定在
2.15–2.25。机器内部的亲和性优化（szcs packed→spread 1.72×、spread→multistage 1.05×；T6 block→cyclic 1.15×）
都补不上这 2.2×。结论：单核吞吐、1 KB 小消息延迟（3.7 µs vs 12–14 µs）和 MPI 栈是主项。

### 12-09：SVE / BiSheng 编译器（szcs，16×64，20 步 rcm）

| 构建 | 20 步 | 相对 GCC/NEON |
|---|---:|---:|
| GCC/NEON | 1873.0 s | — |
| GCC/SVE512 | 1921.5 s | +2.6% |
| BiSheng/SVE512 | 1958.3 s | +4.6% |

SVE 对线性解略好（MatSolve −3.8%、KSPSolve −3.2%），但 FE 装配 +4.4%、残差 +5.2%、`SFBcastEnd` +6.1%，
净值是负收益。**SVE 不是缩小 2.2× 的方向**；当前默认仍是 GCC/NEON（`-mcpu=tsv110`）。

### 12-10：RCR 强扩展性与粗层定位

20 步冷启动、64 rank/节点、ParMETIS `cache-fine-N`：

| N | szcs 20 步 | T6 20 步 | R(wall) | R(逐步配对) |
|---:|---:|---:|---:|---:|
| 256 | 7899.4 s | 4110.9 s | 1.92 | 1.92 |
| 512 | 4000.2 s | 1949.9 s | 2.05 | 2.03 |
| 1024 | 2357.0 s | 1088.5 s | 2.17 | 2.13 |
| 1920 | 2145.5 s | —（配额） | — | — |

- szcs 相邻档 1.98× → 1.68× → **1.10×**，1024 后止步；1024→1920 的 `MatSolve` 778.3→958.5 s（+23%），
  同期 flops −38%、MPI 消息 +79% → 分布式三角求解的**延迟**主导，不是算术量。
- T6@1920 被 `GrpTRES=cpu=1920` 卡住（30 节点 = 2880 CPU，作业 39420143 一直 PD）。
- 生产口径：szcs 最佳规模 1024（720 步 ≈ 23.6 h、378 节点·小时）；1920 只省 9% 墙钟却多花 71% 节点·小时。
- 负结果：96 rank/节点不能替代 64/节点（T6 55.8→90.7 s，慢 1.62×），该点不进 R(1920)。

### 12-10/11：粗网格嵌套加密（负结果，已否决）

`-mesh_coarse_refine N` 在 y30 上机制正确（fine 8,477→67,816 cells，coarse 1,432 cells / 670 DOF），
但全身案例 4 个规模都没过：8192 首次粗分解 102 分钟未完成，其余规模被"coarse < fine"保护性检查拒绝。
开关保留在代码外，补丁未入库；`GLOSSARY.md` 已记为否决项。

### 12-11：wrap 并行定位

| 规模 | 指标 | 默认 | `-wrap_parallel_locate 1` |
|---:|---|---:|---:|
| 8192 | `majority owners` | 1949.7 s | **68.3 s（29×）** |
| 8192 | `setup_s` | 2704.5 s | 789.3 / 805.8 s |
| 1024 | `majority owners` | 690.9 s | **12.4 s（56×）** |
| 1024 | `setup_s` | 927 s | 682 s |

一致性：粗单元归属差 0.011%（`|W|` 53610→53806、reassigned 26645→26747），`owned 647/2213` 逐位一致，
Newton/KSP 次数不变（2/44）。三个根因：rank 0 单核定位、投票哈希只留 voter 位导致线性探测、并行路径漏 `MeshCopyRoot`。
按 szcs 的 run 目录复核（campaigns/coarse2x2-20261210）：8192 的 68.3 s 来自 wb8k-step（该目录没有 setup 行），后续 wb8k-step2 / wb8k-par11 已到 24.4 / 25.4 s；1024 的 12.4 s 来自 wbwrap-par3，此前两次并行尝试是 39.0 / 39.8 s。开关默认关闭。

### 12-11：粗层子通信域（`-coarse_subcomm`）

8192 rank：首次粗分解 **1155.0 → 30.0–38.3 s（30–39×）**，其中 `MatLUFactorSym` 1133.6 s 整段消失；
稳态每 KSP 5.69 → 2.63 s（2.2×），单步墙钟 258 → 115.9 s。1024 上用 `-coarse_subcomm 256` 与 plain 单步探针
逐位一致（`solution_norm=3772362.3296395373` vs `…382`）。

**已知缺陷（v1）**：重复 `PCSetUp` 不稳定——1 步（2 次 setup）可重复 RC=0，2 步（4 次）两次都
`SIGABRT`（RC=134，futex 报错）；因此 2.63 s/KSP 来自 1 步运行内的对比，不是多步实测。

### 12-13：合并与四机

szcs 上的 `14da155` 以补丁重建的方式进入 `main`：`91b16b1`（投票哈希）、`15c7b65`（并行定位）、
`6c07903`（粗层子通信域）；三条与 `14da155` 无祖先关系，`git merge-base --is-ancestor` 为 false。
四机同步到 `6c07903`，随后文档提交 `c55b185` 在 12-13 12:07 同步到 t6/szcs/Dawn。
生产 `ns_fem` 全程未动（`6aa339099c4e1cfb…`）。未完成：新代码只编译未运行；szcs 的 worktree/stash 待清；
`recipes/act2-t6/` 未建。
