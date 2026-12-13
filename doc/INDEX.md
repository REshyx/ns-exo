# 文档索引

> 2026-12-13 生成。按主题分组，**不移动文件**，链接保持原路径。
> 新增文档请在对应组补一行，或重跑生成脚本；`doc/notes/` 是原始对话/笔记，允许保留失效链接。
> 结论与回执的对应关系见 `experiments/ddconf/evidence/`；按时间的过程记录见 `doc/ddconf-execution-log.md`。

## 历史（1）

- [README-2026-11.md](history/README-2026-11.md) — PETSc Navier–Stokes on Dawn

## 协议与流程（12）

- [D-protocol.md](audit-20261201/D-protocol.md) — D — 测量口径审计（Liu–Qi–Cai, SISC 46(1):S1–S23, 2024 vs. `ns_exo_overlap_test.cxx`）
- [ddconf-common-solver-runbook.md](ddconf-common-solver-runbook.md) — 共同证书到正式求解的执行手册
- [ddconf-execution-log.md](ddconf-execution-log.md) — ns-exo 新实验执行记录
- [ddconf-experiment-checklist.md](ddconf-experiment-checklist.md) — ns-exo 正式实验实施清单
- [ddconf-f623-protocol-independent-review.md](ddconf-f623-protocol-independent-review.md) — f623 冻结线性与 BDF2 协议独立源核
- [ddconf-hand004-protocol-retry.md](ddconf-hand004-protocol-retry.md) — hand004：原生启动前协议重试计划
- [ddconf-p256-protocol-retries.md](ddconf-p256-protocol-retries.md) — P256 三方法004：原生主机表示协议重试
- [ddconf-protocol-v1.md](ddconf-protocol-v1.md) — ns-exo 实验口径 v1（冻结）
- [ddconf-rc-p128-protocol-retry.md](ddconf-rc-p128-protocol-retry.md) — RC-v4 P128 的独立004前瞻重试
- [ddconf-report-story.md](ddconf-report-story.md) — 汇报主线与下一轮实验：几何约束的独立三维粗空间
- [ddconf-research-plan.md](ddconf-research-plan.md) — ns-exo 国际区域分解大会研究与实施计划
- [git-workflow.md](git-workflow.md) — GitHub 仓库与同步（历史说明，已由 AGENTS.md 取代）

## 设计与契约（9）

- [ddconf-cycle-design.md](ddconf-cycle-design.md) — E7：按真实工作量比较粗校正、光滑器与分解复用
- [ddconf-e6-construction-design.md](ddconf-e6-construction-design.md) — E6：同表面、同预算的手工粗网格新生成实验
- [ddconf-large-audit-execution-contract.md](ddconf-large-audit-execution-contract.md) — 正式大例的只读批量审计合同
- [ddconf-large-execution-proposal.md](ddconf-large-execution-proposal.md) — 大例 P128/P256 的冻结线性与三步积分执行建议
- [ddconf-physical-jacobian-probe-design.md](ddconf-physical-jacobian-probe-design.md) — 冻结 Jacobian 随机范数与跨 P 诊断设计
- [ddconf-rc-profile-contract.md](ddconf-rc-profile-contract.md) — RC 图策略的公共入口合同
- [ddconf-rc-public-invalidation-design.md](ddconf-rc-public-invalidation-design.md) — RC 结构变化的公开 PC 失效协议草案
- [ddconf-rc-runtime-contract-v4.md](ddconf-rc-runtime-contract-v4.md) — ddconf-rc-runtime-contract-v4
- [ddconf-rc-v4-large-comparison-design.md](ddconf-rc-v4-large-comparison-design.md) — ddconf-rc-v4-large-comparison-design

## 结果与读数（12）

