# tiny coarse-cache fixture 的全部静态适用合同

此审查以 v4 `9d1c360ad75324da1ac157012a55f5d5de7ab115` 的四份生产源码为准，只读逐字节核对到该 Git blob：WK header `eda03ce6…`、shared PC header `602e136c…`、centerline CXX `3f7d8845…`、公开 header `cf6210cd…`。参照已实际成功 generic 的工厂 `rc_graph_lifecycle.cxx`（c80d3d9，SHA c236ba78…）；被审旧 tiny fixture 是 f725390（SHA 16fcb67f…）。不改生产头、NUM、FEM、旧 SDK 或作业。

2190199 在读取 factor event 的初始化阶段失败，未进入被测 API。2190314 已执行 P1 `ptap_shared` 的 cold/cold_numeric 检查，随后在 WK 第 344 行以 ARG_INCOMP75 拒绝：手工 AIJ 没有 Mat DM。该范围不代表整个 API 成功。本文完成的是后继 fixture 的静态前置清单；新 owner 工厂尚待其明确源码 pin，不能据此称第三次 fixture 已准备或计算通过。

## WK 前置与结构恢复

| 编号 | 实际源码 | 必须满足的条件与下一 fixture 的见证 |
|---|---|---|
| W01 | WK 303–316 | real PETSc；矩阵已 assembled，实际类型恰为 SeqAIJ/MPIAIJ；所有 rank 的 `wk` 非空、n 非负，有 outlet 时 stencil/tangent 指针齐全。不能用 device/派生 type 名称替代。 |
| W02 | 317–322、205–227 | n 在各 rank 一致；矩阵没有私有 PetscOptions，进程无全局或目标 prefix 的 `-mat_*` 项。受控工厂也不能程序化设置未审特殊选项；无 CLI 参数不能自动证明程序化 defaults。 |
| W03 | 141–183 | 初始无 typed history；已有时只能是 SELF ISGENERAL、local/global size 均 13、version/chunks/owner ID/max 合法，last 与 actual nonzeroState 相同。新 Mat 不复制旧 history；不外部删图或伪改 state。 |
| W04 | 323–344 | 方阵，`MatGetDM` 返回实际 DMPLEX。给 fine 和 fresh-negative Mat 都 Attach owner，不能只补主 fine。line DMPlex 只作合成 metadata owner，不宣称它是 6 DOF 的 FEM 离散。 |
| W05 | 333–349 | tangent 有限；dof 数可由 PetscInt 表示，firstOwned/ownedCount 非负且区间不越界；active outlet 的列均在 [0,N)，该区间中的每个行真属本 rank。所有 rank active 布尔 mask 一致。代码不比较 tangent 数值/weights；fixture 另外固定并核它们有限且长度匹配。 |
| W06 | 243–280、351–359 | 真正读取当前 owned row 图，列去重，只预分配 absent entries。两 support 必须各自增加真实缺槽，不能在第二次通知前用数值插入提前补齐第二 support。 |
| W07 | 359–399 | stored nz 可表示为 PetscInt；metadata 抓取含 DM、独立 row/col L2G、三个 nullspaces、fixed/vbs、VecType、name/prefix、已知 symmetry 与 no-offproc 标志。Mat 上不要新 Compose 任意 owner/PC 或未审 metadata；HeaderReplace 只重建已审合同。 |
| W08 | 376–383、445–455 | `SYMMETRY_ETERNAL=true` 必须已有 known symmetric 值；默认 false 不调用其 setter。四种 known flags 由实际 getter 观测，不为方便恢复伪造 symmetric/kernel。 |
| W09 | 399–421 | globalMissing>0 时，所有 rank 都必须有非空 name/context/完整 preflight/commit/cleanup。fresh counter 较大也不豁免 handler。全部 preflight 成功以后才 HeaderReplace。role/callback 是 fixture 固定有效值。 |
| W10 | 423–484 | 名称/prefix 在替换前复制；反向 union 后恢复元数据与 CPU defaults，显式 SINGLEIS setter。核 stored union cardinality、owned row/column 范围、BS、DM/L2G 对象相同、RC 缺槽为零；handler Commit 成功且 Cleanup 后 changed 才可为 true。 |
| W11 | 487–513 | 无 union 也写真实 history；后继只用 MatZeroEntries/原数值装配的单调图路径。HWM 是 since-start 的 Ensure 末端观测；不把 event/非零数或 HWM 当性能资格。 |

