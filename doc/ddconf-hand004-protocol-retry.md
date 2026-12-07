# hand004：原生启动前协议重试计划

原 hand001/job2187175 在硬件探针返回后、public solver 启动前失败。原始 SDK001 将
两个真实采样窗口的256个 envelope 误要求为恰好128个 envelope；新 SDK002 检查所有
window，不按 rank 去重，也不放宽任何 CPU/context/sample 检查。原 FAILED、原失败
finalize、未创建 public run 的事实永久保留；这不是手工粗空间的 PDE 收敛失败。

`large_protocol_retry_plan.py` 只读取有显式 SHA 的小 JSON：原共同 plan、原失败
execution/native/finalize 和新 SDK002 的 source-index/publication。还沿原 execution
核准备文件。它不重验大 payload、不启动准备或 MPI，也不把发布检查当运行成功。
原24行与 materialization/runtime/cohort 等所有原字段逐结构保留，仅追加
`linear-p128-hand-004` 和单独的 `protocol_retry_revision`。原计划文件不可覆盖。

004 是协议重试，不占002/003计时重复编号。只有004后续实际 strict 数值、主程序 CPU
覆盖、profile、输入/源码/库闭包和原生终态全通过，才允许 ROOT 将它作为同 P/方法的
`transient-p128-hand-001` 及 `linear-p128-hand-002/003` 的基线。新 metadata 的
`candidate_currently_accepted=false` 不会自动改为 true；实际审计才是启动前置。
现有 controller 不自动执行计时重复前置，ROOT 每次启动前须保存原 batch 的新只读
快照，核004的完整严格通过项。001失败仍在全部批次和结果表内，不能作速度比分母。

下面是给 ROOT 的命令草稿，本次开发**没有执行**实际计划修订。`RETRY_TOOL` 应指本次
新 helper 的独立冻结副本；不把新脚本写入已有 SDK002、APP 或 COMMON。source-index
和 publication 绑定同一已发布 SDK002；publication 的实际文件名是 `publication.json`。

```bash
BASE=/home/share/nsls_chenrl/ns-exo-port-20261119
APP="$BASE/campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo"
COMMON="$APP/runs/ddconf/controls/final-inputs-001"
SDK2="$BASE/ddconf-final-solver-sdk-20261120/sdk-002"
FAILED="$APP/runs/ddconf/submissions/linear-p128-hand-001/independent-observation-001"
"$PY" "$RETRY_TOOL" \
  --parent-plan "$COMMON/final-audit-plan.json" \
  --parent-plan-sha256 118ae6ac1c39cbe6fd20c75b6aedddc3ef47984e19c94a17d252527ce56f8d22 \
  --failed-execution "$APP/runs/ddconf/controls/linear-p128-hand-001/execution/solver-execution.json" \
  --failed-execution-sha256 1ebc038734ee29fc975bdacd62ff7712be1b6d7e5c2597d34f363bd06e5fb7cb \
  --failed-terminal "$FAILED/native-001.stdout" \
  --failed-terminal-sha256 e19d0832fe1e4b7670f042926f3870184e11b05b22f64d9b13b833d608029540 \
  --failed-final "$FAILED/linear-final-001.json" \
  --failed-final-sha256 a8f9e8c1c32ddc6f70059cada7d3f33cc585c791f2040fe33057f86fb149c92c \
  --source-index "$SDK2/source-index.json" \
  --source-index-sha256 a5976a0d005538be7360ca2878fac611c9a5c0380639e30ef0eac248ce8e9bd1 \
  --publication "$SDK2/publication.json" \
  --publication-sha256 fc23567c3c151e942caf9519f8c21c0e7974ff142fb95908000fe3cc0419060c \
  --output "$APP/runs/ddconf/controls/final-inputs-hand004-001/final-audit-plan.json"
```

新 plan 的 materialization.inputs 保持原样，新增证明放在独立 revision.inputs，全部
为 JSON 小证明。generator `.py` 指纹仅为 provenance，不混入会逐个 JSON 解析的
materialization.inputs。新 SDK002 的数值 APP、硬件 SDK004、共同证书/manifest/
declaration/runtime 合同均不变；ROOT 后续 hand004 request 仅引用新 plan、新 runid
和新 SDK002，完整 fresh prepare/public/native dry-run 后另行审查并唯一提交。

004通过后，瞬态门槛仍使用原 `large_final_audit_plan.py gate-transient`，显式传
`--linear-id linear-p128-hand-004 --transient-id transient-p128-hand-001`；同 P/method/
profile/physics/source/input/runtime 的实际严格验收不变。没有通过的004不能放行后续行。

独立控制用 `verify/check-protocol-retry-plan.py --output FRESH.json`。它只创建明确标为
synthetic 的小 metadata，检查 append-only、原文件不变、条件性基线、错误 hash、缺行、
旧 source、失败发布、已经启动 main、无关启动错误和不可覆盖输出；不造实际大计划成功。