- [ddconf-act2-fine1.md](ddconf-act2-fine1.md) — fine1 上的三方法对照：γ、ω 与组合方式
- [ddconf-act3-geometry.md](ddconf-act3-geometry.md) — 第三幕：三个几何消融 —— 覆盖、中心线精度与 1D 分辨率
- [ddconf-buffered-writer-c6-result.md](ddconf-buffered-writer-c6-result.md) — 64 KiB writer 的 C6 完整小门槛
- [ddconf-coarse-cache-actual-result.md](ddconf-coarse-cache-actual-result.md) — Tiny coarse-cache 实际闭合结果
- [ddconf-coarse-correction-readback.md](ddconf-coarse-correction-readback.md) — 单次粗修正的独立有限元读回
- [ddconf-e7-public-results.md](ddconf-e7-public-results.md) — E7 首轮：固定细系统的乘性/加性 pipeline 对照
- [ddconf-formal-p256-centerline-ts3-result.md](ddconf-formal-p256-centerline-ts3-result.md) — 原始 controlled 的 P256 中心线三步积分
- [ddconf-formal-p256-hand-ts3-result.md](ddconf-formal-p256-hand-ts3-result.md) — P256 手工粗网格三步积分：原 APP4c 正式结果
- [ddconf-formal-results.md](ddconf-formal-results.md) — 首轮新实验：已验收事实与边界
- [ddconf-large-current-results.md](ddconf-large-current-results.md) — 3756 万四面体上的非嵌套粗空间实验
- [ddconf-rcr-9cycle.md](ddconf-rcr-9cycle.md) — 全身 9 周期 RCR 瞬态：逐周期逼近记录（2026-12-05）
- [ddconf-vtkhdf-export.md](ddconf-vtkhdf-export.md) — VTKHDF 时间序列导出（ns-exo）

## 审计与复核（20）

- [A-transfer.md](audit-20261201/A-transfer.md) — A — 3D↔1D 传递算子审计（Liu, Qi, Cai, SISC 46(1):S1–S23, 2024）
- [B-operator.md](audit-20261201/B-operator.md) — B-operator 审计：1D 粗算子 `A_c`（论文 (3.8)–(3.14)）
- [C-solver.md](audit-20261201/C-solver.md) — C-solver 审计：3D 离散 + 外层求解器（Liu, Qi, Cai, SISC 46(1):S1–S23, 2024）
- [ddconf-centerline-vs-liu-audit-20261201.md](ddconf-centerline-vs-liu-audit-20261201.md) — 1D 粗空间实现 vs Liu 等（SISC 2024）的逐项审计（2026-12-01）
- [ddconf-coarse-cache-fixture-eligibility-review.md](ddconf-coarse-cache-fixture-eligibility-review.md) — tiny coarse-cache fixture 的全部静态适用合同
- [ddconf-f623-main-capacity-review.md](ddconf-f623-main-capacity-review.md) — 修复cohort主程序构造容量门槛
- [ddconf-fast-validator-review.md](ddconf-fast-validator-review.md) — checked-stack canonical validator 的独立小门槛
- [ddconf-final-runtime-audit.md](ddconf-final-runtime-audit.md) — 最终双并行度计划与独立 runtime 审计
- [ddconf-large-run-audit.md](ddconf-large-run-audit.md) — P128/P256 结果的独立数值审计
- [ddconf-native-host-summary-review.md](ddconf-native-host-summary-review.md) — 两节点原生主机摘要的独立消费者修复
- [ddconf-parmmg-interface-audit.md](ddconf-parmmg-interface-audit.md) — ParMMG 分区界面：源码合同、实际粗规模与缺失证据
- [ddconf-petsc48-aij-allocation-audit.md](ddconf-petsc48-aij-allocation-audit.md) — PETSc 48cd AIJ 扩容与 RC 图预分配的只读核查
- [ddconf-rc-cache-api-source-review.md](ddconf-rc-cache-api-source-review.md) — 图替换后的 solver 缓存：只读接口核查
- [ddconf-rc-mpiaij-submatrix-reuse-review.md](ddconf-rc-mpiaij-submatrix-reuse-review.md) — SDK008 的 MPIAIJ reference 刷新失败
- [ddconf-rc-pc-pattern-lifecycle-audit.md](ddconf-rc-pc-pattern-lifecycle-audit.md) — Public matrix duplication and PC pattern invalidation audit
- [ddconf-runtime-multiwindow-review.md](ddconf-runtime-multiwindow-review.md) — Runtime 多采样窗口的消费者适配
- [ddconf-stabilization-aux-independent-review.md](ddconf-stabilization-aux-independent-review.md) — 单元度量 P0 辅助场：独立第二审查
- [ddconf-stabilization-metric-review.md](ddconf-stabilization-metric-review.md) — 稳定化 metric 的单元身份修复审查
- [ddconf-stabmetric-six-ts-independent-audit.md](ddconf-stabmetric-six-ts-independent-audit.md) — 新稳定化源码六组合三步 TS 独立审计
- [ddconf-szcs-kml-selection-review.md](ddconf-szcs-kml-selection-review.md) — SZCS KML 选库与固定 NEON 候选

