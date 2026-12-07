# 无计算节点 CLI 的原生资源采证

实际 2186228 在查找 `djob` 前失败；2186237 显式补齐 PATH 后确认计算节点
`/opt/batch/cli/bin/djob` 不存在。两次均未运行 worker 或 PDE，原件保留。
不向计算节点复制 CLI 或配置。SDK002 的 CPU/七库观察 2186251 已实际通过，
其 kernel mask 为 unknown、isolation 与性能资格仍为 false。

`runtime_probe_observer.py` 是独立的登录侧只读工具。它不提交、取消作业、
连接计算节点或执行 MPI。SDK003 显式选择 `external_login_observer_v1` 后，
作业内先保存原始 submission/allocation snapshots，再原子发布 request，有限
等待 response。登录侧只查询调用者明确指定的自有 RUNNING job 一次；原 native
P/N/core1/exclusive/内存/实际 host shape、源 intent 和 snapshots 都须通过。

request 使用 schema2、kind=`ns_exo_external_native_observation_request`，绑定
job/P/N、原 submission 路径及 FP、两个 snapshots、原 allocation FP，以及完整
`source_intent` 和其 sort_keys/separators/ensure_ascii=False 的规范 UTF8 SHA。
intent 包含实际 observer 叶文件的内容身份；CLI 路径/bytes/SHA 也须预声明。
request_nonce 固定为 UUID4 的 32 位 lowercase hex，created_ns 是正整数事件时间；
response/query execution 原值镜像 nonce/request_created_ns。时序由发布和等待
协议证明，不假定登录与计算主机的墙钟零偏移。
观察者核对共享 source/input 前后身份及实际 OS 用户，保留命令、stdout/stderr、
时间、OwnedProcesses 清理、真实 observer host/PID/source/CLI FP。
`worker_python` 是计算节点本地系统文件，只保留并核 descriptor 形状，不以登录
节点同路径文件代替其身份；此 scope 显式写入 response。共享 APP/build/profile/
review 和所有 SDK/launcher 源码仍重新 hash；observer 记录实际 pwd 用户名和 UID。

唯一 `login-observer.lock` 阻止重复查询。所有证据完整后，最后通过同目录完整
pending 文件与原子不覆盖 hard link 发布 `observation.json`；pending 原件保留。
查询或资源验证失败不发布 PASS response，已有 observation 不能覆盖。内侧仍须
独立重读 raw、typed fields、request/source/CLI FP 和原 native 事实，不能只认
`passed`。kernel 未知保持未知，main CPU 覆盖、原生终态与 PDE 另行验收。

调用时必须把以下各项替换为本次已经审核的实际路径和 job ID，不能据此模板提交：

```bash
python3.9 SDK/experiments/ddconf/runtime_probe_observer.py \
  --request APP/runs/PROBE/native-allocation/request.json \
  --expected-submission APP/runs/ddconf/submissions/ACTUAL/submission.json \
  --expected-job-id ACTUAL_JOB_ID --ranks ACTUAL_P --nodes ACTUAL_N \
  --expected-project APP --expected-app-commit REVIEWED_40_HEX \
  --cli /opt/batch/cli/bin/djob --cli-sha256 REVIEWED_64_HEX \
  --wait-seconds 300
```

请求等待 1–900 秒、查询 12 秒、本地清理至多 15 秒，调用方还须给内侧等待及
整个作业有限预算。排队等待与实际 query 分开，不重复原生提交。缺请求、source
漂移、非自有 job、资源不符或重复 observer 均不得采纳。工具自身的 17 项检查只
使用 synthetic native 输出与真实本地 mock subprocess/原子文件操作，不表示
已在 Donau 完成握手、同型性能或 PDE 成功；SDK003 还须实际小试验。
