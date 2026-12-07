# 外部 CPU / 每 host 库探针 schema 2

SDK001 原始失败 2186117 保留在 `runtime-probe-sdk001-p4-failed-independent-001.json`。实际 global PMIX_RANK 齐全，local_rank 为 null；旧 worker 在读取必需 LOCAL_KEYS 时退出，没有 CPU/库 witness。SDK002 不修改它或 APP4c，只更换外部工具。

新 config/result/rank/host/election 均为 schema_version=2，witness_protocol=`host-exclusive-election-v1`。每个 rank 保留真实 global rank、PID、host、可空的原生 local_rank/aliases、实际单 CPU 的完整 implementer/part/variant/architecture/revision/features、/proc affinity/cgroup、UCX_TLS、LD_LIBRARY_PATH，以及所有小源/输入的前后指纹。PID 必须等于原 launcher exec 前 PID，绑定必须相符，物理核与 CPU 不重复。local rank 有值时须与原件相同；不推测、不补零、不把它用于选举。

每 host 通过 `open(x)`/O_EXCL 创建 `worker-records/election-HOST.json`，实际获胜 global rank/PID 记录 config SHA。其他 rank 不读取正在写的文件，不因赢家失败而重选。唯一获胜者产 `host-HOST.json`，采 ns_fem ldd 和七个 KML 当前 bytes/SHA，共 138,383,392 bytes/host。collector 终态核每 host 一份 election/一份 witness、owner 与对应 rank/PID/config、所有 rank 的 election_path/won，以及所有 rank 的 LD_LIBRARY_PATH 与本 host witness 完全一致。它不要求 local rank 0。

CPU 类别与 kernel mask 分开：`cpu_class_status=homogeneous|mixed|incomplete`；`homogeneous_hardware` 只表示观测到同一 CPU 类，不证明频率/cache/NUMA/性能相同。`kernel_cpuset={status,ranks}` 的 status 为 `observed_consistent|unknown_unreadable|contradiction`；逐 rank 值含 effective_masks、configured_masks、contradictions、read_errors。只有可读 effective mask 才能成为 observed_consistent；configured 一致而 effective 不可读仍是 unknown。任何可读 configured/effective mask 排除实际 CPU 或格式错误，任意 policy 都拒绝。

默认 `--isolation-policy kernel_effective_cpuset_v1` 不让 unknown 获得严格资格。`--observation-only` 可以完成完整 CPU/库观察，但不产生 hardware_qualification_passed；不能据通用 passed 放行性能。严格模式另需 `--expected-cpu-class FILE`（格式见下），所有 CPU 类与预声明一致、库及 isolation 均通过。

显式替代 `--isolation-policy native_exclusive_allocation_v1 --native-submission ABS/submission.json` 使用原 submit.py 格式。plan 允许该未来文件尚未生成，并明确标 deferred；run 必须在同 CCS_JOB_ID 中，原 submitted receipt 必须 P/N/core1/exclusive 相符。run 在启动 launcher 前只读执行一次 `djob -ll -J ownID`（12s+OwnedProcesses 清理），产 `native-allocation/{observation.json,native.stdout,native.stderr,submission.json,allocation.txt,capture-execution.json}`。不提交或查询其他作业。

`observation.json` kind=`ns_exo_native_allocation_observation`/schema2，字段为 job_id/state/exclusive/resource_kind/core_per_rank/ranks/nodes/ranks_per_host/hosts/memory_mb_per_rank，及 raw_djob/submission/submission_snapshot/allocation_file_observed/allocation_snapshot/capture_execution FP。原 native 必须 RUNNING、exclusive、一个资源组、core1、实际 P/N/ppn/内存与原提交一致；CCS_ALLOC 的 slots/replicas 和 raw native host 集合必须一致。typed 字段与 raw 重新核对。该显式 policy 仍把 kernel mask 保留 unknown，不能写成内核验证通过。主程序所有 CPU 与 runtime 样本覆盖、原生最终 SUCCEEDED 等由后续独立运行审计负责；probe 始终 `main_cpu_coverage_required=true`。

候选 P4 命令（实际路径/source pins 由 SDK002 preparation receipt 固定，当前不是已执行）：

```bash
PY=/usr/bin/python3.9
SDK=/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-runtime-hardware-probe-sdk-20261120/sdk-002
APP=/home/share/nsls_chenrl/ns-exo-port-20261119/campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo
PROFILE=/home/share/nsls_chenrl/ns-exo-port-20261119/runtime-profiles/szcs-neon-20261120/profile-001
"$PY" "$SDK/experiments/ddconf/runtime_probe.py" plan \
  --project "$APP" --output "$APP/runs/ddconf-runtime-hardware-probe/p4-observe-002" \
  --ranks 4 --nodes 1 --python "$PY" --timeout 90 --ucx-tls tcp,sm,self \
  --profile "$PROFILE/szcs-neon.sh" \
  --profile-sha256 a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948 \
  --loader-review "$PROFILE/loader-review.json" \
  --loader-review-sha256 d172aac1013d8ef78f77c43dee2442478cfc21adc895c35d1679b79e8db1444d \
  --observation-only --isolation-policy native_exclusive_allocation_v1 \
  --native-submission "$APP/runs/ddconf/submissions/REVIEWED-NEW-JOB/submission.json"
```