## 重试与准备（11）

- [ddconf-centerline005-observer-retry.md](ddconf-centerline005-observer-retry.md) — CL/P256/005：保留004失败并前置观察者READY
- [ddconf-cl128-deadline-2187172.md](ddconf-cl128-deadline-2187172.md) — CL/P128 首轮冻结线性作业：期限失败
- [ddconf-cycle-controls-pilot.md](ddconf-cycle-controls-pilot.md) — 显式cycle：最小同local预算试验分支
- [ddconf-e5-p512-reader-preflight.md](ddconf-e5-p512-reader-preflight.md) — E5 P512 的分阶段可行预检
- [ddconf-first-linear-resource-budget.md](ddconf-first-linear-resource-budget.md) — 首轮大规模 frozen-linear 与三步资源预算草稿
- [ddconf-hand128-deadline-2187523.md](ddconf-hand128-deadline-2187523.md) — Hand/P128/004：Jacobian 阶段期限失败
- [ddconf-p256-hand-first-transient-preparation.md](ddconf-p256-hand-first-transient-preparation.md) — P256 手工粗空间首轮三步积分准备
- [ddconf-p256-post-capacity-readiness.md](ddconf-p256-post-capacity-readiness.md) — P256 容量收口后的正式线性准备状态
- [ddconf-rc-p128-hand005-retry.md](ddconf-rc-p128-hand005-retry.md) — RC-v4 P128 hand005：前置协议重试
- [ddconf-runtime-login-observer.md](ddconf-runtime-login-observer.md) — 无计算节点 CLI 的原生资源采证
- [ddconf-small-runtime-pilot.md](ddconf-small-runtime-pilot.md) — P4 runtime 端到端小验证

## 缓存 / 网格 / 中心线 / 通信（38）

