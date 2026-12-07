# 提交前启动的 SDK004 queue broker

本工具先进入 READY，再由 ROOT 唯一提交，解决排队超过旧 login observer 等候时限后，恰在操作续接空档启动的问题。它不提交、取消、重提或查询作业；排队阶段只轮询预定共享文件。事件验证通过后，只启动一次冻结 SDK004 observer，由 observer 执行自己原有的一次 `djob -ll -J`（query12s）。计算端 wait90 与 SDK/APP 都不修改。

先完成原 prepare 与 ROOT review，再用**独立冻结工具**生成配置：

```text
runtime_probe_queue_broker.py prepare --preparation PREP --root-review ROOT_REVIEW --native-preview NATIVE_PREVIEW --broker-output FRESH_BROKER_DIR --output FRESH_CONFIG
runtime_probe_queue_broker.py arm --config FRESH_CONFIG --config-sha256 ACTUAL_CONFIG_SHA
```

第二条需保持后台运行并保存 stdout/stderr。只有 `READY.json` 完整发布、`heartbeat.json` 的 config SHA/READY 身份相符、phase=`waiting`、时间新鲜（≤5s）且目标 SUB/request 仍不存在时，ROOT 才执行原来审定的唯一 submit argv。READY 记录 owner host/PID/start ticks；同一 login host 可另外只读核 `/proc`。共享 heartbeat 是进程持续写入的观察证据，不冒称跨 login host 的内核 PID 查询。提交前不能仅看旧 READY 文件。

`prepare` 固定原 preparation、ROOT review、关联 review bundle、完整 native preview、final-plan source commit、SDK004 index `c0553982...`、observer `09673261...`、CLI `0a8a14fd...` 及实际 broker 源码。review 必须为 passed 并绑定 preparation；preview 也必须通过 review/bundle 绑定。原 bootstrap 的 preparation 路径/SHA、P/N/core1/exclusive 与所有预览静态资源/command/script 字段必须明确匹配。

启动时预定 SUB 目录、request（含 pending）、observer lock/response/capture/native stdout/stderr、probe result 必须均不存在。输出目录也必须全新，所有 owned 路径及祖先拒绝符号链接。已有 attempt 不会复用或改写。配置不可信到不能安全选择输出路径时，只返回失败到调用者保存的 stdout/stderr；不会为了留下 JSON 而覆盖既有记录。

队列文件等候默认仍为 3600s；新配置可显式 `--queue-wait-seconds 43200`，整数范围 1..86400s。该选项仅延长登录节点等候未来 SUB/native-allocation request 文件的排队阶段，poll 0.2s、heartbeat 1s 不变。READY 与 config SHA 明确绑定该时长；不能在已启动合同临近到期时改文件来续期，也不修改任何现有 SDK001/3600s 合同。submission 部分写入的 JSON 只允许一个有界发布宽限；不会用未知内容继续。实际提交成功后，全部静态 receipt 字段逐项等于原 native preview，且必须有真实 numeric jobID。接着用冻结 observer 的 `validate_request` **纯文件函数**验证 nonce、source intent、source/input/SDK、submission/allocation snapshots 和同一 APP/P/N，才记录唯一 invocation。

旧 query、lock、observation 或已结束的 probe 一律拒绝。request 相对 login 时钟超过 60s、或未来偏差超过 5s，也拒绝为过期/顺序未知，保留计算端原 wait90 的安全余量；这不是延长计算端时限。observer 显式 `--wait-seconds 90`，外 wrapper 最多 150s，使用已审 SDK004 `OwnedProcesses` 收尾跨 session 的本地后代。该上限不是保证计算端成功的 ETA。

成功还要求 observer exit0/cleanup、原 capture query12/正确单 job argv、完整 observation 与所有前后身份核对。若计算端同时已产生 failed probe result，broker 仍失败，不能以晚到的 observation 修复它。任何错误都保留首次输出与 SDK 的原 lock/query/response；没有自动重试，没有修改旧 late 失败，也不把 broker 成功等同于 worker、main 或 PDE 通过。

