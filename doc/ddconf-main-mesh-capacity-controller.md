# 主应用网格容量门槛

`experiments/ddconf/mesh_capacity_gate.py` 是冻结 APP 外部的容量控制器。它不修改 APP、SDK、manifest 原件，也不提交作业。当前只提供代码、静态资源模板和有界检查；大网格同 P admission 尚未用于该入口实际 preparation，更没有主网格构造或 PDE 成功结果。

唯一允许的主调用是 public `run.py` 的 `formal / E5 / fine1-red1-cache / ras / mesh / controlled`。同 allocation 先运行独立硬件与库观测，再运行一次主应用 mesh。`mesh` 不建矩阵或 PC，不做 KSPSolve/TSSolve。所有输出中的 `linear_success`、`transient_success`、`large_pde_success` 始终为 `null`，`performance_qualified` 始终为 `false`。

## 已冻结的数学与运行时来源

APP 为 `/home/share/nsls_chenrl/ns-exo-port-20261119/campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo`。控制器拒绝其它 source/numerical/binary/build/PETSc 身份：

| 对象 | SHA |
| --- | --- |
| APP commit | `4c6568e0f26e07753e51864671a60892e298b376` |
| numerical collection | `f623735c2cf65f4f2ef41fa40f12265afd29e04089b8c041fe6ac945d6f374c6` |
| ns_fem | `923322974d3cf6a69b560334d68a3c0d6e27a1c1feeb2602b6b8a3af1d6e035b` |
| build receipt | `fb1c18f75aae05084990d77c26e7768953dbd6d115a3f7736513781384f974df` |
| actual PETSc | `48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502` |

准备时逐个核 numerical source inventory、binary、PETSc configuration/variables/prefix/actual 四项文件和 Git clean。另强制实际 consumer004 gate `8689d8b6…`、其 native `376b27e2…` 与 profile closure `19383caa…`，以及六 TS gate `2ebb9054…`。这些是新 G data path 的小例资格，不能替代大规模主应用结果。

NEON profile 固定 `/home/share/nsls_chenrl/ns-exo-port-20261119/runtime-profiles/szcs-neon-20261120/profile-001/szcs-neon.sh`，SHA `a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948`；review SHA `d172aac1013d8ef78f77c43dee2442478cfc21adc895c35d1679b79e8db1444d`。bootstrap 先核并 source 此完整环境，再明确 Python、单线程变量和 `UCX_TLS=tcp,sm,self`。不在后面额外 source 会改变库顺序的环境。冻结 launcher 自身既有 source 行为保持原样。

## 硬件观测与隔离状态

本入口只使用已实际完成 observation004/2186251 的不可变 SDK002：

```text
/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-runtime-hardware-probe-sdk-20261120/sdk-002
source cfd8b7b1ad3d393d47fdd8d8370ccca97147c8fb
source-index.json: 1375 bytes / eabec3821c3153a66a73c977682c477b86b1669b8219011e59beeda5acaffbfd
```

调用显式 `--isolation-policy kernel_effective_cpuset_v1 --observation-only`，不请求 compute 上不存在的 `djob`，不要求或推算 `local_rank=0`。逐 rank CPU 类、真实单核/PID/cgroup/绑定/TCP、每 host O_EXCL election 与一次七库 witness 必须完整；任何已知 configured/effective mask 矛盾均拒绝。effective cpuset 不可读仍原样 `unknown_unreadable`，不能升级为已验证。不同 CPU 类可作为完整容量观测保留，不能进入同型性能池。

控制器在同 job 逐 host 重核主程序 pre-exec 及所有已有 runtime-affinity samples 的 CPU/socket/core 都被该 probe 覆盖，每个主 rank 必须有实际 runtime sample。离线 finalize 再核原生 SUCCEEDED、exclusive/core1/资源/host/分配文件事实，仍不授予性能资格。最终 12 项求解另有 SDK004/显式同型与隔离合同，不由本控制器替代。

## 资源与有限预算

| P | 实际设计 | 每 rank | 每节点请求 | 硬件 child / post / outer | 主 launcher / public / native |
| --- | --- | --- | --- | --- | --- |
| 128 | 1 × 128 | core1 / 3072 MiB | 393216 MiB | 120 / 60 / 240 s | 3600 / 4800 / 5400 s |
| 256 | 2 × 128 | core1 / 3072 MiB | 393216 MiB | 120 / 90 / 270 s | 3600 / 4800 / 5400 s |