- [dawn-szcs-performance-20261119.md](dawn-szcs-performance-20261119.md) — Dawn 与 szcs 性能对照及配置排查
- [ddconf-bc-source-mesh.md](ddconf-bc-source-mesh.md) — 显式 BC 源与 PETSc 拓扑缓存
- [ddconf-bounded-stream-writer-candidate.md](ddconf-bounded-stream-writer-candidate.md) — 外排序输出缓冲候选
- [ddconf-cache-cost-notes.md](ddconf-cache-cost-notes.md) — 拓扑缓存小验证的成本口径与剩余开销
- [ddconf-cache-expand-guide.md](ddconf-cache-expand-guide.md) — ns-exo 全身算例 · 逐级扩分与 per-rank 网格 cache 复现指南
- [ddconf-centerline-fine-pattern-invalidation.md](ddconf-centerline-fine-pattern-invalidation.md) — 项目粗校正的显式 fine-pattern 失效接口
- [ddconf-centerline005-actual-metadata.md](ddconf-centerline005-actual-metadata.md) — CL/P256/005 实际计划修订凭据
- [ddconf-comm-tuning.md](ddconf-comm-tuning.md) — 通信与启动口径：单节点、跨节点，以及节点本身
- [ddconf-containment-postprocess.md](ddconf-containment-postprocess.md) — 已完成包含性 membership 的边界与节点体积权重后处理
- [ddconf-dawn-f623-portability.md](ddconf-dawn-f623-portability.md) — Dawn f623 构建与小门槛预案
- [ddconf-dawn-sampler-lifetime.md](ddconf-dawn-sampler-lifetime.md) — Dawn 单节点采样器的终态所有权
- [ddconf-global-containment-diagnostic.md](ddconf-global-containment-diagnostic.md) — 原始全局粗域包含性诊断
- [ddconf-main-mesh-capacity-controller.md](ddconf-main-mesh-capacity-controller.md) — 主应用网格容量门槛
- [ddconf-main-mesh-observability.md](ddconf-main-mesh-observability.md) — 主程序 mesh 构造：551 冻结源的只读判别
- [ddconf-mesh-cache-observability.md](ddconf-mesh-cache-observability.md) — B61 serial conversion：只读阶段与证据核查
- [ddconf-mesh-cache.md](ddconf-mesh-cache.md) — 网格缓存（per-rank 二进制缓存）：把 5 小时网格相变成一次性
- [ddconf-rc-cl128-closed-timing-windows.md](ddconf-rc-cl128-closed-timing-windows.md) — 三次候选 P128 中心线冻结求解的时间窗口
- [ddconf-rc-cl256-closed-timing-windows.md](ddconf-rc-cl256-closed-timing-windows.md) — 候选 P256 中心线重复的封存时间窗口
- [ddconf-rc-cl256-three-closed-timing-windows.md](ddconf-rc-cl256-three-closed-timing-windows.md) — 三次候选P256物理1D冻结求解的封存窗口
- [ddconf-rc-cold-ts-and-fixed-gates.md](ddconf-rc-cold-ts-and-fixed-gates.md) — RC 候选：首次 TS 顺序与固定准入设计
- [ddconf-rc-fixed-gates.md](ddconf-rc-fixed-gates.md) — RC 候选的固定容量与正式入口
- [ddconf-rc-graph-lifecycle.md](ddconf-rc-graph-lifecycle.md) — RC structure and persistent-PC lifecycle diagnostic
- [ddconf-rc-graph-preallocation.md](ddconf-rc-graph-preallocation.md) — RC 图预分配候选：默认关闭，尚未计算验证
- [ddconf-rc-outer-owner-isolation.md](ddconf-rc-outer-owner-isolation.md) — RC 外层清理依赖与硬件 SDK 隔离
- [ddconf-rc-preallocation-cohort-route.md](ddconf-rc-preallocation-cohort-route.md) — RC 图预分配：下一数值 cohort 的最小资格路线
- [ddconf-rc-registered-handler.md](ddconf-rc-registered-handler.md) — RC 图并集的显式求解器通知候选
- [ddconf-rc-sdk-publication.md](ddconf-rc-sdk-publication.md) — RC 容量与正式入口的源码发布合同
- [ddconf-rc-single-asm-registry.md](ddconf-rc-single-asm-registry.md) — Pattern 通知 registry 的单 ASM 范围
- [ddconf-rc-small-transient-admission.md](ddconf-rc-small-transient-admission.md) — RC 图优化的新六组小 TS 准入
- [ddconf-rc-symmetry-and-layout-lifetimes.md](ddconf-rc-symmetry-and-layout-lifetimes.md) — RC 候选：symmetry setter 修复与布局引用相位
- [ddconf-stabilized-consumer-gate.md](ddconf-stabilized-consumer-gate.md) — 修复单元稳定化度量后的生产 consumer 小门槛
- [ddconf-stream-admission.md](ddconf-stream-admission.md) — schema2：流式穷尽缓存准入
- [ddconf-stream-consumer-project.md](ddconf-stream-consumer-project.md) — 小 backend gate 的独立数值 APP 入口
- [ddconf-streaming-execution-plan.md](ddconf-streaming-execution-plan.md) — 大文件流式准入与 P128/P256 新运行
- [ddconf-tiny-coarse-cache-qualifier.md](ddconf-tiny-coarse-cache-qualifier.md) — 独立 tiny coarse-cache 生命周期门槛
- [ddconf-transfer-point-diagnostic.md](ddconf-transfer-point-diagnostic.md) — 可选点级 transfer 诊断
- [ddconf-transfer-statistics-semantics.md](ddconf-transfer-statistics-semantics.md) — hand004 transfer 统计：当前含义与后续受控实验
- [ddconf-wk-rc-production-pair.md](ddconf-wk-rc-production-pair.md) — 注册 RC 图策略的生产 P4 对照

## 其他（32）

