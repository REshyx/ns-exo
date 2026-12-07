# P256 主应用容量接线草稿

本稿只给出本地结构化接线，不是实际 preparation 或成功结果。`experiments/ddconf/plans/main-capacity-p256-001.draft.json` 保持 `ready_to_execute=false`；共同证书的 bytes/SHA 均为 `null`。没有创建远端 CTL/request/public/SUB，没有扫描大输入，没有查询 reader 作业，没有 MPI 或提交。

## 固定来源与目标

继续使用已验证的外部容量 SDK002：

```text
/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-main-mesh-capacity-sdk-20261120/sdk-002
controller: 68929 B / 31efa0b55d777c354a67d0e18307dc56ea7b60c25f0508eefca90f047cb95624
source-index: 4190 B / d9338aeec86990e64d2ec5d75918699169db3ac09235951600feb55e5ab70007
qualification-receipt-002: 5988 B / c558526e3432d2569132501f53ab22a6a406b9139f275139e26c99e71c6e060f
```

初次 publication 的 argv 路径拼写失败继续保留，只引用独立 qualification002。冻结的三 auditor 叶文件、hardware SDK002/CFD、profile001/a0c、consumer004 与六 TS 的原指纹全部沿用 P128002；不导入 C 的活跃 SDK3/SDK4 auditor，也不修改 APP4c/f623/923/PETSc48。

APP 为 `/home/share/nsls_chenrl/ns-exo-port-20261119/campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo`。目标为：

| 对象 | APP 下路径 |
| --- | --- |
| 待创建 request | `runs/ddconf/controls/capacity-p256-001.request.json` |
| 待创建 CTL | `runs/ddconf/controls/capacity-p256-001` |
| 待创建 public run | `runs/ddconf/large-stabmetric-v1-capacity-p256-001/ras-mesh` |
| 待创建 SUB | `runs/ddconf/submissions/capacity-p256-001` |
| 预期共同证书 | `runs/ddconf/controls/final-inputs-001/admission.json` |

任一目标已存在则停止、保全，不覆盖或自动换名重试。证书路径只是约定；本稿未读取或认定该文件已经存在。

## 资源与入口不变

唯一主调用仍是 public `formal / E5 / fine1-red1-cache / ras / mesh / controlled`。资源为 P256、2节点×128 rank、core1/3072 MiB/rank、exclusive、`UCX_TLS=tcp,sm,self`、固定 NEON；每节点393216 MiB，总请求786432 MiB。主 launcher/public/native 仍为3600/4800/5400秒。硬件 SDK2 kernel observation-only 为 child120/post90/wrapper270秒；prepare1800秒，独立 audit120秒。

这只是有限上限，不证明主应用内存或时限足够。全128/256 rank 的实际 CPU、每 host election/七库、主 CPU coverage 和 native 原件必须在当次 allocation 内闭合。kernel mask 不可读保持 unknown；容量观察不授予性能或 PDE 资格。

## 共同证书到位后的官方 prepare

先等 root 给出**实际共同证书**的正整数 bytes 和64位 SHA。必须是 schema2、passed、`streaming-exhaustive-v1`，actual 与 expected reader-rank 数组都严格为 `[128,256]`；全部 exhaustive/geometry/identity checks 及原始 closure 要真正完成。closed reader 文件、sort 中间状态、早期 `[128]` 证书都不能替代；本稿没有轮询或推断 2186458 的状态。

root 采纳该共同证书后，仅填 `request_template.files.admission.bytes/sha256`，将 `request_template` 本身写入新的 plain request JSON，保留其它字段。草稿外层状态不作为已通过 preparation。官方命令的直接 argv 是：

```text
/usr/bin/python3.9
/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-main-mesh-capacity-sdk-20261120/sdk-002/experiments/ddconf/mesh_capacity_gate.py
prepare --request <APP>/runs/ddconf/controls/capacity-p256-001.request.json
        --output <APP>/runs/ddconf/controls/capacity-p256-001
```

结构化文件的 `official_prepare_after_root_certificate_pin.argv` 已包含原 SDK002 `profiled()` 的完整 bash argv：先核 profile SHA、source 完整环境，清除 `PETSC_OPTIONS`/`PETSC_OPTIONS_YAML`，明确 Python/TCP/单线程，再执行上述官方 prepare。它还保存未包装的 `direct_controller_argv` 供审阅；**二者现在均未执行**。

真正 prepare 将使用已有 `cache_case.py` 创建新 manifest/provenance，做 protected physics 比较、正式 public dry-run 和 native `--dry-run`。已知逻辑扫描量仍为 `5*(S+H)=33,129,236,650 B`；不是只 stat，也不等于物理磁盘读取量。allocation 内 public run 另有 `3*(S+H)=19,877,541,990 B`，小证书/源码/库读取另计。

只有实际 `review-bundle.json` 生成并经 root 独立审查，才有带真实 preparation SHA 的可审 native submit argv。本稿 `submit_argv=null`，不预先伪造它。root 唯一决定提交。

## 实际构造后的跨 P 一致性门槛

P128002/job2186480 的实际 fresh final 为210927 B、SHA `f1023ba290e979b0937288df68501b6973de2f630189618c08ea6be425c663d4`，37,563,960 TET、23,151,328 free DOF。它的早期证书、原 run 和 final 不回写。

P256 即使 public、独立 audit、controller、native、fresh finalize 都通过，仍须另存一份独立跨 P 比较：核同一 APP/numerical/binary/PETSc、物理输入与控制参数，重读原始 `BENCH mesh`/public result/fresh final，要求 `actual_capacity.free_dofs == 23151328` 且 `actual_capacity.fine_cells == 37563960`，字段为实际整数，相关日志计数互相一致。最终 `[128,256]` 证书和早期 P128 证书 SHA 可以不同，但源/cache 的内容身份必须相同。

**原容量 SDK002 没有内建这项跨 P free-DOF 比较**；因此本草稿把它列为额外强制的独立收口条件，不能只信通用 `passed`。若 P256 free DOF 不同，保留全部原件，将跨 P 一致性判失败并停止后续 solver 准入，不用 reader 推算 DOF、不放宽门槛、不自动重跑。

容量通过也不授予 linear/transient 成功；两项始终 `null`。正式12项另用最终共同证书、当次严格硬件/runtime与主 CPU coverage 合同。
