# 项目粗校正的显式 fine-pattern 失效接口

本文对应候选 `CenterlinePCPrepareFinePatternChange / Commit / Destroy`，只做缓存生命周期处理。尚未编译或运行，也不赋予新预分配优化任何 PDE 资格。旧 APP4c、所有正式 job、原 API 的正常 setup/apply 路径保持不变。

## 调用与所有权

dispatcher 必须在同一个同步 Ensure 内完成所有消费者的 Prepare，然后替换 fine Mat 的内部图存储，才调用各 Commit，最后无条件 Destroy 计划。项目 shell 的 outer PC 由 dispatcher 的 shared PC plan 单独处理；本接口只处理 `cl->inner/post` 和 coarse 产品。任何失败都不得继续 setup/apply；Commit 是破坏性缓存操作，没有跨多消费者的回滚承诺。

计划只借用 cl、PC、KSP、Mat、Vec；owner 必须活到 Destroy，期间不能并发 setup、apply、换 operator 或改 E。不得将计划或带 PC/KSP 强引用的 handler compose 到 Mat。shared helper 的 A/P 强引用只存在于 NULL→restore 的局部操作，IS 对照引用只存在于这个短计划。未 Commit 就 Destroy 是取消，未修改任何求解器。

`inner` 与可选 `post` 传给 shared `fine_pattern_pc` registry，按 PC 指针去重；默认 post=NULL 的两次 apply 只有一个 factor consumer。只对 A 或 P 指针等于 changedMat 的 consumer 失效。未关联、未设置 operator 的 PC 不被伪造或修改。但若已有 warm 3D PtAP 且其 fine operand 不是 changedMat，不能仅据“当前未关联”推认未来也无关联：新的 frozen J 可能紧接着被绑定，并触发旧产品的 MAT_REUSE。此时在任何 fine 图替换之前精确拒绝 `RC_PATTERN_CENTERLINE_FUTURE_FINE_P_REQUIRED`，旧对象不变；separate Jac≠P / warm fresh-Mat 切换现均 unsupported。若以后需要支持，须由 callback 显式声明将来绑定的 fine P 并另审生命周期，不能只删除这个检查。

这只是发生图通知的受审路径，不能宣称覆盖所有绕过 Ensure 的任意新 operator/新图切换。受审 TS 固定 fine Mat，单次 cold Frozen 的 coarse 产品尚未存在。只接受已知的单域 restrict ASM / factor 合同、reuse=false，单域 `MAT_SUBMAT_SINGLEIS` 是明确重新 setter 的承诺，不声称从 PETSc getter 观测该 flag。

**新增严格边界**：distinct post PC 暂拒绝 `RC_PATTERN_CENTERLINE_DISTINCT_POST_UNSUPPORTED`。实际 PETSc mpiov.c:1946–1948 一次 SingleIS 提取会消费 hint；两个 consumer 在真正 setup 前各 setter 一次，不能保证 inner 用完后 post 仍有这个承诺。当前不改原正常 setup 或库源码；只支持 default post=NULL / same-PC alias。在有显式、受审 per-owner setup 协议之前，不把独立 post 的成功 INITIAL 或静态六TS当成后续 numeric REUSE 刷新资格。

## 三维 PtAP 与物理一维的区别

现有 `CenterlinePCSetUp` 使用 `MatGalerkin(E,P,E)`。所核 PETSc `matrix.c:11530–11531` 转成 `MatPtAP(P,E)`，`10471–10474` 创建公开 product 类型 PtAP、operands `(P,E,NULL)`。Prepare/Commit 用 `MatProductGetType/GetMats` 精确核这个组合，不能凭“当前 shell 属于此方法”就丢所有 coarse 数据。产品 metadata 被清除、布局不识别、E 被更改等情况明确拒绝。

仅当 coarse 产品的第一个 operand 真等于 changedMat，Commit 才执行：

1. shared inner/post invalidation，保原 fixed domain 与配置；
2. `KSPSetOperators(coarseKSP,NULL,NULL)`，移除 KSP/PC 对旧 coarse Mat 的两份 operator 引用；
3. `MatDestroy(&cl->A)`，释放 cl 的旧产品引用，令下次原 setup 自然走 `MAT_INITIAL_MATRIX`。

