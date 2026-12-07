# P256 容量收口后的正式线性准备状态

本轮只做独立冷复核、官方只读 template 与本地草稿。没有 actual formal prepare、MPI、native query、提交、取消或远端新运行目录。原 SDK001、hand2187175 失败及所有原始状态保持不变。

## 已闭合的容量证据

2187120 的 native/public/独立 audit/controller/原 SDK002 fresh finalize 全部通过。实测37,563,960 TET、23,151,328 free DOF，与原 P128 相同；23项跨 P 原件检查全部通过。P256 的最终 rank HWM min/max/sum 为1,007,587,328 /1,151,287,296 /277,625,499,648 B。它是进程历史峰值，不是两节点同步 RSS。

本轮在新的隔离 Python 进程中再次核验归档：915个唯一 tar 成员（含 index），914份原件、17,083,216 B，全 bytes/SHA 与解压副本逐项一致；成功 compact、cross-P compact 和 CSV 的原 SHA 也一致。旧包不重建、不补写。Root 新增的 `root-independent-finalize-001.json` 在原包封口之后产生，按其实际报告为412100 B /`16f1e982…`，与原 final 逐 byte 相同；它单独保留，不伪称已在旧914份包内。

`large-p256-post-capacity-review-001.json` 保存完整 fresh finalize argv。该 recipe 使用**容量 SDK002/31ef**，与下面的**正式 solver SDK002** 是两个不同目录。原生输入是已关闭的 `native-028.stdout`（4757 B /`b6e14944…`），不会再次查询调度器。recipe 的 prospective 输出改为 `root-independent-finalize-002.json`，必须 fresh，存在即停止；不覆盖已通过的001。它只重读小证明、源码和库身份，不新增 Exodus/cache payload hash。

## 已核验的新正式工具

实际只读检查的工具路径为：

```text
/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-final-solver-sdk-20261120/sdk-002/ns-exo
source-index.json: 外层208012 B / a5976a0d005538be7360ca2878fac611c9a5c0380639e30ef0eac248ce8e9bd1
publication.json: 外层9392 B / fc23567c3c151e942caf9519f8c21c0e7974ff142fb95908000fe3cc0419060c
snapshot source: aa3588dd4627aa70c84f7e9432903d4e2e212a8d
final_solver_gate.py: 48588 B / 6ba58c7183ed0399ba7d850163b27a37e2fc0f14f3b28e6493e2cd54f0157729
large_runtime_audit.py: 48322 B / 33187b6bcb0f68e69d81648c5a1a9069b9f8142481da82297049fdde26fa0854
```

实际 controller/runtime consumer 的 bytes/SHA 均在已 pin 的外层索引中匹配。该发布物是无 `.git` 的 source snapshot；首次只读检查误按 checkout 查询 Git，诊断原件已保留，后续用正确的 index/publication 来源完成核验。三种 `template --ranks 256 --phase linear --method ras|hand|centerline` 实际 exit0，使用 `python -B`，没有生成远端输出或启动 MPI。

## 三方法准备前提

| 前提 | 当前状态 |
| --- | --- |
| 共同 `[128,256]` admission 2d76、source/cache 物理身份 | 已闭合；原早期 P128 证书继续保留 |
| 同 P256 APP4c/f623/923/PETSc48 的主容量与 native | 已闭合；不授予 PDE 或性能资格 |
| 固定 NEON、consumer004、六 TS、SDK004/预声明 CPU class 来源 | 已知精确描述符；实际 prepare 仍需重新 pin/校验 |
| 新正式 SDK002 的发布与 template API | 已只读核验 |
| Root 最终25行计划及 revision 指纹，保留原24行与 hand004 | 等 exact pin；不拿旧 SDK001 计划替代 |
| shared manifest/provenance、campaign/run/submission/CTL 与计划 row 的唯一绑定 | 等 Root 实际模板与描述符 |
| prepare/postprocess 的显式有限预算及最终 resource review basis | 草稿保持空/UNREVIEWED，等待 Root 完整请求 |
| 各方法实际同 allocation strict 硬件、observer 与主 CPU coverage | 将来执行时验收；容量观察不能代用 |

三个本地文件 `p256-first-linear-{ras,hand,centerline}-sdk002.draft.json` 包装官方 template，均保持 `ready_to_execute=false`。已填真实共同证书、P256 final、profile、review、小例资格、submit tool 与 expected CPU-class 描述符；manifest/final_plan 尚为空，campaign/submission 与 resource review 保留 UNREVIEWED。不能把这些文件直接作为实际请求执行。

资源候选继续固定2×128 rank、core1/3072 MiB/rank、exclusive、TCP/NEON。solver child/public/native 为7200/8400/9600秒；hardware child/post/wrapper 为120/90/390秒。以上是原条件预算，容量通过不保证 Jacobian、ILU、RAP 或粗 LU 能装下。`extra_argv=[]`、linear prerequisite为空，controlled/multiplicative/weight1 不变；不为首轮 linear 增加 TS 参数或大矩阵导出。

Root 给 exact plan 与三请求后，才允许官方 actual prepare。它须重放同 P 的原容量 finalizer，创建真实 SDK004 plan/public/native dry-run，并保留完整 review-bundle。后续同 CTL 的 `root-review-request.json` 沿既有结构记录 `passed/ready_to_review/preparation/formal_source_index` 及 request、manifest、admission、final_plan、review-bundle、public/native 各实际 FP；`new_MPI_launches/new_native_submissions/new_scheduler_queries` 均为0。Root 独立重构唯一 submit argv 后才可能提交。

运行时必须由新 multiwindow consumer 检查全部 envelope 和全部 sample；不能取首条/末条消除坏窗口。kernel mask 未知继续保持未知，任何已知矛盾均拒绝。真正 linear 仍需原 true-residual target、方法相应 transfer 诊断、独立 audit、native 与 fresh solver finalize；本轮没有这些结果。
