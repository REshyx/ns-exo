# 有界 Jacobian 阶段诊断（默认关闭）

`ns_fem` 新增 `-bench_ijacobian_stages true`，只用于独立诊断 cohort。默认 `false`；`-bench_ijacobian_stage_calls` 默认为 `1`，范围为 `1..16`，只观察最初 N 次 `LoggedIJacobian` callback。到达上限后停止这些诊断调用，后续仍执行原数值路径。此修改没有部署到 APP4c 或任何既有作业，也没有修改正式验收门槛。

在完整的新冻结求解命令上追加：

```text
-bench_ijacobian_stages true -bench_ijacobian_stage_calls 1
```

它不调整物理、容差、迭代次数、RC 权重、稀疏图或预分配。每个被观察的 callback 最多 18 条诊断记录，加一条最终 coverage 记录；不逐 cell、逐 row、逐 rank 打印。原有 timing 输出不属于这个上界。

`BENCH ijac_stage` 给出下列固定阶段的 begin/end：

| stage | 实际包围的原有操作 |
|---|---|
| `wk_update` | `WkUpdateFromLocal`，原有时间步获取、WK tangent 与 centerline time-step 更新 |
| `fem` | 整个 `DMPlexTSComputeIJacobianFEM` 调用；包含它内部的工作和 assembly，不声称是纯积分时间 |
| `rc_insert` | 一次 `WkAddOutletJacobian` 中原有 `MatSetOption`、所有 outlet/owned-row 的数值插入 |
| `rc_assembly` | 该次 RC 的原有 `MatAssemblyBegin/End` |

JacP 与不同的 Jac 分别标注。没有 WK stencil 时不会虚构 RC 阶段。错误发生时原错误照常返回；有 begin 而没有 end 只说明该边界未闭合，不能自行定位其中某一语句。

阶段 start 使用 rank-local 时钟，没有新增 entry barrier；每个 end 使用两次 allreduce 取得 rank elapsed min/max。elapsed 不包含这些 end reductions 和其后的汇总输出，但原有整个 `IJacobian` timing 会包含诊断开销。各 end reduction、矩阵信息汇总及 stdout flush 会增加同步/观察成本，因此这些计时不与未开启选项的正式性能数据拼组，也不能把阶段数值之和当成没有开销的原 callback 时间。

`BENCH ijac_matrix` 在 generic FEM 返回及 RC assembly 返回后检查所有 rank 的 assembled/getinfo 状态。只有全部已经 assembled 且支持 `MATOP_GETINFO` 时才调用 `MatGetInfo(MAT_LOCAL)`；否则明确记录 `info_status=not_measured`，不强制 assembly、不改变矩阵状态。实际类型是记录所示的 `mat_type_rank0`，不是按方法名猜测。

矩阵记录只汇总累计 `mallocs`、`nz_used`、`nz_allocated` 的 rank min/max/sum。这里没有输出 `MatInfo.memory`，也没有将其解释为 RSS。PETSc 48cd 的 SeqAIJ 在 assembly 后才把 pending reallocs 归入累计 mallocs，所以这不是插入进行中的实时扩容次数。若比较相邻记录，必须保持同一个 callback/矩阵身份和已闭合 assembly；它仍不提供复制字节数或单次分配耗时。

开关关闭或 callback 上限用尽后，不调用这些诊断时钟、reduction、MatGetInfo 或输出函数。数值调用与参数的顺序保持：WK 更新 → generic FEM → 原有各 RC 插入及 assembly → 可选原 directional check → 原有退出计时。该分支尚不包含图预分配或数学改造。

验证范围必须区分：源码保留检查与隔离编译可以验证接口/构建；尚未运行的 MPI 数学等价、日志行为和 overhead 不得报告为通过。将来启用须重新冻结源码/构建 receipt，先由独立小例验证同一 J/RHS 与原真残差目标，再决定新的诊断大例；既有作业不能追补这些阶段数据。
