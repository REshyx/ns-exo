# 共同证书到正式求解的执行手册

本页只审查接线与执行顺序，不是实际共同证书、材料化计划、容量或 PDE 成功记录。
下面是前置齐备后供 ROOT 使用的模板；本次未执行材料化/prepare。

## 固定路径与身份

| 对象 | 路径或固定身份 | 用途 |
|---|---|---|
| APP | `/home/share/nsls_chenrl/ns-exo-port-20261119/campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo` | 4c / f623 / binary923 / buildfb1 / PETSc48；保持 Git clean |
| 正式工具 | `BASE/ddconf-final-solver-sdk-20261120/sdk-001/ns-exo` | 9ab 精确源码；index `6f668754…`，publication `b47f0058…` |
| 硬件工具 | `BASE/ddconf-runtime-hardware-probe-sdk-20261120/sdk-004` | 5d / index c055；request.hardware_sdk 必须是此目录 |
| 原生提交工具 | `BASE/ddconf-submit-nodelist-sdk-20261120/sdk-001/experiments/ddconf/platforms/submit.py` | SHA211c；ROOT 唯一提交 |
| 共同小元数据 | `APP/runs/ddconf/controls/final-inputs-001/` | admission 副本、新 manifest/provenance、冻结 declaration、材料化 plan |
| runtime 合同 | 上述目录的 `runtime-contract.json` | 7784B / `eb49846af20cb94109f75ca89e70e4ba48ef423969ee915eb4eb6a8dcc29956d`；无未来观测 |
| runtime 期待 | profile a0c / loader review d172 / CPU class939f | 57 features 的 d22 期待；每个实际 job 重验 |
| 容量工具 | `BASE/ddconf-main-mesh-capacity-sdk-20261120/sdk-002` | 17af / controller31ef；旧 bac28 失败不能替代 |

这里 `BASE=/home/share/nsls_chenrl/ns-exo-port-20261119`。正式工具、硬件工具、submit
工具不可混为同一 SDK。特别是正式工具的 source-index 不是硬件工具的 c055 index。
`PY=/usr/bin/python3.9`；`FORMAL_SDK` 指上表正式工具的 ns-exo 目录，`APP`/`COMMON`
按上表设置。沿用原 a0c profile 环境，不另换 Python 或运行库。
使用脚本的完整路径启动 Python；不要靠任意 cwd、旧 work* 或未审 PYTHONPATH 找模块。
本次只读核验正式 SDK 与 eb498 合同兼容，Owner 实际导入的 common 与 SDK004 同为
4a5 字节，helper 为31ef；没有创建未来 plan 或执行硬件/solver。

## 一次冻结共同输入

1. 等实际 reader128、reader256、穷尽逐字节比较、geometry 与原生闭包全部通过，
   得到全新的共同 admission。必须是 schema2/streaming-exhaustive-v1，实际和期待读者
   都**恰为** `[128,256]`；generation、仅 reader emission、早期 `[128]` 或 toy 不能替代。
2. admission 以新文件 byte-for-byte 复制到 APP 内并核源/目标 SHA 与 bytes。不要对它
   json dump、改路径、补 passed 或覆盖旧证书。其内部指向外部不可变 conversion/reader
   目录的小 proof 绝对路径可以保留；这些原目录必须一直可读。物理 cache/Exodus 本体
   则须是 APP 内已有的同字节文件，不能用逃出 APP 的 symlink 绕过 `in_root`。
3. 用 APP4c 自带 cache_case.py 创建新共同 manifest，保持所有原 case、profile、method
   与物理配置。已有容量使用过 `fine1-red1-cache` 不冲突：它属于另一个 manifest。

```bash
# 仅模板：CERT/CACHE 必须来自真实闭合产物，不重新复制大 cache。
"$PY" "$APP/experiments/ddconf/cache_case.py" --root "$APP" \
  --base-manifest experiments/ddconf/manifest-large-v4.json \
  --case fine1-red1 --new-case fine1-red1-cache \
  --admission "$CERT" --cache "$CACHE" --output "$COMMON/manifest-common.json"
```

cache_case 真实检查 cache/source payload 和 proof 闭包，会进行原公开入口规定的大文件
哈希；本手册没有执行它。它同时生成 `.json.provenance.json`，不能只手写 case 字段。

4. ROOT 从当时的 tracked prospective plan 生成**独立新文件**
   `COMMON/final-declaration.json`。status 使用既有 `declared_not_submitted`，十二个
   planned_first_pass 仍全为未执行；填实际共同证书/manifest 身份，保留几何、容量和
   历史失败分项。不是把 geometry/materialization 通过改写成 solver 已完成。
   所有行保留同一 campaign、case 和原受审 APP 五 pin。不要绑定会继续更新进展的
   tracked plan，更不能 symlink/hardlink 到它。以后 P256 容量通过也不修改这个冻结文件；
   新进展写另一份 ledger，实际 per-P capacity 由各 solver request 单独绑定。
5. 共同 admission/manifest/runtime 合同齐备即可材料化；**不必等 P256 main 容量**。

```bash
D="$FORMAL_SDK/experiments/ddconf"
"$PY" "$D/numerics/large_final_audit_plan.py" create \
  --declaration "$COMMON/final-declaration.json" \
  --manifest "$COMMON/manifest-common.json" --manifest-sha256 "$MANIFEST_SHA" \
  --admission-sha256 "$JOINT_ADMISSION_SHA" \
  --runtime-contract "$COMMON/runtime-contract.json" \
  --runtime-contract-sha256 eb49846af20cb94109f75ca89e70e4ba48ef423969ee915eb4eb6a8dcc29956d \
  --linear-repeats 002 003 --output "$COMMON/final-audit-plan.json"
```