`verify/check-runtime-probe-queue-broker.py` 当前为合成文件事件测试：覆盖 READY 先于 submit、成功单调用、资源/名称/command/未知字段、request job/age、旧 lock/query/response、配置/输入变化、probe 先结束、observer 失败、错误 response、等待到期与重复 output。Windows 下 48 项、Linux 下 49 项通过；Linux 附加项使用真实已审 `OwnedProcesses` 对普通 Python synthetic child 及其 new-session 后代做有界超时收尾，确认无存活后代。并未执行 observer/native CLI。生产 CLI 没有 mock/fallback 开关。

SDK002 的额外合成控制保留上述旧例，验证默认值/43200/86400 上界、超限与非整数拒绝，并用跳跃模拟时钟重放 1/12/24 小时排队：过期后出现的全新 request 仍拒绝，近到期但已过 60s 的挑战或未来偏差超过 5s 仍拒绝，改写原 3600s config 试图续到 86400s 仍拒绝。单次 query12、observer90/wrapper150、compute wait90、心跳/挑战年龄与失败不重试的合同均未放宽。新 SDK 只供新的 prepare/READY/submit，不能用于接管或修补已启动的旧合同。

## SDK003 的事件发现与时间证据

2192107 的旧 broker 在 login05 拒绝了已记录年龄约 78.495s 的 request，`observer_invocations=0`。计算端原 nested error 是外部观察器 wait90 到期、无 child 启动；顶层缺少 launch-evidence 是后果。原件只有最终 heartbeat，不能还原每次 poll/open/fsync 的间隔。现存 request 的 mtime/ctime 比 producer.created_ns 分别晚约 0.1043/0.1113s，但元数据时钟域未独立校准。文件系统负属性缓存、某次 I/O 阻塞和 compute/login 钟差仍无唯一归因；所有旧失败保持。

新路径对未来 SUB/request 先直接 `open`、同一 fd `fstat` 与限额读取，不先用 `is_file/exists` 门控未来叶子。首次合法 SUB 缓存字节身份；发现 request 后仍完整复验规范路径、SUB 原身份、配置/来源/SDK、旧 lock/query/response，以及冻结 observer 的纯文件 `validate_request`。排队期间的禁止旧产物检查改用直接 open，不反复 resolve 未创建的叶子；任何已有产物仍失败。poll 优先处理事件，再做 heartbeat IO；heartbeat 周期、最大提交前新鲜度均不变。

结果记录 broker 主机、first-open/读完时间、fd 元数据、各文件 open 最大耗时、heartbeat/禁止产物检查最大耗时、事件后规范检查与 metadata 验证耗时。request.created_ns 保留其 producer 时钟语义；这些原始差值不能自动当作跨主机钟差已校准。原年龄60秒在发现、验证后、invocation-intent 写入/heartbeat IO 后再次核验。intent 文件仅表示已审定调用意图；只有最终年龄仍合法才将 `observer_invocations` 置1并调用冻结 observer；intent 存在不等于发生了 query。

合成控制增加“stat predicate 始终否定但 open 已可读”的模型、缓存 SUB 后发生改变、验证中 request 改变、近60秒的慢验证/慢 heartbeat 拒绝、超限与非 regular 文件。它们不证明旧故障已复现。`verify/check-runtime-probe-queue-broker-events-fs.py --output FRESH_SHARED_DIR` 用两个普通 Python 进程做真实共享路径上的小 producer/consumer 挑战，先预热三次负 stat，再直接 open 发现由原公共 atomic writer 发布的 nonce；记录实际两端主机和时间。若两进程在同一 login host，则只报告该主机的共享 FS 观察，不冒称 cn12115→login05 或真实排队已验收。测试不 arm、不调用 observer/native CLI、不提交 MPI；SDK001/002 的活合同一律不动。

还在 SZ 用已闭合 RAS 的真实 metadata 做了只读配置负例：SDK004 全 source-index、CLI、review/bundle/preview 及 ROOT positional bootstrap 绑定先验证通过，再在既有 `login-observer.lock` 正确拒绝。未创建 config/broker output，未 arm、查询或改写旧 response。这只验证元数据兼容性与拒绝路径，不能当成实际新队列握手通过。
