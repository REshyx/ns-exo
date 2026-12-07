# RC 结构变化的公开 PC 失效协议草案

这是只读源研究与接口草案，不是已实施后继算法。ef3 原候选、6cf 拒绝诊断、各软件 build 与失败作业保持原样；不删除旧 guard，不改 private Mat/PC state，不编新 FEM、不提交 MPI。是否采用此方案，仍等 ROOT 审查及新小门槛。

实际 P1 诊断 `2188693` 已给出第一次 active 扩图的 public `beforeNZ=2 / replacementNZ=2 / historyMax=2`，原 `STATE_NOT_NEWER / PETSc56` 拒绝仍成立。这证明 fresh Mat 的 public NZ state 不能按图条目数或跨对象单调计数来猜。旧 `2188562` 没打印这些值，不能把新观测回填旧作业。

## 已核 primary API

源根 `/home/share/nsls_chenrl/ns-exo-port-20261119/software/petsc`。

| 位置 | 实际行为 |
|---|---|
| `src/ksp/pc/interface/precon.c:1239–1308` | `PCSetOperators` 明确允许 NULL 移除矩阵；Pmat 指针改变时将 PC 所存 matrix/NZ state 置为 -1。先增新引用再释放旧引用。不销毁 PC 类型、options、ASM IS 或子 KSP 配置。 |
| 同文件 `PCSetUp:1092–1108` | 首次 setup 用 DIFFERENT；否则根据保存的 state 决定 SAME/DIFFERENT。`reusepreconditioner && setupcalled` 会提前返回，因此不能靠 pointer roundtrip 暗中覆盖此显式复用意图。 |
| `src/ksp/pc/impls/asm/asm.c:274–294,402–405` | DIFFERENT 分支销毁旧局部矩阵，用 INITIAL 重建 submat，再把新 submat 设到已有子 KSP；不像 PCReset 那样销毁 ASM 子域配置。 |
| 同文件 `PCReset_ASM:645–680` | 会 KSPReset 子 solver，并销毁 IS/局部 scatter/work/sub-mat-type 等。不能把它当“保留全部 ASM 配置的轻量失效”。 |
| `centerline_pc.cxx:1141–1158` | 项目 shell setup 仅 forward 当前 A/P 到 inner/post；Galerkin 对已有 cl.A 走 MAT_REUSE。单失效 outer shell 不证明内部缓存或旧 product 已被清除。 |
| `BenchFrozenSystem` 当前冻结流程 | 独立 J 的 IJacobian callback 先发生，之后才 `KSPSetOperators(ksp,J,J)`；outer 此时可能不持有当前 J。 |

源文件 SHA256：precon.c `372439e11191e9d46703997205f88ec774772ccf6ceec4d0f0bc762099c51b91`，asm.c `301f3ba7ef6fc713d175721d36e2d380384d41d1771abc832eb08e194b4b446b`，shellpc.c `ae7f2889300c7bea3be5dbaeb35dca7172193bce7012491ba720fccc9ef06e26`。原 source snapshots 位于本地 `work/performance-evidence/rc-graph-preallocation-source-001`。MatDuplicate 的通用/MPI 包装不保证保留 parent NZ state 或全部通用 metadata，不能用它替代此协议。

## 建议的分层接口（尚未执行）

保留 `wk_rc_graph::Ensure(wk,Mat,callback,role)` 旧 strict 模式。另加显式、已审的 `PatternChangeHandler` 合同；NULL handler 时继续执行旧 `STATE_NOT_NEWER` 规则。新模式不能靠 caller 忘记调用某个 post 函数来获得“通过”。

拟增加的报告只包含：目标 Mat、matrix role、global added unique entries、public before/replacement state、是否改变图，以及已核 handler 的结果。handler 必须在真实 `globalAdded>0` 且当前 IJacobian 不在 KSPSolve 内时执行。所有 rank 对应同一分支。没有完整 handler 合同，或关联/配置未知，明确拒绝。

安全顺序拟为：实际图扫描/建立 fresh union → preflight 全部已知 PC 关联及配置 → 公开失效已关联缓存/清旧 3D product → public HeaderReplace → 恢复受控 metadata → 原 RC 数值插入/assembly → 原 KSP setup/solve。preflight 必须先于任何 NULL roundtrip，以免已知不支持的配置产生半套失效。若后续库操作失败，整个新 run 失败保留，不在旧 cohort 上自动继续。

## 一个 PC 的失效操作