`plan` 只读输入、输出 stdout，不创建未来 output。Root 审 native 预览后才在 allocation 内用 `run`，失败及旧目录不删。P>4 必须显式给 `--postprocess-seconds 15..120`，例如待审 P128=60/P256=90；没有实际吞吐保证。plan 另报最低 outer 组件预算：launch timeout+15s本地清理+postprocess+显式 native 查询12s/清理15s。P4 默认 post15 时合计147s，不能把大 P 的显式 post 预算塞进旧180s outer 而不审查。

预声明类别文件为 `{"schema_version":1,"kind":"ns_exo_expected_cpu_class","class":{...}}`，六个键为 implementer/part/variant/architecture/revision/features：前三个规范小写 hex、revision 十进制字符串、features 去重排序列表，必须单独审定。它自身进入前后指纹闭包。

此工具是 Python 经原 APP launcher 进入实际 rank 环境的观察，不调用 MPI_Init、不执行 ns_fem。因此不证明 MPI payload、PDE、最终性能可比性或 solver dladdr。七库是当前文件内容；PETSc 只核 ns_fem ldd 路径，生产 PETSc 内容身份仍须原门槛。所有产物 fresh、有界；OwnedProcesses 只证明观察到的本地后代清理，远端退出不补造。

独立 verify 脚本包含真实四进程 O_EXCL 争用、非零 global rank 获胜/全 local null 正例、owner/PID/FP/LD 伪造、native 原件漂移、已知 mask 矛盾不可覆盖、unknown 与 mixed 分开，以及 Linux 跨 session 后代清理。它们不是 MPI 或计算节点资格，仍需 Root 的新 P4 actual gate。

## SDK003：登录侧 native 观察握手

SDK002 的实际 2186228 在计算环境找不到 djob，bootstrap003/2186237 又证实绝对 CLI 文件在 compute image 不存在；两次失败都保留，不复制 CLI/配置或改系统。SDK003 保持 schema2/election 和原 isolation 规则，显式增加 `--native-capture-mode external_login_observer_v1 --native-wait-seconds 90`，不自动 fallback。Root 已用 SDK002 kernel observation004 完成实际四 rank CPU/election/七库采证；kernel 仍 unknown、isolation/hardware qualification 未因此通过。

内侧在 fresh `OUT/native-allocation` 复制原 submitted/allocation 小快照，原子不覆盖发布 `request.json` 后有界等待。request kind 为 `ns_exo_external_native_observation_request`，绑定当前 job/P/N/SUB、uuid4.hex nonce/created_ns、source_intent 及规范 SHA、全部源/输入 FP 和已审 login CLI。source_intent 是配置加入 native 三项证据前的完整快照，没有循环依赖。最终 config.inputs 增加 `native_submission/native_observation/native_request`，每个 worker 前后重核三者。

登录侧由 Root 独立执行已 pin 的 `runtime_probe_observer.py`（不提交、只 query 明确 own RUNNING job 一次），例如：

```text
python3 SDK003/experiments/ddconf/runtime_probe_observer.py
  --request OUT/native-allocation/request.json
  --expected-submission SUB/submission.json --expected-job-id OWN_JOB_ID
  --ranks 4 --nodes 1 --expected-project APP
  --expected-app-commit 4c6568e0f26e07753e51864671a60892e298b376
  --cli /opt/batch/cli/bin/djob
  --cli-sha256 0a8a14fdfb418b5917610a57fb1870aa77ff0053c38f00f8f2850dd8daf07af5
  --wait-seconds 300
```

外侧只创建一次 lock，保存原始 stdout/stderr、typed query execution 和 observer host/PID/user/uid/source/CLI FP，最后原子发布 `observation.json`。response 与 query execution 镜像 nonce/request_created_ns；response 绑定 request FP、source_intent_sha256/capture_mode。内侧收到后逐项重核原件、完整 native_fields、原 SUB/alloc 前后与 observer source/CLI；不再执行计算侧 query。worker_python 属于 compute 本地系统文件，登录侧只核其 descriptor 形状并明确未在 login 重 hash；共享 APP/build/profile/review/source 则全部前后 pin。

SDK003 SOURCE 集合固定为六个 SDK 叶（含 observer）和六个 APP launcher/env 源；登录 observer 的最终字节随 index 固定。外部等待加入最低 outer 预算，不能沿用内置 CLI 的 27 秒组件替换：P4 launch90/post15/wait90/cleanup15 合计210秒，另留 bootstrap/前置和外侧 query 时间。该计划不是实际 handshake 成功；`verify/check-runtime-native-handshake.py` 的真实本地线程/子进程/原子文件测试只使用 synthetic own-job JSON，不调用 Donau、MPI、worker 或 PDE。
