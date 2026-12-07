# 新稳定化源码六组合三步 TS 独立审计

作业 `2185581` 实际在 `cn12162` 以四 rank、每 rank 一个 core/2048 MiB、独占节点运行，原生终态 SUCCEEDED，exit/jobExit 均为零。提交与监测对象是根线程唯一授权的小验证作业；没有新增作业、retry、修改冻结源或轮询其他 agent 的任务。

六个 public run 均为 `role=validation`，固定 APP `4c6568e0f26e07753e51864671a60892e298b376`、数值源码集合 `f623735c…`、FEM `36d297eb…`、solver `92332297…`、实际 ldd PETSc `48cd4c9e…`。实际 launcher 为 `drun-pmix`，所有 rank 记录 `UCX_TLS=tcp,sm,self`，单核绑定互异，处于本作业 cgroup 和记录的 CPU 池内。

[独立审计 JSON](../experiments/ddconf/evidence/20261120/stabmetric-six-ts-independent-audit-001.json) 基于一次性归档的 88 份原始小文件、2187291 bytes，以及已观察的完整原生终态。独立脚本没有 import 被审 controller/verifier。再次核验了当前源、输入闭包、snapshot solver、四项 PETSc 依赖和 public 前后不变证据；只 hash 本次 y30 输入/元数据及依赖，没有扫描大 patient 网格。

## 实际验收结果

所有组合都精确 accepted=3、rejected=0、t=.003，TS step monitor 为 0/1/2/3。每 run 有四次完整 SNES 求解调用、合计八次 Newton update 和八次外层 KSP；不是四次 KSP。48 个外层 KSP 全部按原 `max(1e-6,1e-4*||b||)` 真残差门槛独立核过，24 次 SNES 的打印范数也用保守舍入区间核过原 atol/rtol，无放宽阈值。

| topology 输入 | 方法 | 外层 KSP 总迭代 | 最大真残差/原 target | complete 阶段最大 rank HWM (MiB) |
| --- | --- | ---: | ---: | ---: |
| Exodus | RAS | 168 | 0.854992 | 130.898 |
| Exodus | hand | 19 | 0.803739 | 138.418 |
| Exodus | centerline | 41 | 0.995142 | 135.816 |
| cache | RAS | 167 | 0.823230 | 138.301 |
| cache | hand | 21 | 0.971376 | 146.469 |
| cache | centerline | 40 | 0.969621 | 141.199 |

`TS CONVERGED_ITS` 是本次显式三步终点的正常原因；外层 `KSP CONVERGED_ITS` 则明确拒绝。上表只记录 validation 的执行/残差结果，不是速度提升、等成本消融或大规模性能数据。HWM 是 MPI complete-stage 的 rank 峰值统计，不是逐 rank 最终 RSS 或全节点内存快照。

## 保留的几何与证明边界

fine 均为 8477 cells、4432 free DOF。hand 使用现有 `geometry/y30/coarse-on.e`（1432 cells、670 free DOF），centerline 的修正空间为 154 DOF。两项 hand 均实际记录 owned vertices 2176、snapped/unresolved 1291、max snap `0.03201302261814426`（本 case 声明坐标单位 cm）；远端查询未为这些点找到 exact support。该计数本身不证明每个点在数学上位于 coarse 域外。其近似粗空间可以使 fine 系统收敛，但本次不能称 hand 的 exact-support 或同表面严格门槛通过，也不是新生成 coarse mesh 的点/边因果消融。

Exodus 与 cache 分别记录 fine layout `211bf4a4a3dbf023`、`bf43b5e2d05bd6df`，这些差异保留。cache 复用已验证的 C5 y30 几何证明；最终 solution norm 只作诊断，不是完整物理场等价证据。

本次确实执行了新稳定化下的六组生产 TS 路径，但不建立方向导数、完整物理 J/RHS、全部边界字段或逐回调插桩的数学门槛。相应小 consumer gate 由其他 agent 独立进行；本记录不放行 P128/P256 PDE、也不替代真实大 mesh 和资源阶段验收。旧 attempt 001 的 helper 失败记录与 attempt 002 的 helper 成功记录均保持不变。
