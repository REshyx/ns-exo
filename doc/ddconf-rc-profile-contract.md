# RC 图策略的公共入口合同

候选源使用两个固定命名 profile：`controlled_rc_graph_off` 与 `controlled_rc_graph`。两者完整保留相应 manifest 中 `controlled.argv` 的次序和值，仅末尾分别增加 `-wk_rc_preallocate_graph false` 或 `true`，并记录 `construction_policy=rc_graph_preallocation_off/on`。小、大两个基础 manifest 都声明这对 profile，原 `controlled` 和其它原字段不变。

公共 `run.py` 将该 flag 作为结构选项，拒绝所有 extra 中的覆盖，包括等号写法。`profile_argv` 还核对固定名称、唯一 flag、完整 controlled 参数与 policy；不能借新名称同时改变物理或容差。这是输入合同，不授予候选 source/build、PC 生命周期或 PDE 资格。

新生产 pair 应分别选这两个名字，不能继续沿旧 ef3 harness 的 `controlled + extra(flag)` 接线。新六组小 TS 应使用 `controlled_rc_graph`，只追加原三步参数。旧 ef3、6cf、正式 APP4c 及其已冻结 `run.py`/manifest 均不改；旧生产 pair 暂停，原失败不重标。

WSL 实际入口进程检查、BC/source 双输入检查和 campaign 检查通过，包含 profile 容差变更、policy 变更、未登记 profile 和尾参覆盖拒绝。它们使用明确的开发 fixture，不是数值 MPI。额外 input-audit 在本机缺少 `libnetcdf.so`，须在已配置 SZ 环境的新冻结 checkout 中执行，不能记为已通过。

下一门槛仍为：实际新 generic 1/2/4 与原生闭包 → 新生产全 stored CSR/J/RHS/四真残差 → 新 source 六组小三步 → 新同 P 容量与正式 source/profile 注册。此入口不会放宽旧固定 cohort 的准入。
