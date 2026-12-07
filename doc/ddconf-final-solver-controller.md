# P128/P256 正式求解的外部统一入口

`experiments/ddconf/final_solver_gate.py` 每次只管理一个公开的
`run.py run --experiment E5 --role formal --profile controlled`。
方法限定 `ras|hand|centerline`；阶段限定冻结 `linear` 或 `transient`
的三步积分。它不提交作业、不查询调度器、不修改 APP、FEM、profile 或容差。
原生提交与登录侧一次 RUNNING 查询仍由 ROOT 负责。

目前没有实际共同 `[128,256]` 最终证书、最终映射 manifest 和通过的主程序容量结果，
因此本次交付只有协议、拒绝测试与未执行的命令草稿；没有成功的真实 prepare、
原生预览、主程序求解或性能结果。`template` 的时间和内存为 `null`，不能执行。

## 严格前置与证据层次

1. 最终 schema2 `streaming-exhaustive-v1` admission 必须实际通过、读者集合恰为
   `[128,256]`；generation、toy `[1,2,4]` 或早期 `[128]` 不能替代。
   manifest/provenance、原始物理 profile 与材料化的最终审计计划必须相互绑定。
   十二个声明行必须完整保留；缺失、失败和后续重复也保留。
2. 每个 P 都需要其主 APP `phase=mesh` 的实际 finalized capacity。该容量可以使用
   早期 `[128]` 证书，但 APP/source/build/PETSc、源 Exodus 与 cache 字节身份必须与
   正式求解相同。入口调用其**原不可变容量 controller** 再次 finalize；只登记修复版
   `31efa0b5…` / `17afc722`，拒绝旧 `bac28…`。独立 Python 进程避免 SDK002 与 SDK004
   模块混用。容量的最高 rank HWM 只提供内存下界，不能推断求解一定装得下。
3. APP 固定 `4c6568e…` / 数值 `f623735c…` / binary `92332297…` /
   build `fb1c18f7…` / PETSc `48cd4c9e…`。consumer004 与六组真实小 TS 的原始资格
   文件也须精确匹配。旧 consumer 失败、派生对账和旧 551 数值不能替代。
4. 同一分配先运行 SDK004 `5d706cbc…` / index `c0553982…` 的严格硬件探针。
   固定 NEON profile `a0c1b98c…`、loader review `d172aac1…`、预声明 CPU class
   `939f5840…`，使用 `external_login_observer_v1` 和
   `native_exclusive_allocation_v1`。ROOT 登录侧 observer 只查自己的 RUNNING 作业一次。
   nonce、request、source intent、提交、原始调度事实和 observer 身份均由独立审计重算。
5. 探针通过后才能启动唯一 public solver。每个主进程实际单核 CPU/socket/core 必须
   被同 job、同 host 的探针覆盖；不能套用小 P4 或另一个 job 的硬件结果。
   每 host 七个数学库的字节身份与 build 一致；`kernel_cpuset=unknown_unreadable`
   原样保留，不能改成内核隔离已观测。已知 mask 矛盾一律拒收。
6. transient 在 prepare 与实际启动前各调用 `large_final_audit_plan.gate_transient`。
   必须是同 P/方法/case/controlled/manifest/admission/build/数值与 runtime 合同的
   **实际严格通过** linear；其他方法失败或尚未运行的 transient 不阻止该前置判断。

输入 admission/plan/provenance 的检查只证明小证据链身份和穷尽比较的原始凭据完整，
不会重新声称缓存几何正确或重新扫描大 payload。实际 public dry-run/run 仍执行自身
完整输入、二进制和运行库闭包验证。入口不增加一遍 cache/Exodus payload hash，
也不导出大 J/RHS/物理场。

## prepare / run / finalize

先在外部、将来新冻结的工具 SDK 上写静态草稿：

```bash
python3 final_solver_gate.py template --project "$APP" \
  --ranks 128 --method ras --phase linear > request-draft.json
```