- [ddconf-5kw-hand-solve.md](ddconf-5kw-hand-solve.md) — 5kw 全身细网格 + 手工粗网格：第 2 步停滞的根因与正式求解
- [ddconf-baseline-fixed-runtime-retries.md](ddconf-baseline-fixed-runtime-retries.md) — Fixed baseline runtime-evidence retries
- [ddconf-baseline-hand-bdf2-cross-p.md](ddconf-baseline-hand-bdf2-cross-p.md) — 基线手工粗空间的三步 BDF2 跨 P 配对
- [ddconf-bdf2-closed-work-by-step.md](ddconf-bdf2-closed-work-by-step.md) — 闭合三步 BDF2 的按步工作表
- [ddconf-coarse-correction-residual-ray.md](ddconf-coarse-correction-residual-ray.md) — 已存粗校正的单步残差方向核查
- [ddconf-construction-timing.md](ddconf-construction-timing.md) — 构造阶段计时：仪表合同
- [ddconf-e6-retreat-pde.md](ddconf-e6-retreat-pde.md) — Y65 端部退距：重新求解同一细系统
- [ddconf-e6-small-fe.md](ddconf-e6-small-fe.md) — E6 固定网格的小规模 FE 对照
- [ddconf-e6-terminal-retreat.md](ddconf-e6-terminal-retreat.md) — Y65-K64 P 的端部退距诊断
- [ddconf-e6-vpe-backend.md](ddconf-e6-vpe-backend.md) — E6 route-A V/P/E backend
- [ddconf-e7-public-pipeline.md](ddconf-e7-public-pipeline.md) — E7 最小实际组合对照
- [ddconf-final-solver-controller.md](ddconf-final-solver-controller.md) — P128/P256 正式求解的外部统一入口
- [ddconf-ijacobian-stage-diagnostics.md](ddconf-ijacobian-stage-diagnostics.md) — 有界 Jacobian 阶段诊断（默认关闭）
- [ddconf-implementation-notes.md](ddconf-implementation-notes.md) — ns-exo 新实验实现记录
- [ddconf-jacobian-factor-reuse.md](ddconf-jacobian-factor-reuse.md) — 首轮装配与后续复用：静态机制及最小验证
- [ddconf-large-jacobian-observability.md](ddconf-large-jacobian-observability.md) — 大规模 IJacobian 装配：只读可观测性与复杂度研究
- [ddconf-large-szcs-controls.md](ddconf-large-szcs-controls.md) — SZCS 大网格分阶段控制草案
- [ddconf-launch-record-publication.md](ddconf-launch-record-publication.md) — Launcher record publication and bounded visibility
- [ddconf-native-running-representation.md](ddconf-native-running-representation.md) — RUNNING 原生资源记录的冗余字段
- [ddconf-owned-process-exit-race.md](ddconf-owned-process-exit-race.md) — 编译进程退出与 procfs 竞态
- [ddconf-p256-main-capacity-draft.md](ddconf-p256-main-capacity-draft.md) — P256 主应用容量接线草稿
- [ddconf-patient-mass-balance.md](ddconf-patient-mass-balance.md) — 已封存患者入口与出口流量对照
- [ddconf-runtime-hardware-probe.md](ddconf-runtime-hardware-probe.md) — 外部 CPU / 每 host 库探针 schema 2
- [ddconf-runtime-loader-spelling.md](ddconf-runtime-loader-spelling.md) — Runtime loader spelling and retained file identity
- [ddconf-runtime-probe-queue-broker.md](ddconf-runtime-probe-queue-broker.md) — 提交前启动的 SDK004 queue broker
- [ddconf-small-transient-validation.md](ddconf-small-transient-validation.md) — 原 Exodus 与缓存的真实短时积分门槛
- [ddconf-small-ts-cost-research.md](ddconf-small-ts-cost-research.md) — 六个真实小积分的建层、更新与复用成本
- [ddconf-tight-ts-diagnostic.md](ddconf-tight-ts-diagnostic.md) — 单独收紧容差的 y30 短时诊断
- [ddconf-tumor-interior-points.md](ddconf-tumor-interior-points.md) — 肿瘤内部斯坦纳点对三维粗空间收敛性的影响
- [ddconf-wholebody-steady-barrier.md](ddconf-wholebody-steady-barrier.md) — Whole-body steady state: the dt barrier (2026-11-25)
- [20261213-wrap-merge.md](handoff/20261213-wrap-merge.md) — Handoff — wrap 并行化 + 子通信域合并（2026-12-13）
- [Dawn_Fine1_hand_1D_实验与对话整理_2026-11-19.md](notes/Dawn_Fine1_hand_1D_实验与对话整理_2026-11-19.md) — Dawn 超算、四种粗空间对照与 Fine1 实验整理
