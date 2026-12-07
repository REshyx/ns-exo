# RC 图并集的显式求解器通知候选

此文对应新的默认关闭候选 `-wk_rc_preallocate_graph`。旧 ef3/6cf、2188562/2188693 的失败及软件身份不变；本候选尚无计算节点数值资格。

实际 P1 诊断已证明第一次激活 outlet 时 before/replacement/history 的公开 nonzeroState 均为 2。fresh Mat 的计数大小无法证明持久 PC 的 symbolic 缓存失效。因此每次需要并图时，新的 `wk_rc_graph::Ensure` 都要求完整、同步、调用者拥有的 `PatternChangeHandler`，包含 preflight、commit、cleanup；不把 handler 或 PC 强引用挂在 Mat 上。

`Ensure(wk, matrix, callback, role, &handler, &changed)` 先计算缺失的 owned-row/global-column 图和独立并集，完成 handler preflight 后才调用 `MatHeaderReplace`。原 DM/L2G、固定/variable block、nullspaces、VecType、name/prefix 与受控选项按旧受审路径重建；额外显式设置当前一 local ASM domain/rank 合同的 `MAT_SUBMAT_SINGLEIS=true`。该 setter 不是读取原 hint 的证据。并集完整性检查完成后必须 handler commit 成功，才返回 changed=true 并继续原数值 RC 插入循环。失败不执行原数值插入；替换后 commit 失败可保留部分变更并立即退出，不能恢复或冒认成功。

没有完整 handler 的 2→2 情形仍精确拒绝 `RC_GRAPH_STATE_NOT_NEWER/PETSC_ERR_SUP`；即使 fresh counter 较大，没有 handler 仍拒绝 `RC_GRAPH_HANDLER_REQUIRED`。typed IS13 history 继续拒绝外部已发布的图变化，并逐 callback 扫描真实 MatGetRow；history 不替代实际图检查，也不声称覆盖任意未通知 parent 的外部操作。

共享 `fine_pattern_pc.hxx` 的 Prepare/Commit/Destroy 只借用 PC 和 A/P。Prepare 对已关联的 PC 检查 fixed layout、reuse=false；直接 factor 只支持 LU/ILU 且非 in-place。ASM 只支持已 setup 的单 local domain、RESTRICT、PREONLY+LU/ILU 子解法且非 in-place；用 ISDuplicate+ISCopy 独立保存 outer/inner 内容，不能指针自等代替值比较。未知 type、private options、显式 factor-in-place option、多 domain、未 materialize 的已关联 ASM 均拒绝。未关联或 operators 两侧均 unset 的对象不制造 Mat，不重置其它矩阵。

Commit 在任何 setter 之前重新验证全部绑定、ASM type、IS 内容、factor 配置。仅在 NULL→原 A/P roundtrip 的瞬间强持 A/P，使用公开 PCSetOperators 使其 cached matrix states 失效，再读回 operators/type/reuse 和子域。不会 PCReset_ASM、重造域 IS、改变 factor level、写私有 state。Plan cleanup 后所有短期 IS/A/P 引用应回到基线。

独立 generic 入口是 `DirectPatternContext{pcs, policy, plan, summary, preflight_calls, commit_calls}` 与 `MakeDirectPCPatternHandler(&context)`。Ensure 在成功和失败路径同步 cleanup；之后再 Destroy(plan) 是 null-safe。统计为本 rank 已知 PC registry 的计数，不是 MPI 总和。

生产 dispatcher 先 TS→SNES→KSP 获取借用对象，先 GetOperatorsSet 再 GetOperators；只有当前 A/P 引用 changed Mat 才通知。外层 shell 必须是本项目同一个 CenterlinePC context。Frozen 独立 J 尚未交给 KSP 时，不盲目清理其旧 operators。outer 和 Centerline 的两份 Prepare 必须全部完成后才 commit。Centerline helper 另行处理 inner/post 与确实依赖 changed 的 3D PtAP product，物理 1D coarse 不因 fine 图变化丢弃。

此首版对 associated-unsetup ASM 明确不支持。Frozen callback 在 KSPSetOperators 之前通过不等于生产 TS cold 路径通过；首次 TS 的实际 operator/inner 生命周期需独立小门槛。后续可以审定 cold-path，但不能通过查询而强行 SetUp 或悄然放宽本合同。

全 registry 均先检查 PC 类型白名单，再判断 A/P 是否关联。未知 PC（包括未知 shell）即使 operators unset 或不等于 changed 也拒绝，因为 opaque context 可能另外持有依赖。main 对本项目 shell 的 context 身份授权与 A/P 关联分开；只有已审 context 可通过白名单，但是否实际 invalidate 仍由精确 A/P 关联决定。known ASM/LU/ILU 的 unset/unassociated 保留 no-op，不制造 Mat、不 SetUp；额外 layout/reuse/域/factor 检查仅适用于实际受影响对象。Commit 也核全 registry 类型没有变化。

下一次实际小门槛须保存完整 stored CSR/值、J/RHS、四个原目标真残差、实际 symbolic/numeric 事件、preflight/commit 次数、域 IS 内容、元数据与引用计数。覆盖 0→非零、新 active outlet、重复 callback、新 Mat、图删改精确拒绝、未知 history/private options/in-place/multi-domain 拒绝及 P1/2/4 empty rank。原型 generic 与生产 pair 的资格分开。首次并图同时持有原 FE Mat、RCzero/union 与部分工作区，旧求解 HWM 不是新峰值上界；预分配器在 AXPY 前已释放。