## 共享 PC 与 project shell 两阶段合同

| 编号 | 实际源码 | 必须满足的条件与下一 fixture 的见证 |
|---|---|---|
| P01 | shared 154–190 | registry 至多 16 项；按 PC 指针去重，null 跳过；同 communicator。**所有** unique PC，包括 unset/unassociated，必须是 LU/ILU、ASM 或明确授权 project shell。最多一个 unique ASM；alias 同指针只计一个。 |
| P02 | 191–222 | A/P 必须双 unset 或双 set，不能用 GetOperators 懒造缺的一侧；registry 数量及 association state 各 rank 相同。matched A/P 的十项 layout 与 changed 一致，reuse=false。 |
| P03 | 78–111 | factor 只支持 LU/ILU，reuse/inplace 均 false、无 private options；任何 explicit `*pc_factor_in_place*` token 都拒绝，即使值写 false。不要为“显式 false”添加该 options 项；核实际 getter。 |
| P04 | 113–151 | matched ASM 已 materialized，RESTRICT、一个域、outer/inner 非空且各 SELF、独立 IS 内容 snapshot；一个非空 subKSP，PREONLY，子 factor 满足 P03。ORDER 或 success+NULL 均不代表 setup，保持拒绝。fixture 必须先经 cold 原 setup，不能由 observer/preflight 补 setup。 |
| P05 | 233–266 | Commit 前完整重查 PC 类型、A/P 指针、reuse、target layout、ASM type/独立 IS 内容、原 subKSP/subPC identity。不允许 preflight/commit 之间改 registry、域、选项或 solver。 |
| P06 | 267–296 | 临时强持 A/P→NULL→恢复，核 operators/type/reuse 与域；固定一域 ASM 重设 SINGLEIS。Plan 只短期拥有 IS snapshot，不强持 PC/Mat；caller owner 必须活到 Cleanup，不能形成 Mat↔PC 环。 |
| C01 | CXX 165–190 | cl/changed/output 合法，同 comm；八项模式/对象存在性各 rank 一致，E 非空；changed 不是 E/Rt/coarseA。distinct post（非 inner alias）按固定 token SUP，不能绕过或当支持。 |
| C02 | 146–163、191–216 | warm Galerkin 必须仍有真实 PtAP product 元数据，operands 精确为 (changed,E,NULL)，coarse layout 精确等 E 的列分布，rank-wise matched 一致。fresh Mat 的 warm-old product 必须精确拒绝 FUTURE_FINE_P_REQUIRED；必须先让 fresh 过 W04，避免另一个前置错误掩盖此负例。 |
| C03 | 108–144 | matched/pending coarse KSP 为 PREONLY/LU、reuse/inplace=false，ycl/zcl 的 global/local/ownership 与粗矩阵/E 一致。matched 时 A/P 均指 cl.A；pending 时必须双 unset。不 manufacture placeholder Mat/Vec。MUMPS 的既有配置另作实际 witness。 |
| C04 | 194–221 | pending 是 A=NULL 但 KSP/ycl/zcl 均保留；嵌套 PC 用不授权 shell 的共享 helper，inner/post alias 去重，物理一维 coarse 不因 fine 图变更销毁。 |
| C05 | 223–271 | outer 与 project inner/coarse 的两次 Prepare 全部完成后才任何 Commit。Commit 重查全部 owner、E/coarse state/layout/product；只清理确切 matched Galerkin product，保 KSP/ycl/zcl；下一原 SetUp 因 A=NULL 走 INITIAL。 |

tiny Context 在调用共享 outer Prepare 前，还必须通过真实 `PCShellGetContext(outer)==cl` 授权；不能仅因类型名 shell 就允许未知 context。outerPlan 与 coarsePlan 都在同步调用内持有，Cleanup 和 Context 析构对 null plan 幂等；不在 Mat composition 上长期保存这些 owner。

## 合成 metadata 工厂与生命周期