这是待实际主构造验证的有限上限，不是峰值已经足够的证明。SDK2 kernel 模式没有 native query 等待。bootstrap 最多等待本次 submission receipt 30 秒。主调用前按实际已消耗时间重新检查，必须给原 public CLI 留足 4800 秒及独立 audit 的 120 秒，不能通过临时缩短主 child 冒充原预算。native 仍有最后的硬上限。

已知 BC 常驻全副本约 489559896 B/rank，128 rank 一节点约 58.36 GiB；主应用还含 HDF5 load、ParMETIS、overlap1、section/FE/P0 tensor 等未测峰值。B61 reader 的 HWM 不等于主应用峰值。只记录 leader `/proc/meminfo` before/after；其它节点的 MemAvailable 为 unknown。主 `BENCH memory` 给的是各阶段 MPI process HWM min/max/sum，不是每个 rank 最终 RSS，也不等于文件缓存或调度 aggregate。

准备阶段 `cache_case.py` 和 public dry-run 已知扫描约 `5*(S+H)`；native 内 public run 已知扫描 `3*(S+H)`。当前大输入 `3*(S+H)=19877541990 B`。源码、证书、原始边界与运行库读取另记；不能把它称为只 stat。容量控制器自身在 allocation 内不再主动 hash S/H，仅由 public entry 检查并记录前后身份。

## 接口与真正的准备顺序

在外部不可变 controller 路径执行，`PY` 为 `/usr/bin/python3.9`。下例只生成静态模板：

```bash
"$PY" "$CONTROLLER" template --ranks 128 --project "$APP" > capacity-p128-template.json
"$PY" "$CONTROLLER" template --ranks 256 --project "$APP" > capacity-p256-template.json
```

从 `request_template` 复制一个新 JSON，明确填入真实 same-P schema2 admission/cache、已审外部 `submit.py` 与 `large_batch_audit.py` 指纹及全新 campaign/submission 路径。submit 工具的 `allocation_entry.py/rank_wrapper.py/transport_env.py` 和 auditor 的 `large_run_audit.py/large_runtime_audit.py` 同样进入小文件闭包。模板的 `UNREVIEWED`、空 admission 或缺工具指纹不能作为执行请求。

```bash
"$PY" "$CONTROLLER" prepare --request "$REQUEST" --output "$APP/runs/ddconf/controls/capacity-p128-001"
```

`prepare` 首先拒绝缺证、不同 P、不同 node/rank/transport 或失败证书，发生在大输入扫描和新 manifest 生成之前。必须已经存在原始 exhaustive raw/prewrite/reader/compare 与真实 source/cache；不得伪造未来文件。随后才使用原 `cache_case.py --new-case fine1-red1-cache`，逐对象比较原 profiles/methods/其它 cases 和受保护 case 物理参数，完成正式 dry-run 与同 P reader 选择，再调用外部 submit 的 `--dry-run`。

只有 `review-bundle.json` 真正生成后才有可供 root 审查的原生预览和 `submit_only_after_root_review_command`。本工具不执行该 submit 命令。此前不能声称有大规模 CLI/native 预检通过。本次早期 P128 `[128]` admission 与 run 保持独立、不可回写；最终求解另用新 `[128,256]` admission。

## 运行结果与外部原生收尾

原生 bootstrap 调用 `run --preparation PATH --preparation-sha256 SHA`。同一 preparation 只能生成一次 `execution/`，任意 source、命令或小输入漂移都会保留失败，不自动 retry 或改 profile。所有子进程使用已审 `OwnedProcesses` 跟踪 PID/start ticks，有限 TERM/KILL 清理本地后代；不能据此声称已独立核远端所有 PID 退出。

主要路径如下：

```text
preparation.json / review-bundle.json / public-preview.json / native-preview.json
execution/started.json
execution/allocation.txt / submission.json
execution/hardware-probe/{config,result,execution}.json
execution/hardware-probe/worker-records/{rank-*,host-*,election-*}.json
execution/hardware-probe/launch/launch-evidence.json
execution/capacity-execution.json / mesh-independent-audit.json
APP/runs/ddconf/<new-campaign>/ras-mesh/{run,result,launch-evidence}.json
```

