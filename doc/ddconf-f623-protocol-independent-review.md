# f623 冻结线性与 BDF2 协议独立源核

本审查比较提交 `551559f4c0081bad3c69f0ac9b3a7b8e1dd6aade` 与 `96649af8be69989f41684aa2c0ff38550fab495f` 的实际 Git 内容。新数值源码集合为 `f623735c2cf65f4f2ef41fa40f12265afd29e04089b8c041fe6ac945d6f374c6`，FEM 为 `36d297eb…`。只读源码及已经闭合的小 helper 证据，没有修改 FEM/auditor、提交作业或重复轮询原生任务。

结论是冻结线性与 BDF2 启动的**源码协议有依据，可以用于新小 PDE 门槛的来源登记**；真实生产 residual、Jacobian、BC、J/RHS 与 TS 仍需另行验证。[配套 JSON](../experiments/ddconf/evidence/20261120/f623-source-protocol-independent-review.json) 保存逐函数 body/完整定义 SHA、源行、变化清单、实际 PETSc 来源和条件。

## 精确比较的范围

| 范围 | 比较结果 | 可支持的结论 |
| --- | --- | --- |
| FEM 中 24 个协议函数 | body 与完整定义逐字节一致，包括 `BenchFrozenSystem/SolveNS/Run`、`LoggedIFunction/IJacobian`、KSP pre/post hooks、snapshot/replay、WK SNES/PostStep、`SetupProblem/CoarseCopyDiscNoBoundary/CreateMesh/ProcessOptions` | 冻结装配入口、阶段选择和相应控制流未由此次修复改变。 |
| `centerline_pc.cxx` | 整文件逐字节一致，30 个函数逐一相同；header 也一致 | coarse operator/solver、transfer、setup、local/coarse apply、乘性/加性组合及默认策略源码未变。 |
| FEM 整体 | 整文件不同；解析覆盖函数 151→150，新增 1、移除 2、改变 13 个 body | 不能称所有 FEM 不变，也不能复用旧版数值矩阵作为新版物理结果。 |

新增函数是 `MeshIsSimplexCollective`；移除的是 `StabDestroyMetrics/StabIsotropicMetric`。改变的 body 为 `SetupDiscretization`、度量 `Precompute/Lookup/UpdateState`，以及九个稳定化 residual/Jacobian 回调。

`SetupDiscretization` 改为逐 cell、跨 rank 一致的 cell family 选择。度量从 volume-keyed array/static cache/fallback 改为每层 P0 辅助张量，并在空 rank 可能跳过 cell 积分前集体创建 coordinate field；回调贯通 `NfAux/aOff/a`。原度量、tau、动量及 Jacobian 公式的保留另有十五项精确审查。**正确 G 的单元对应关系可以改变实际 J/RHS 和 Galerkin 粗矩阵，即使这些协议/PC 函数完全相同。**

## 冻结系统

新旧 `BenchFrozenSystem` 均在 `t=dt/2`、`shift=2/dt`，对同一个初始 global free state 装配 `rhs=-F(t,u,0)` 与 `J(t,u,0,shift)`。`SolveNS` 先将新 global solution Vec 清零；frozen 路径将 `udot` 和 correction 清零，调用 `TSComputeIFunction/TSComputeIJacobian` 后直接求解 correction，不接受 TS 步或执行 Newton 更新。相同 source 的 compare 模式才在同一 J/RHS 上切换加性/乘性。

“零初值”指 free/global 向量，不表示将时变入口 essential BC 也置零；局部边界值通过 PETSc 在该装配时刻插入。`BenchLinearEnd` 的独立 `||b-Jx||`、原 `max(atol,rtol*||b||)` 及 reason 检查源码也保持不变。更严格的实际验收仍须读取原始日志与有效 options。

## BDF2 启动与三步计数

实际 pinned PETSc `bdf.c` SHA 为 `b5cd4f61fd7015784811165c07c07bbe0194df0c14d81a06aa2324436db93fd4`。`tscreate.c:43–51` 初始化 time=0、steps=0、restart=true；`ts.c:4182–4189` 在 fresh solve 重置启动状态，成功一步后 `3603–3607` 清除 restart。

`bdf.c:218–243` 的二阶 restart 先做 `dt/2` 的一次 `SNESSolve`，`248–302` 再对每个完整 accepted step 做一次。由 `LagrangeBasisDers` 独立有理数推导的阶段为：

| SNES 求解调用 | `t/dt` | `shift*dt` | 是否完整 accepted step |
| --- | --- | --- | --- |
| 初次半步启动 | 1/2 | 2 | 否 |
| 第一完整步 | 1 | 3 | 是 |
| 第二完整步 | 2 | 3/2 | 是 |
| 第三完整步 | 3 | 3/2 | 是 |

因此，在 fresh time=0、固定正 dt、BDF order2、adapt none、无失败/拒绝/事件/rollback/额外 restart 的条件下，三次完整 accepted step 对应四次 `SNESSolve` 调用。它不是四次 Newton iteration，也不是四次 KSP；`TSGetSNESIterations/TSGetKSPIterations` 返回累计迭代数。

controlled profile 本身仍为 `-ts_max_steps 1`，三步必须由审定的新控制器显式覆盖。`dt=.001` 时实际 gate 仍须核 accepted=3、rejected=0、t=.003，以及全部 SNES/TS 正常原因和每次 KSP 原真残差门槛。源码推导不能替代这些观测。

## 未改变的 coarse/local 策略

`ClSetCoarseSolver` 的源码默认仍是 PREONLY+LU、显式 MUMPS、`coarse_` prefix，随后允许 recorded options 覆盖。`CenterlinePCCreate` 默认非 Galerkin 的 1D Stokes，`CoarseMeshPCCreate` 显式 Galerkin；权重默认一。`ProcessOptions` 在 active bench 默认乘性、bench off 默认加性，显式参数可以覆盖。

加性 apply 为 local PC 后加 coarse(x)；乘性为 local→当前矩阵残差→coarse→残差→post local，独立 post ASM 若启用必须匹配子域。shell 每次 setup 转发当前 operators、Galerkin rebuild 与 coarse factor setup 的源码均未改变。这里证明默认和控制流未由 G 修复改变；实际 factor、composition、子域和迭代设置须以对应 run 的证据为准。

PETSc `48cd4c9e…` 的一致性依据来自此前已审 attempt 002 的实际 build/current dependency fingerprints 与 P1/P2/P4 final launcher。它是已有身份佐证，不是本次新 PDE 结果，也不把该 helper 的成功升级为九个生产回调、BC/Jacobian 或 TS 已通过。
