# D — 测量口径审计（Liu–Qi–Cai, SISC 46(1):S1–S23, 2024 vs. `ns_exo_overlap_test.cxx`）

只读审计。论文文本行号记作 `P:行`（`_liu2024.txt`）；代码行号记作
`ns:行` = `_audit\ns_exo_overlap_test.cxx`，`cl:行` = `_audit\centerline_pc.cxx`。
我们的日志（集群侧，本地不可见）按题述视为：`TS step=` 标记 + 每次线性求解一行 `BENCH linear`。

---

## 1. 逐项对照表

| 项 | 论文 | 代码/我们的读数 | 可比性 | 若不同如何换算 |
|---|---|---|---|---|
| 1. "一次 GMRES 迭代"是什么 | GMRES(30) 右预条件（P:258）。表中 GMRES 数是**一次 Jacobian 求解内、跨 restart cycle 累计的 Krylov 步数**，不是 restart cycle 数（297.50 / 1128.50 / 2841.33 ≫ 30 即为证）。 | `iterations=` = `KSPGetIterationNumber`（ns:4905, 打印于 ns:4927），同样是"上一次 `KSPSolve` 内跨 restart 累计的 Krylov 步数"；restart 未设置，PETSc 默认 30，恰好与 GMRES(30) 一致。 | **可比** | 若误当 restart cycle 数用，需 ÷30 向上取整；本审计场景不需要换算。 |
| 2. GMRES 数的聚合层级（per Newton / per step / 求和） | 每个 **Newton 迭代**一个数；表格单元格是同一时间步内各 Newton 求解的算术平均（Table 4: Newton=2、GMRES=297.50 ⇒ 两步和 595；Table 6 末行 Newton=3、GMRES=2841.33 ⇒ 三步和 8524）。 | 每次 `KSPSolve` 一行，`solve=` 为**全程**递增序号（ns:4928）；无任何按 step / Newton 的聚合，也无平均值。 | **口径不同** | 取相邻两条 `TS step=` 之间的 `iterations=`：**算术平均 = 论文单元格**；**求和 = 2 倍（Newton=2 时）**。 |
| 3. Newton 数的聚合层级 | Table 4–7 的 Newton 列是**单个时间步内**的非线性迭代次数（整数 2/3/4；表头 "the number of Newton iterations"）；Table 8 才是整周期平均（1.53–1.70），表头另有 "average number of Newton iterations per time step"（P:269-271）。 | `BENCH transient newton_iterations=` = `TSGetSNESIterations`（ns:5295, 5300）= **整段 run 的累计值**，含被拒步；没有 per-step Newton 数。 | **口径不同** | per-step Newton = 相邻两条 `TS step=` 之间 `SNES it=` 行数（ns:4707-4716，每非线性迭代一行），或 `BENCH linear` 行数；周期平均 = `newton_iterations / accepted`。 |
| 4. Newton 计数是不是同一个对象 | Newton iteration = Algorithm 3.1 循环体一次 Jacobian 求解，带 Armijo 线搜索 ε=1e-4（P:143, 312）。 | `snes_its` = 完成的非线性迭代数，每次配一次 `KSPSolve`；但驱动**从不设置线搜索**（全文件无 `SNESLineSearch*`），用 PETSc 默认 `newtonls`+`bt`；也**不设置 SNES 容差**。 | **同构但不等价** | 先把 `snes_rtol/atol` 对齐到论文值，二者的计数才是同一对象；否则一次线搜索差异就会改变 Newton 数。 |
| 5. 平均方式 | 算术平均，**逐 Newton 等权**（"average number of GMRES iterations per Newton iteration"）。 | 无平均代码（全文件无 avg/mean 类迭代量聚合；只有 `BENCH` 原始行与末端累计量）。 | **口径不同** | 需要我们自己做 mean；注意是"逐 Newton 等权"，不是"逐 step 等权"——Newton≠2 的步（Table 6 末行）两者不同。 |
| 6. 平均的窗口（哪些步） | Table 4–7 = 相位所在的**单个时间步**；Table 3 = 一个完整周期 [0,2π]；Table 8 = 一个完整心动周期；Table 12 = t=0.16 s 那一步。 | 整个 run（到 `-ts_max_steps` 为止）；`BENCH linear` 行**不带 step 号**，只能靠 `TS step=` 分块。 | **口径不同** | 用 `-ts_max_steps` / `-restart_from` 切窗口，或在日志里按 `TS step` 分块后取子集。 |
| 7. 相位选择（systole / diastole） | 相位只由 **Fig. 8 caption** 给出 t=0.165 s（systole）与 t=0.405 s（diastole）；Table 12 用 t=0.16 s。Tables 4–7 **既没写时间也没写步号**，只能靠上述时间点反推。 | 完全不认识心动周期。`-bench_phase` 是**模式**（off/setup/linear/transient/mesh，ns:1618-1621），**不是** systole/diastole。位置只能从 `TS step=%d t=%g`（ns:4829-4839）取。 | **不可比（需自行映射）** | step = t/Δt。Δt=0.005 s 时：t=0.165 ⇒ 第 33 步之后；t=0.405 ⇒ 第 81 步。**我们的 `-dt` 默认 0.01（ns:1575），必须显式 `-dt 0.005`**，再用 `TS step` 行里的 t 验证 dt 恒定（失败步会缩 dt）。 |
| 8. Newton 停止准则 | rtol_N=1e-4, atol_N=1e-6，判据 ‖F_{k+1}‖ ≤ max(atol_N, rtol_N‖F_0‖)（P:259-260）。 | 驱动**从不调用 `SNESSetTolerances`**（grep 无），全部经 `TSSetFromOptions` 取命令行 → 落到 PETSc 默认 snes_rtol=1e-8、snes_atol=1e-50；日志**不打印**实际 SNES 容差。 | **不可比**（除非命令行对齐，且日志无法自证） | 必须带 `-snes_rtol 1e-4 -snes_atol 1e-6`。论文 Newton=2 是 **1e-4 这个松容差的结果**，用默认 1e-8 会系统性偏大（常见 3–4）。 |
| 9. GMRES 停止准则 + restart | rtol_G=1e-4, atol_G=1e-6（P:259-260），GMRES(30)（P:258）。 | 同样**不设 `KSPSetTolerances`** → 默认 ksp_rtol=1e-5、ksp_atol=1e-50；restart 默认 30。日志每行有 `target=max(atol,rtol‖b‖)` 与 `true_relative=‖b-Ax‖/‖b‖`（ns:4917-4928），**可反推实际 rtol ≈ target/rhs_norm**。 | **可比（若显式对齐）**，KSP 侧自证 | `-ksp_rtol 1e-4 -ksp_atol 1e-6`。灵敏度用论文 Table 13 标定：十二支 systole 在 1e-4/1e-3/1e-2 下为 113/94/85 ⇒ 每松一个量级约少 14 次；用默认 1e-5 会多约 **+12%**。 |
| 10. 一层 vs 两层的同一性 | 同一 np、同一 δ=1、同一 ILU(1)、同一容差；M_1s（3.19）与 M_cl+M_1s（3.20）**分开跑**。 | 同一 KSP 对象。`-bench_coarse_weight 0` 且 additive 时，`CenterlinePCApply` 直接返回局部解、粗校正被跳过（cl:1470）⇒ **精确的一层 RAS，矩阵/分区/容差与两层完全相同**。也可去掉 `-centerline` 另跑一次。 | **可比**（推荐 weight=0 的同进程一层） | 成对比较 `BENCH linear iterations=`；np 取 `BENCH asm subdomains=`（cl:1792，仅首次求解打印一次，ns:4920-4925）。另跑一次时须核对 `BENCH asm ... signature=` 相同，否则分区不同。 |
| 11. 两层组合方式 | **加法**：M⁻¹ = M_cl⁻¹ + M_1s⁻¹（3.20）。 | 生产默认 additive，但**benchmark 模式默认 multiplicative**（ns:1625：`benchPhase==OFF ? ADDITIVE : MULTIPLICATIVE`）。multiplicative 是"先局部、再对残差做粗校正"（cl:1459-1510），是**另一个预条件子**。 | **不可比**（除非显式 additive） | `-bench_composition additive -bench_coarse_weight 1`（weight 默认 1.0，cl:1125）。 |
| 12. δ 重叠与 ILU 填充 | δ=1 层单元；子域 ILU(1)（P:260）。 | 两者都**不是代码默认**，全靠命令行：`-pc_type asm -pc_asm_overlap 1 -sub_pc_type ilu -sub_pc_factor_levels 1`。而且我们的重叠有**两套**：`-mesh_fine_overlap` 的 halo 单元（ns:1731, 3186）与 PCASM 的 overlap，不是论文单一的 δ。 | **口径不同**（需核对实际重叠量） | 用 `BENCH asm subdomains= outer_dofs= inner_dofs=`（cl:1792）核对每个子域实际重叠；ILU 灵敏度见论文 Table 9（三支 systole：ILU0=62.00 vs ILU1=36.00，默认 ILU(0) 会偏大约 70%）。 |
| 13. 粗网格 Ncl | Ncl = 中心线**节点数**：Table 2 给 247 / 677；Table 11 扫 88/128/247 与 522/677/998。 | Ncl **不是运行参数**：中心线来自 `-centerline <graph.txt>`（ns:1735），改 Ncl 只能改/重生成图文件。日志里两个 "coarse_dofs" 都不是 Ncl：`BENCH transfer coarse_dofs=`（cl:1331）= `cl->ncl = n_u + n`（≈2·Ncl，分叉处更多，cl:454）；`BENCH mesh ... coarse_dofs=`（ns:5368）是 **3D ParMMG 粗网格**的自由度，与 1D 粗空间无关。真值在 `centerline: n=... 1D dofs=`（cl:1165）。 | **不可比**（数字对象不同） | 与 Table 2/11 对比请用 `centerline: n=`；**不要**用 `coarse_dofs`（约 2 倍，且随分叉数漂移）。 |
| 14. 细网格 N 与 np | N = 总网格点数（Table 1）；np = 子域数。 | 无 N 的直接打印：`BENCH mesh fine_cells/fine_dofs`（ns:5368）是单元数与自由度，`Characteristic cell size h`（ns:3883）给 h。np 需取 `BENCH asm subdomains=`。 | **口径不同** | N 与 `fine_dofs` 差 (3 速度+1 压力) 倍，不能互换；np 不能用 MPI 进程数代替（一个 rank 可有多个 PCASM 子域）。 |
| 15. Δt 与 BDF 阶 | BDF2，Δt=0.005 s（P:255）；X¹ 用隐式 Euler（P:274）。 | `-dt` 默认 **0.01**（ns:1575）；`TSBDF`+order 2（ns:5161-5162），首步 order 1；`-restart_from` 后 **BDF 历史不恢复，第一步回到 order 1**（ns:5277-5278）。 | **可比（若显式 0.005）**，但重启会改变被测那一步的 shift | `-dt 0.005`；测 systole 那一步时**不要**先 restart（否则该步是 BDF1，shift 从 1.5/Δt 变 1/Δt）。 |
| 16. 失败与重算 | 未报告失败；Newton=2 隐含无失败重算。 | 每次求解都记 `reason=`/`passed=`（ns:4918-4929，`passed=0` 置 benchFailed）；`BENCH transient` 另给 `rejected=`（ns:5294, 5300）；`TSSetErrorIfStepFails(PETSC_FALSE)`（ns:5288）且未禁用自适应 ⇒ 失败步会缩 dt 重算，**被拒步的迭代仍留在总量里**。 | **口径不同**（总量含重算） | 先确认 `rejected=0`；非 0 时 `newton_iterations/accepted` 会把重算摊到已接受步上，必须按 `TS step` 分块剔除。 |
| 17. 论文报而我们不记 / 我们记而论文不报 | 只报迭代数、N/E/h、Ncl/hcl、Δt、rtol、δ、ILU。**不报 wall time、不报内存、不报失败数**；Table 8 的 "a cardiac cycle" **既没给周期秒数也没给步数**。 | 不记录：每步 Newton 数（只有累计）、实际 SNES 容差、相位/周期窗口、周期长度、是否覆盖完整周期。额外记录（论文无对应项）：`wall_s`（`BENCH linear`/`BENCH transient`/`BENCH construction_stage`）、`BENCH memory`（每 rank 高水位）、`BENCH transfer`/`BENCH coarse_factor` 计时。 | **单向**：迭代数可比；wall/memory 无对应；周期长度需自定 | Table 8 的"整周期平均"**不可精确复现**（周期未给）。复现时须自行定义周期（如 0.8 s = 160 步）并在报告里写明步窗口，否则该行只能作趋势比较。 |