无额外历史 attempt 时为24行：12首轮（2P×3方法×linear/transient），加12个 linear
002/003。已有合法命名失败目录也保留，可能多于24；不按 acceptance 过滤。计划成功只
绑定小证据身份，不重作几何准入、运行 solver 或接受任何 future runtime 证据。
共同 manifest、证书、runtime、冻结 declaration 和 plan 此后都不原地更新。

## 每个 P / 方法的独立启动前置

- 每个 solver prepare 都必须有**同 P 的原始 actual capacity-final**，kind 为
  `ns_exo_mesh_capacity_final`，由31ef原不可变 controller 独立 finalize 通过。
  不用 tracked compact、派生 probe replay、旧失败行或别的 P 的 DOF 推断替代。
  它可以是早期 `[128]` 证书，但 cache/source bytes 与 SHA、APP/source/build/库必须
  相同。正式 linear/transient 的 certificate/manifest 则统一使用上面的最终共同版本。
- P128 已过容量时，可在共同输入闭合后启动其首轮，同时在其他独占节点做 P256 容量。
  不会由此放行 P256 solver；后者仍要真实 P256 capacity。
- 先用正式 `final_solver_gate.py template --ranks P --method M --phase linear` 生成草稿，
  再由 ROOT 填全部文件描述符、实际 resource_review_basis 与正有限时间/内存。
  template 的 null 不能执行。files 还须有原 consumer004、native、profile closure、
  六真实 TS 的固定资格文件，以及 profile/review/CPU class/submit 工具。
  `capacity_final` 指原始终态 final；`final_plan` 指冻结共同 plan。
- memory 至少不低于同 P 实测 mesh max-rank HWM；这只是下界，**不证明**矩阵、GMRES、
  ILU、粗空间与因子也装得下。ROOT 根据实际容量和方法风险审定，不能把初始3072当已证足够。
  hardware_child 固定120，postprocess 为P128=60/P256=90，hardware_wrapper 至少300/330；
  public_cli 大于 solver_child；native 至少覆盖 wrapper+public_cli+postprocess+60。
  不能照抄 P4 的90/15/240预算。
- campaign/run_id/plan_id 必须和冻结 plan 完全相同。默认节点过滤仅 `!cn12062` 或无过滤，
  不能私改 native argv 选节点或传其他 profile/tol/额外结构参数。

```bash
"$PY" "$D/final_solver_gate.py" prepare --request "$REQUEST" --output "$FRESH_PREP"
```

prepare 重验共同小闭包、用**原容量 SDK**新输出重做 finalize、核 build/source，再做
实际 hardware plan、public dry-run 和 native dry-run。ROOT 完整审阅 review-bundle、
输入前后 SHA、实际 argv 和新 run 目录后，唯一提交保存的完整 argv，并及时启动草稿
中的一次 login observer，jobID 必须替为该次实际提交ID。不要自行重拼 bootstrap。
同 allocation 先 strict SDK004 probe，再唯一 public solver；每次都要真实 CPU/7库/
native/proc/binding/实际 main CPU 覆盖。小 P4、别的 job 或通用 passed 不能替代。

## transient、重复与收尾

transient 对应同 P/方法的实际 controlled linear 必须 strict passed；入口在 prepare
和启动前两次调用 gate-transient。共同 cohort、case、profile、manifest、admission、
binary、数值 source 与 runtime 合同均相同；允许别的方法失败和其他待测行仍缺失。
extra_argv 只有 `[-ts_max_steps, 3]`；原真残差和 BDF2 三步/SNES 正常门槛不变。

**当前大 controller 没有自动强制 002/003 的“先001通过”规则。** ROOT 启动同 P/方法
002/003 前，须保存全 batch 的只读新快照，逐行核001的 passed、
independent_run_acceptance、numerical_and_original_evidence_acceptance、
execution_contract.passed、levels.linear_passed、唯一原target linear_check、
runtime_contract.performance_qualified/timing_qualified 都通过，再由 ROOT 记录这次前置
核验通过并唯一提交。
预声明 repeat 行不是启动许可。001失败不能用002/003偷换成“已通过首轮”；另行审定
失败后的新实验/新计划，并保留原失败。每个合法 repeat 都是独立 job/probe/launch，
不能复制同一个 launch 改 runid。

ROOT 可将 P128首轮与 P256容量并行放在不同独占节点；初次 setup 时间明确标注可能共享
DTFS。正式重复计时后续顺序运行，并记录缓存/并发背景；不把首轮并发和顺序重复盲合。
主计时使用完整 BENCH frozen KSPSolve；linear monitor window 只作诊断。

原生真正终态后，用原 source SDK 对新输出做一次 finalize。canonical runtime 已写过时
不再重跑 one-shot finalize；之后只运行 large_batch_audit 对冻结 plan 做 read-only 审计。
construction、linear、transient 分层：各自 pending/失败行保留，其他行未做会使整批
passed=false，但不推翻已经完整通过的 selected run，也不能拿失败时间作 speedup 分母。
kernel unknown 原样保留；actual performance_qualified 仅是该行资格，不证明粗算子相同、
全场相等或自动产生 scaling 结论。

源码接线依据：cache_case.main / run.in_root、check_cache_admission、
stream_cache_proof_inputs；large_final_audit_plan.declaration、final_metadata、create_plan、
gate_transient；final_solver_gate.metadata、capacity_prerequisite、prepare/run/finalize。
APP4c 与正式工具9ab的 run.py、cache_case.py、manifest-large-v4.json 逐 Git diff 无差异，
因此公开映射和材料化的校验语义没有版本分叉。
本次检查没有改变这些代码、FEM、profile、审计门槛或任何 frozen SDK。