ROOT 根据实际同 P 容量与 solver 风险审定 `resources.memory_mib_per_rank`、
`resource_review_basis` 和全部正有限 `deadlines`，填入真实小文件指纹。
默认声明仍为 pending 时不得把它当成成功的最终审计计划；共同证书/容量到位后，
ROOT 才显式更新既有 active 状态并材料化计划。

```bash
python3 final_solver_gate.py prepare --request request-reviewed.json \
  --output "$APP/runs/ddconf-final-solver/prepare-UNIQUE"
```

成功的 prepare 才会创建：

- 实际 SDK004 只读 `hardware-preview.json`、public `public-preview.json`；
- 不可变 `preparation.json`，保存小文件、源码、build 与原命令指纹；
- 实际 native adapter `--dry-run` 的 `native-preview.json`；
- `review-bundle.json` 中仅供 ROOT 审核的唯一 submit argv 和登录 observer 草稿。

完整 `review-bundle` 不存在或原生预览失败时，即使留下 preparation 中间文件也不能
执行。输出不覆盖；未知请求字段、额外 PETSc 参数、其他 profile、additive、weight0、
单节点 P256、无界预算与声明标签不一致都拒绝。P128=1×128、P256=2×128，
core1/exclusive/TCP/单线程固定。

ROOT 提交原生 argv 后，bootstrap 校验 profile、controller SHA，等待自己的
submission receipt，然后进入：

```bash
python3 final_solver_gate.py run --preparation PREP/preparation.json \
  --preparation-sha256 ACTUAL_PREPARATION_SHA
```

`run` 用已审 `OwnedProcesses` 管理内部阶段；内层依次为 strict probe 和唯一 public
solver，失败不自动重试。每个 launch 的原证据和 owned cleanup 保留。原数学参数不变：
multiplicative、weight1、controlled dt=.001；三步只增加 `-ts_max_steps 3`。
profile closure schema2 记录实际受管 controller 子进程退出码、前后 profile SHA、
同 job probe/main 引用。该退出码 scope 明确属于 controller 子进程，外层原生终态仍必需。

运行时只写 `runtime-execution-pending.json`，绝不把未收到的 native terminal
填成通过。ROOT 保存真实终态后，离线调用：

```bash
python3 final_solver_gate.py finalize --preparation PREP/preparation.json \
  --native-terminal ACTUAL_NATIVE_STDOUT \
  --native-terminal-sha256 ACTUAL_NATIVE_SHA --output NEW_FINAL_JSON
```

finalize 重读原 execution/cleanup、全部小输入与原始终态，先审 runtime candidate、
原 public 数值结果与保留全部行的候选 batch；通过才发布预声明的 canonical
`runtime-execution.json`，再对原最终计划做完整 batch 回放。其他未执行/失败行仍在
snapshot 中，单次成功不把整批改成成功。失败 candidate 留在独立新目录，不污染 canonical。

## 数学、容量与性能的解释边界

`construction ≠ linear ≠ transient`。linear 独立从实际 BENCH 的 b_norm、原 profile
容差和 true residual 重算；transient 还必须满足受审 BDF2/.001/none 三步协议、
accepted3/rejected0、正常 TS、全部 SNES 正常 norm reason 与计数一致。不存在的数据
不能由小 fixture、原生 SUCCEEDED 或 generic probe passed 推断。

最终 JSON 分列 `numerical_and_original_evidence_acceptance`、
`runtime_contract_passed`、`performance_qualified`；未审到数值时保留 null。
原生或硬件合同失败不自动归为 PDE 数学失败。失败用时不能作为 speedup 分母。
完整 BENCH frozen KSPSolve 才是主计时；monitor window 仍是诊断，不冒充跨方法统一纯迭代。
通过一个 run 不证明全场相等、相同粗算子、P256 可扩展性或十二项全部完成。

验证入口：`python verify/check-final-solver-gate.py --output FRESH.json`。
其中成功 fixture 明确为 synthetic 小元数据，并显式替换测试 pins；不生成实际资格。
缺最终证书、早期证书、坏容量、启动前 linear/probe 拒绝和失败 candidate 均有控制，
测试不调用 MPI、调度器或扫描大文件。旧严格数学/TS/runtime 审计规则没有放宽。