---

## 2. Top problems（≤5）

1. **容差根本没设，等于换了停止准则。** 驱动全程没有 `SNESSetTolerances`/`KSPSetTolerances`（grep 确认），跑的是 PETSc 默认
   `snes_rtol=1e-8, snes_atol=1e-50, ksp_rtol=1e-5, ksp_atol=1e-50`；论文是 `1e-4 / 1e-6 / 1e-4 / 1e-6`（P:259-260）。
   论文自己的 Table 13 给出了这个误差的量级（十二支 systole：rtol 1e-4→113、1e-3→94、1e-2→85），即**每差一个量级约 14 次 GMRES**，
   而 `snes_rtol` 差 4 个量级会把 Newton=2 顶到 3–4。日志只能自证 KSP 侧（`target/rhs_norm`），**SNES 侧无法自证**。
2. **我们的数是 run 总量，不是 per-step / per-Newton 平均。** `BENCH transient` 的 `newton_iterations`/`linear_iterations`
   是 `TSGetSNESIterations`/`TSGetKSPIterations` 的整段累计（ns:5295-5296），**把被拒步也算进去**；代码里没有任何平均。
   拿总数（或按步求和）去对论文的"per Newton iteration 平均"会差一个 `Newton/step`≈2 的因子，拿整段平均去对单步表格会差一个步数因子。
