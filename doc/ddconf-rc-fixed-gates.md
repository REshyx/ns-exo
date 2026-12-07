# RC 候选的固定容量与正式入口

本改动只准备外部控制入口，不登记候选成功。`rc_gate_policy.py` 的 `REGISTRATION` 当前为 `None`。新请求在创建准备目录、读取几何 payload、加载硬件 SDK 或运行命令之前以 `RC_POLICY_UNQUALIFIED` 拒绝。模板输出不具执行资格，不能以软件编译成功、旧 f623 结果或调用者 JSON 填充注册表。

旧 schema1 请求不含 `policy_id`，继续使用独立的 f623 tuple、consumer004、六 TS 和旧容量 finalizer 白名单。原冻结 SDK、失败记录、consumer 的真实 job ID 和原资格 schema 均不修改。新外部控制器自身的 capacity helper hash 与旧实际容量 finalizer 的 `31ef...` hash 分开登记。

## 唯一新策略

容量和 formal 请求使用 schema2，且只允许 `policy_id=rc_registered_cpu_aij_v1`、固定五项 APP tuple、`controlled_rc_graph`。未知 selector、旧 profile、graph-off、任意 QUAL 字段、混用四个 legacy consumer 字段、额外 PETSc 覆盖都拒绝。新 protected profile 的 argv 必须逐项等于原 `controlled` 加 `-wk_rc_preallocate_graph true`，保持原物理与迭代合同。

ROOT 在真实小门槛及独立审查完成后，须另提交源码常量；当前代码不能通过命令行、环境变量或请求注册 cohort。固定登记包括：

- APP commit、numerical source collection、binary、实际 PETSc 与 build receipt 的完整 SHA。
- ROOT qualification bundle 和 reviewed source contract 的绝对路径、bytes、SHA。
- generic lifecycle、production pair、新六 TS、3D coarse-cache 四项原始 gate 的固定 kind、scope、结果 FP、原 native terminal FP 和 job ID。
- 新容量 controller 的独立固定 SHA；旧 f623 同 P 容量不能解锁新 APP。
- 新外层 OwnedProcesses 源、其 common 源、实际 cleanup 回归报告的完整 FP。

bundle kind 固定为 `ns_exo_rc_candidate_qualification_bundle`，scope 为 `fixed_registered_rc_candidate_small_qualification`，schema1；其中包含固定 policy、tuple、`qualified_profiles=["controlled_rc_graph"]`、`source_contract`、`gate_contracts` 及上述三个 OwnedProcesses 描述符。ROOT 的完整 pin 承担小资格各自具体语义及实际闭包的独立审查；入口重新 hash 全部小原件，核 gate kind/scope/passed，以及单个匹配 job 的 SUCCEEDED/整型双零退出。它不把独立 coarse-cache bin 冒称为生产 FEM，也不将该 bundle 当成大 PDE 通过。

外层清理仅 RC 路径选用新 helper。旧硬件 SDK002/004 的 worker、index、source contract 不变。实际已导入的 `runtime_probe_common` 必须重新 hash 为同一已审 common 字节，返回其实际路径 FP；不按模块同名或 `sys.path` 猜测，也不替换旧全局模块。新 helper 与固定 common 源在导入前后核 SHA。

## 容量与正式前置

几何相同字节的 HDF5/Exodus 及 exhaustive certificate 可以映射到新 APP，证书仍须实际具有同 P reader。新 tuple 的 P128/P256 容量各自 fresh 执行，不省略 SDK002 observation-only、唯一 public formal E5/RAS/mesh、独立审计及 native finalize。mesh 不建立 RC 图、PC 或矩阵，只证明该新 APP 的构造下界；linear/transient success 仍为 null，性能资格仍为 false。

formal 使用同一共同 `[128,256]` 证书，且对应容量的 tuple、profile、policy、P、source/cache 字节身份和固定 controller 必须一致。旧早期容量不能因几何相同而被提升。formal 的 SDK004 严格逐作业 probe、native capture、同 allocation 的 CPU 覆盖和库证据保持；transient 仍要求同 P、方法、case、profile 的实际 strict linear 前置。注册并不保证矩阵或 factor 的内存足够。

`large_final_audit_plan.py` 只做小元数据材料化。新 declaration 使用 schema2 + 同 fixed policy，十二个 P/方法/阶段组合仍全部保留；重复与失败目录继续加入，不能筛掉。新计划明确 `policy_id`，固定资格的 JSON 和 Python 叶 FP 单独存入 `materialization.rc_qualification_proofs`，避免将源文件误作 JSON 解析。原 `inputs` 及 no-payload-hash 语义保留。正式入口及 transient gate 重核此闭包。

## 只生成不可执行模板

```powershell
python experiments/ddconf/mesh_capacity_gate.py template --ranks 128 --policy-id rc_registered_cpu_aij_v1
python experiments/ddconf/final_solver_gate.py template --ranks 256 --method hand --phase linear --policy-id rc_registered_cpu_aij_v1
```

模板中的 cohort/资格为 null，资源和资格缺失不能绕过。真实 ROOT 注册、新同 P 容量、实际共同 manifest/证书及新 declaration/plan 到位后才允许另作 actual prepare/review。本次实现没有 actual prepare、MPI、调度查询、作业提交或大文件读取。

独立 `verify/check-rc-fixed-gates.py` 只在临时目录、测试作用域内替换 registry 来覆盖路由和语义拒绝；输出显式 `actual_new_cohort_qualified=false`。这些 synthetic records 不是可用资格，生产模块退出测试后仍为 None。原容量、formal、计划材料化控制分别继续运行，以检查 legacy 行为。