保留原 coarse KSP 与 ycl/zcl。受影响 coarse KSP 必须是 PREONLY/LU、reuse=false、非 inplace，原两个 operator 都等于 cl->A；粗向量的 global/local size 和 ownership 必须与 PtAP/E 的列分布严格相同。KSP、PC、prefix、factor solver/ordering 等配置对象未被重建，因此不靠重新读取 options 猜原配置。旧数值 factor 的实际释放/重建发生于 PETSc 后续 setup，**不是本通知实际观测到一次 symbolic/numeric factor**。

依据所核 PETSc：`KSPSetOperators:542–552` 转发 PC 并标下一 matrix setup；`PCSetOperators:1286–1300` 在 P 指针切换时把缓存 states 置 -1；`PCSetUp:1093–1105` 判为不同 nonzero pattern；`PCSetUp_LU:94–115` 丢旧 factor 并重新 symbolic。保留 KSP 的 coarse 向量可继续用，因为 E 和 coarse layout 在通知前后未变。可在下一 setup 前再次收到通知：只承认 A=NULL、KSP/vec 完整且两个 operators 都未设置的已分离 pending 状态，不制造 placeholder Mat。下一次原 `ClSetCoarseSolver` 仍使用同 KSP/vec 配新 A。

physical 1D 模式的 A 来自 `ClAssembleStokes(nu,dt,Ro)`，并非这个 fine 图的产品；此接口保留其 A/KSP/vec，即使 fine inner/post 需要失效。原 dt/Ro 改变触发的重建函数不变。

## 统计与拒绝范围

summary 的 PC 计数是本 rank 的 registry 计数，不能直接称全局 factor 次数。`singleis_reapplied` 只表示 setter 已完成。另报产品是否存在/匹配/被丢、是否待 INITIAL、KSP/vec 是否在本操作中保留、physical coarse 是否保留。它们不是实际 setup/factor event 计数；后者需真实事件/显式计数门槛。

未知 shell、未知/多 ASM domain、reuse=true、缺少公开可核 IS、受影响的非 PREONLY/LU/inplace coarse solver、非项目 PtAP operands、粗向量布局不符、跨 rank 模式/关联不一致、Prepare 后 owner/E/产品发生改变、一份计划重复 Commit，均拒绝；不 silently reset 到默认配置。frozen 的独立 J 若与现有 inner/coarse 产品无指针关联，不得影响那个现有 operator 的缓存。

## 必须完成的真实 gate

当前仅可用 `verify/check-centerline-pattern-source.py --output FRESH.json` 证明旧 source 的所有 PetscErrorCode 函数文本未改；这不是 PC action 或数值证明。合并 shared header/main dispatcher 后才编译。后续小 gate 至少覆盖：

- cold、warm 数值更新、warm graph 增长、重复 Ensure、Prepare 后取消；同一 Mat 对象不依赖跨对象 nonzero-state 计数单调。
- inner/post 同指针去重及default共享；两个独立post在任何图替换前精确拒绝，核原引用/矩阵/配置不变。若以后支持则另测每owner setup前setter和后续纯numeric REUSE，不能只靠INITIAL。
- 3D PtAP warm 产品：旧产品被分离，下一实际 setup 是 INITIAL，新 coarse KSP 仍同一对象/配置、ycl/zcl 不泄漏，真实 symbolic/numeric 事件符合预期。
- physical1D warm 产品：fine 图变化使 local/outer 重建，physical coarse A/KSP/vec 保留；dt/Ro 改变仍按旧路径重建。
- cold、产品尚不存在的 frozen 独立 J 不误清其它消费者；warm PtAP 已存在时 fresh fine J 必须在 graph replacement 前精确拒绝，原矩阵/产品/KSP/vec/引用保持。
- 错 solver/reuse/domain/metadata/layout、Prepare 后换 E/owner、重复 Commit、隐藏坏 rank 均拒绝，拒绝前矩阵值/图/owner 配置保持原样。
- 完整生产 Y30 on/off stored CSR（含显式零）、J/RHS/约束、11 physical exports、4 own/cross 原 target 真残差、实际 cleanup/source/input/libs 闭合；generic lifecycle 通过不能代替此项，反之首次生产 callback 通过也不能绕过 warm gate。

不得根据本接口的静态来源或小 gate 预认任何 37M PDE/性能结果；所有活 APP/SDK 和历史失败继续原样保留。