3. **没有相位概念，`-bench_phase` 是模式不是 systole/diastole。** 论文 Tables 4–7 是**单个时间步**（由 Newton=2 配 GMRES=x.50、
   Newton=3 配 x.33 可判定），但论文只通过 Fig. 8 的 t=0.165 / 0.405 s 与 Table 12 的 t=0.16 s 间接给出；
   我们的日志只有 `TS step=%d t=%g`，必须自己映射（step = t/Δt = 33 / 81），且 `-dt` 默认 0.01 必须先改成 0.005。
4. **默认跑出来的不是论文的预条件子。** benchmark 模式默认 **multiplicative**（ns:1625），论文是 **additive**；
   ILU 填充与 δ 也全靠命令行，默认是 ILU(0)+无 ASM overlap（论文 ILU(1)+δ=1，Table 9 显示 ILU0/ILU1 差 70%）。
   一层基线请用 `-bench_composition additive -bench_coarse_weight 0`（cl:1470，精确的一层 RAS，且分区/矩阵/容差与两层完全一致）。
5. **Ncl 拿不到、也拿错了。** Ncl 只能通过重生成中心线图文件改变；日志里 `BENCH transfer coarse_dofs` 是 `n_u+n`（≈2·Ncl，分叉处更多），
   `BENCH mesh ... coarse_dofs` 是 3D 粗网格自由度，两者**都不能**对 Table 2/11；正确的量是 `centerline: n=`。

