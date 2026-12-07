# RUNNING 原生资源记录的冗余字段

实际 SDK003/005 作业 2186342 仍为 FAILED：登录观察者的唯一 query 正常退出，
但旧 parser 强制要求 `resReq.affResource.core`，故未发布 observation。计算端
原 90 秒等待到期，无 launcher、worker 或 PDE；不以新解析解释覆盖旧失败。

同一作业的原始 RUNNING JSON 没有 `resReq.affResource`，原始 FAILED 终态才有
`{"core":1}`。RUNNING 时已经明确提供 `affinityRequest=["core[count=1]"]`、
`hasResourceAffinityReq=true`、`resAlloc.cpu=1`、P/N/ppn、内存及独占；原始
submitted receipt 也有 core1。实际原件固定在 `verify/fixtures/native-running-2186342`。

新独立版本只针对这项表示差异：键存在时必须是整数 core1，core2、空对象、
bool、显式 affinity=false 或错误类型均拒绝。键不存在时，上述实际 affinity、
true 标记、实际单 CPU 分配及原提交必须全部具备；P/N/ppn/host/内存/独占规则
保持。新 typed observation 额外写
`core_request_evidence_source=running_native_affinity_request_and_actual_allocation`，
不伪造 `resReq.affResource`。CPU、kernel 矛盾、库、源码、nonce、原子发布和
main 覆盖规则均不改变。

只读实际记录回放与反例通过只证明新 parser 能解释此原生格式，不能重新接纳
2186342。SDK003 保持冻结，下一次实际试验必须使用新 SDK/source pin 和新目录。