1. 先 `PCGetOperatorsSet`；两者均未设置就记录 `not_associated`，不调用会懒造 Mat 的 Get。部分设置是当前协议未覆盖情形，拒绝。
2. 两者均设置后才 `PCGetOperators`。只有 A 或 P 实际指向即将替换的目标 Mat，才属于本次失效；另一套无关矩阵保持。不以“outer 存在”代替关联证明。
3. 检查 `PCGetReusePreconditioner`。若显式 true，当前候选拒绝，不静默改成 false。
4. 对借用 A/P 各自 `PetscObjectReference`，即使 A==P 也持有两份平衡引用；随后 `PCSetOperators(pc,NULL,NULL)`，再 `PCSetOperators(pc,A,P)`，最后各自 MatDestroy 释放临时引用。NULL 期间不能发生 PC setup/solve。

此 roundtrip 使用库提供的 pointer-change 机制使下一次 PCSetUp 选择 DIFFERENT，不写任何私有 counter。源契约保留 PC 类型、prefix/options、ASM IS 与既有子 KSP。实际小门槛仍须记录 local IS/signature、子 solver 类型与 ILU levels、symbolic/numeric factor 事件及 solve，不能只说“调用过 setter”。

`LoggedIJacobian` 可由已有 `user->ts → TSGetSNES → SNESGetKSP` 找到 outer。TS/SNES/outer KSP 是借用对象，不能在这里 Destroy 或整体 Reset。项目 helper 还必须检查 `cl->inner` 和显式非 NULL 的 `cl->post`；同一 PC 指针只处理一次，默认 post=NULL 代表共享 inner，不制造第二个 PC。

## Galerkin 与物理 1D 分开

第一版安全实现建议对 3D Galerkin 的旧 product 做完整、项目拥有的 teardown：`KSPDestroy(&cl->ksp)`、`VecDestroy(&cl->ycl/zcl)`、`MatDestroy(&cl->A)`，均在 fine HeaderReplace 之前完成。此处只能销毁项目拥有的 coarse 对象，不能销毁 outer。下次原 `CenterlinePCSetUp` 见 cl.A=NULL，必须走 MAT_INITIAL；原 coarse solver 工厂重新解析相同已冻结选项、创建相同布局的向量。销毁 KSP 而不同时清 ycl/zcl，会使 `ClSetCoarseSolver(!ksp)` 覆盖向量造成泄漏，不能采用。

可进一步研究保留 coarse KSP/向量的版本，但需先确保旧 product 及 factor 的引用和缓存已安全解除；不把“本地 cl.A=NULL”误当作旧 product 已无其它引用。第一版优先完整持有对象生命周期，接受结构变化时重新建层的可测成本。

物理 1D coarse A/KSP 不由 fine 稀疏图决定，此事件不重建它；dt/WK tangent 原有更新逻辑继续独立执行。传递矩阵 E 与粗空间布局均不变，未知 coarse-layout 变化拒绝，不假装属于本图优化。

## 矩阵选项与性能口径还有一个显式待办

ASM 的首次 setup（asm.c:208–213）在全体 rank 单子域时会对 Pmat 设置公开 `MAT_SUBMAT_SINGLEIS=true`。后续 HeaderReplace 会换存储；只凭创建时 AIJ 默认不足以证明 late-activation 后这个已知 hint 仍保留。实现必须基于已审 ASM 子域合同明确携带/重新设置该 hint，或限制当前 first-static-WK 路径、对其它 late 情形明确拒绝。不能把程序化 option 当成未出现 `-mat_*` 就不存在。其它未知程序化配置仍不在当前受控契约内。

首次 union 仍可能同时持有旧 fine J、新 union 与已有因子；完整 coarse teardown 可减少其中一部分，不能拿原 complete HWM 当新峰值上界。新小 gate 必须保存 since-start HWM 和完整 setup/solve 口径。任何失效调用、重新 symbolic 或 INITIAL product 成本都要计入新 cohort，不能暗中从性能时间里扣除。

## 下一门槛

先以实际 state 拒绝见证审定新协议，再实现独立新候选。generic driver 验证持久 PC 的 0→非0、重复、新值、new Mat、重叠 outlet、真实图变化的明确策略、完整 stored CSR/值/真残差/metadata refs。生产小例另验 off/on J/RHS/step/原 target、完整 PC/KSP、ASM signature 与所用策略，二者均不能由源码说明或编译替代。默认关闭、旧数据不改、新计算只能由 ROOT 唯一提交。