---

## 3. 复现论文口径所需的命令行（换算清单）

```
-dt 0.005 \
-ksp_rtol 1e-4 -ksp_atol 1e-6 -ksp_gmres_restart 30 \
-snes_rtol 1e-4 -snes_atol 1e-6 \
-pc_type asm -pc_asm_overlap 1 -sub_pc_type ilu -sub_pc_factor_levels 1 \
-bench_phase transient -bench_composition additive -bench_coarse_weight 1 \
-centerline <graph.txt>
```

- 一层基线：同一条命令把 `-bench_coarse_weight` 改成 `0`（保持 additive）。
- 单步（相位）读数：连续积分到目标步，在日志中切出 `TS step=32→33`（t=0.165）与 `80→81`（t=0.405）之间的 `BENCH linear` 行；
  **不要**用 `-restart_from` 直接落到目标步（BDF 历史丢失，第一步退化为 order 1，ns:5277-5278）。
- 每个单元格的算法：`GMRES_avg = mean(iterations)`（该步内）；`Newton = 该步内 BENCH linear 行数`；
  周期平均用 `linear_iterations/newton_iterations` 与 `newton_iterations/accepted`，并先确认 `rejected=0`。
- 核对项：`TS step` 行的 t 是否严格 = step×0.005（无 dt 自适应）；`BENCH asm ... signature=` 在一层/两层两次运行间是否一致；
  `target/rhs_norm ≈ 1e-4`（KSP 容差确实生效）。