`capacity-execution.json.passed` 只表示本次构造与原件独立 audit 完成，原生终态仍 pending。root 完成自己的单次原生终态收集后，使用新输出离线收口：

```bash
"$PY" "$CONTROLLER" finalize --preparation "$PREPARATION" \
  --native-terminal "$NATIVE_JSON" --native-terminal-sha256 "$NATIVE_SHA" \
  --output "$NEW_FINAL_JSON"
```

finalize 重开小证据、重放 SDK2 原始 rank/election/witness、重核主 CPU coverage、原生 submission/allocation/native terminal 与 source closure。所有失败原件保留。即使 `capacity_gate_passed=true`，它仍只是 actual fine cells/free DOF/构造阶段/HWM 与资源的容量门槛；linear、transient、speedup 和跨 P 性能结论不适用。

## 原生终态 core1 表示与隐藏选项

实际006/2186385 的 SUCCEEDED 原生终态（4198 B，SHA `f68bcd2cc7dea255e5f67b2529da56505faa73b2af3343b3c00fcbbdbfcb4c6f`）也可能不输出冗余 `resReq.affResource`。该原件只作为 P4/1024 MiB 的字段表示 fixture，不是 P128/256 容量资格。控制器在已经重核全部 main/probe 单核物理覆盖、original submitted literal core1、terminal P/N/ppn/memory/exclusive/hosts 的前提下，要求 terminal `hasResourceAffinityReq is true`、`affinityRequest == ['core[count=1]']`、typed `resAlloc.cpu == 1` 和 matching memory。全部条件齐备才接受缺省表示。

若 `affResource` 存在，必须是严格 `{'core': 1}` 的整数；`2`、空对象、bool、null、字符串、其它 affinity 字段或任何已知 flag/actual/literal 矛盾均拒绝。输出 `terminal_core_request_evidence_source` 区分 `terminal_resReq_affResource_core_v1` 和 `submitted_literal_plus_terminal_affinity_actual_core1_v1`，不向原件填造缺字段，也不授予性能资格。

fixture 使用 `.json.b64` 无损封装原件末尾的两个换行；测试解码后核原始 4198 B/f68b 身份。这样既保留原 bytes，也不在 tracked text 引入额外空白行。

`profiled` 与 native bootstrap 在 source 环境之后显式 `unset PETSC_OPTIONS PETSC_OPTIONS_YAML`。public entry 的拒绝隐藏选项规则不变。

独立容量 SDK 只包含此控制器、相关 doc/verify/fixtures 和冻结的三个 auditor 叶文件，不复制或修改活跃 runtime SDK。隔离发布后的 Linux 检查使用已经存在且 index 固定的 SDK002 source 作为 OwnedProcesses 依赖：

```bash
"$PY" "$CAPACITY_SDK/verify/check-mesh-capacity-gate.py" \
  --hardware-sdk /home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-runtime-hardware-probe-sdk-20261120/sdk-002 \
  --output "$NEW_CHECK_RESULT"
```

无本地 helper 的隔离 SDK 默认也定位到同一固定 SDK002 并逐 source/index SHA 核验，不能悄悄导入活跃 checkout 中的其它实现。该检查只有有界非 MPI 子进程，不会调用 native query 或提交。

## 2186437 原始失败后的 envelope 修正

原 SDK001 在 128 rank 观测成功之后、main mesh 之前失败：通用 `fp` 只给出 path/bytes/SHA，而冻结 SDK002 的 host-election `identity_equal` 还要求 `resolved_path`。原 job2186437、原 SDK001、原 execution/finalize 均保持 FAILED；任何 metadata 诊断通过都不改写它。

新容量源只把 election envelope 改为已导入冻结 SDK002 的 `common.fingerprint`。其严格比较、unknown 状态和性能拒绝保持原样。`verify/check-capacity-closed-probe-replay.py` 在全新 Python 进程对原004/P4和原2186437/P128已关闭文件调用真正 `replay_probe`，同时要求旧 SDK001 精确重现失败，并对缺失/null/不同 resolved_path、bytes 和 SHA 作负例。该冷回放不启动 MPI，不授予新容量、隔离或求解资格。重新执行必须使用新的容量源/SDK、campaign、preparation 与 allocation，保留原128早期证书和所有失败原件。
