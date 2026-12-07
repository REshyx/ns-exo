# P256 三方法004：原生主机表示协议重试

P256 首轮三个原生作业均在硬件观测通过后、主 solver 启动前，被冻结 consumer 的
`Native exclusive actual hosts differ` 拒绝。已闭合的 RAS/job2187551 原例中，原生
`taskExecNodes="cn[12162,12172]"`，count=2；逐主机资源表、实际 allocation 与 probe
各128 rank 完全同源。SDK004 producer 使用逐主机资源表和 allocation；旧 consumer
把 bracket 表示直接按逗号/空白切开。新 consumer 的解析与拒绝控制由 ROOT 独立审定，
不能删除 host/count/witness 检查，也不能把 producer passed 标记当全部主机证明。

`large_p256_protocol_retry_plan.py` 是独立的小 metadata helper，不改 parser、APP、
profile 或原 SDK。它使用相邻 `large_protocol_retry_plan.py` 的有界读入、指纹及
不可覆盖写入函数；发布 helper 时两文件都须逐 SHA 冻结。入口需要：

| 参数组 | 必须绑定的实际小证明 |
| --- | --- |
| parent-plan + SHA | 已存在的25行 `final-inputs-hand004-001/final-audit-plan.json`；ROOT公布7226fb7f… |
| source-index/publication + 各SHA | 新 SDK003 的实际发布 JSON，不能拿 SDK002 替代 |
| reviewed-source-commit/change-commit/consumer-sha256 | ROOT 审定新 parser source、review commit 及 runtime consumer 完整SHA |
| required-publication-check，可重复 | 新 host parser 实际发布检查名；连同之前6组SDK检查全部必须通过 |
| 每个方法的 failed-execution/terminal/final + 各SHA | 三个原FAILED作业的原始 execution、原生终态、原SDK one-shot失败finalize |
| output | 全新路径；旧 COMMON、25行 plan 与所有失败原件均不覆盖 |

例如 `--ras-failed-execution` 与 `--ras-failed-execution-sha256` 明确绑定一份原 execution；
`centerline` 和 `hand` 同理。不是重新 query 原生作业。helper 还重核每个 execution 指向
的原 preparation、独立 jobID、同 P/方法/common manifest/admission/APP source 身份。
原 FAILED 必须非零、原 execution 只有一条实际成功 probe command、主程序未启动且
错误精确属于上述 host 协议、原 finalize=false。无关 startup、已经尝试的 PDE 或别的
方法的失败不能套作本次协议重试。

输出保留25行和所有既有字段逐结构相同，包括 hand128004 条件性基线、旧 materialization
及 runtime 合同；仅追加 `linear-p256-{ras,centerline,hand}-004` 和独立
`p256_protocol_retry_revision`。共28行，原001的FAILED与002/003计时重复全部保留。
新增 inputs 只含12个 JSON 小证明，generator `.py` 单独作为 provenance。

三条004当前 `retry_PDE_passed=null`、`retry_performance_qualified=false`，各自条件性
baseline 的 `candidate_currently_accepted=false`。只有同方法、同 P 的004后续实际严格
数值/runtime/profile/native 全部通过，ROOT 才能用其放行相应 transient001及002/003。
不同方法的通过不能互相借用；失败用时不得当速度比分母。重复前置仍须 ROOT 显式保存
全 batch 的新只读快照，现 controller 不自动从这些声明启动或放行重复。

本次只提交代码和 synthetic 控制，没有实际 SDK003 hash/pub、没有创建共同计划修订。
ROOT 获得最终 pins 后可用 `--help` 列出的完整 SHA 参数执行一次 helper，记录新28行
plan 的实际指纹，再用新正式 SDK003 为三个004分别 fresh prepare/预览/审查/唯一提交。
原 hand128004和中心线活作业按各自冻结 source 继续，不修改其计划或收尾语义。

控制入口：`verify/check-p256-protocol-retry-plan.py --output FRESH.json`。它只生成明确
synthetic 的少量 JSON，核 append-only、原字节不变、未接受的独立基线、缺证明、旧证书、
错 source/hash、失败发布、三个方法的 main 已启动/无关错误/被提升的终态或finalize、
错 preparation/common输入/APPcohort 与不可覆盖输出。它不是实际 P256 solver 或性能证明。