1. **布局不能照抄 bs2。** generic 成功工厂特意用 2/2/2/0 的布局；此 tiny 使用 N6/PETSC_DECIDE，在 P4 是 2/2/1/1。用实际 `MatGetLocalSize`/owned range 创建 bs1、vbs=[1,…,1]（sum=localRows）；row L2G 为 actual owned globals，distinct column L2G 为完整 0..5，两者 bs1。不要用两行块跨过奇数 local rows。E 与 coarse 的 PETSC_DECIDE 列分布也须由实际 getter 核对，P4 粗层可能有空 local range。
2. 建立同 comm 的有界 line DMPlex、两个独立 L2G、`has_constant=false,n=0` 的 nullspace 与 transpose-nullspace、`has_constant=true` 的 near-nullspace。常数只作为 near metadata，不作为本非奇异 6x6 矩阵的物理 kernel。明确 VecType STANDARD、name/prefix；初始 Mat private options 为 NULL，eternal getter 为 false。保持原 Closed/Numeric 和插入顺序。
3. owner 是外部 RAII/显式销毁对象，Create/Attach 通过借用引用传递，不能按值复制 raw handles。MatSetDM/SetL2G/Set*NullSpace 获得其自身引用；owner 自己保 creation 引用，活期覆盖 fine、fresh、所有 KSP/PC/work Vec 和 HeaderReplace。不得给 Mat Compose 强持 KSP/PC 的额外对象。
4. 两次 pending 通知之间不 setup、不 solve、不数值插入、不额外补 SINGLEIS；两次原 factor event 计数必须不变。第一通知后 cl.A=NULL、coarse KSP operators 双 unset，第二次按 pending 路径再次接受。warm 的 INITIAL 后实际 coarse product ID 应改变，KSP/ycl/zcl 身份与配置保留；物理 coarse 必须原对象保留。
5. numeric-only 的 cold→cold_numeric、warm→warm_numeric 内，fine public ObjectId 应相同，子算子数值 state 和 factor state 应更新；跨 HeaderReplace 可以换 ObjectId，不能错误要求“同指针必同 ObjectId”。不添加 Ensure/补 hint 来替原 owner 走刷新。局部 MatLUFactorNum 是每 rank 当前 stage 的总计，含 local ILU/coarse LU，不能按一个总计伪分配每 owner 工作。
6. 在预期 SUP 的 distinct-post/fresh-warm 分支，before/after 读完整图/值/公共 IDs/state、四个既有 owner refs，加上新 metadata 六对象的 refs/IDs；需精确目标 token、无 Commit/SetUp/factor、原图与 refs 不变。构造 fresh 时同样 Attach metadata；销毁 fresh 后新 owner 引用必须回其受审基线，不能留下负例专属泄漏。
7. successful Ensure 以后不能强求所有 metadata refs 立即全等。旧 ASM subMat、GMRES/KSP work Vec 可以持有旧 row/column layout，使独立 L2G 各短期 +1；仅这两个受审槽/有界 phase 窗口允许，其他四槽默认严格不漂移。**generic direct 的 Mat reference count 全等条件不能直接套到 CL matched 3D**：销毁旧 PtAP 会释放产品对 fine operand 的引用，可能改变 fine Mat ref。该释放的精确 delta 必须由实际 MatProduct 源链和通知前后阶段记录独立绑定，不能预猜为 -1，也不能用此理由放宽所有 refs；如果产品还直接持其他 metadata，同样须另作明确源证据。negative/no-drop/physical 不允许借 matched-drop 容许计数漂移；无 union 则所有槽应不变。观察应 getter-only，不额外 Reference 或懒造算子。最终 creation baseline 仍是不可省略的硬门槛。
8. 最终先销毁 outerKSP，再 CenterlinePC（post alias 自有额外 Reference 必须与 post/inner 两次 Destroy 配对；也释放 coarse KSP/product/work Vec），再销毁 fine/fresh Mat。此后六个 metadata owner 引用须与 creation baseline 一致（通常各 1），最后释放 owner 自身并核所有句柄清空。`fineRefs==1` 只说明 fine 没有额外强引用，不能单独证明 metadata 无泄漏；两个条件都保留。实际 gate 仍须 P1/P2/P4 和原始终态全闭合。

## 当前阻断与准许范围

- 旧 f725 fixture 明确缺 fine/fresh metadata 工厂，已被 2190314 的真实 75 命中。新工厂未出明确 pin 前，不能给“全 guard 已满足”的 ACK。
- 新工厂若误用 bs2、错误 constant nullspace、只给主 fine Attach、或仅验 fineRefs 而不核 owner creation baseline，同样阻断下一次发布。
- 上述按类型/comm/layout/history/options/PC/产品/owner 的全清单先静态核完，再由 ROOT 决定新的 finite native attempt。原两次失败、各自已执行范围、原源码/证据均保留；本文没有新增 MPI、native query、prepare 或数学资格。
