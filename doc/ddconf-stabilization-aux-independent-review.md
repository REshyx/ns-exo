# 单元度量 P0 辅助场：独立第二审查

本审查固定候选 commit `a1f2bb6166d954a917270b71057dcc05d4340ccb`（`codex/ddconf-stabilization-review`），FEM SHA256 为 `68e22da1ef455c6891a9b7919e6628223f44ec595cb6634301a8d86a3fd51bea`。只读实现 agent 的 `public-smoke` checkout 和深圳超算实际 PETSc 源码，没有修改其工作区、冻结工具或运行中的 campaign，没有提交远程数值作业。结论为**未发现阻断源码问题，可以进入独立小计算验证**；实际 callback、ghost、空 rank、逐层粗网格和 PDE 验证仍须分别提供证据，不能用本审查替代。

## 为什么需要改变传值方式

旧 `StabLookupMetric` 按单元体积查找张量，并缓存 `lastVol/lastG`。等体积四面体可以有不同的形状和方向，因此体积不能唯一确定 `G`；缓存还没有 DM 身份。旧代数真残差门槛说明求解与实际装配矩阵一致，不能证明该矩阵使用了正确单元的度量。新路线保持原 `StabComputeMetricCell` 及稳定化公式，改变的是 PETSc 回调取得当前单元张量的方式。

PETSc 的 `constants[n+2]` 有合法分配和写入：`dtds.c:692,2582,2627–2631`，`febasic.c:446,845`。它传入的是单元尺度，不能把这次问题描述为已证实越界，也不能把该槽解释为 cell ID。

## 生命周期、拓扑与 section

- `DMClone_Plex`（`plexcreate.c:5974–5987`）引用同一 Plex 拓扑，`DMClone`（`dm.c:124–212`）共享 PointSF、保留本层坐标，且不复制主场 fields/DS/section。显式设置本层 coordinate DM 与 PETSc 官方 `ex12.c:694–708` 的辅助场构造方式一致。
- 新辅助离散化只有一个 `dim²` 分量的 P0 场。单元 dof 检查、`localSize == dim² * localCells` 和逐 cell section offset 检查共同约束存储布局，不能借用主 velocity/pressure 的 offset。cell 存值包含本地 ghost cells，由本层实际坐标计算，不依赖主场全局列编号或 coarse/fine 编号相等。
- `DMSetAuxiliaryVec`（`dm.c:9357–9372`）持有 Vec 引用，Vec 自己通过 `VecSetDM`（`dm.c:313–319`）持有辅助 DM。attach 后销毁调用者的 Vec/FE/auxDM 引用是安全的。marker 再持有一份 Vec 引用，用于检查重入或被替换；这不会让辅助 DM 指回主 DM。官方 `ex12.c:660–674` 也在 attach 后销毁调用者的 local Vec。
- 本路线仍是静态网格的预计算；坐标在安装张量后变化时需要重新生成张量，不应新增 ALE 支持的表述。

## 回调如何取得正确单元

`DMPlexGetCellFields`（`plexfem.c:3820–3883`）从辅助 Vec 取自己的 DM/section，按 enclosure 对应读取当前 cell closure。克隆拥有相同 chart 和 point 编号，映射为 identity。`DMGetEnclosureRelation/Point` 的实际实现见 `plexsubmesh.c:5308–5412`。这与按体积推断 cell 是两种不同的数据路径。

`PetscFECopyQuadrature`（`fe.c:727–737`）复制体及面求积；主 pressure FE 本来已从 velocity FE 复制求积。`febasic.c:422–429,454–458` 读取辅助 DS 的 component offsets 和 tabulation，再将 `NfAux/aOff/a` 传入 residual；Jacobian 对应 `804–811,848–867`。这些 aux offsets 与主场的 `uOff/uOff_x` 独立。

已逐个检查三项 residual（momentum、continuity、grad-div）与六项 Jacobian（`g2_uu/g3_uu/g3_up/g2_pu/g3_pu/g3_pp`）：每项都向 `StabUpdateState` 传递这三个辅助参数。缺辅助场、错误 field 数量/offset、非有限值须显式失败，不保留 isotropic 或 volume fallback。

自然出口的辅助场不是从 face 自身的 P0 dof 读取。`plexfem.c:5051–5070` 先取得 face 的 support cell，再读取对应辅助 cell closure，因此 cell-only P0 布局与该边界积分路径兼容；实际边界/Jacobian 仍须由小 PDE gate 验证。

## 多层与已发现的空 rank 边界

`DMCopyDisc`（`dm.c:6464–6469`）只调用 `DMCopyFields/DMCopyDS`。`PetscDSCopy`（`dtds.c:3902–3934`）复制离散化、方程、常量和边界；两者不复制辅助 Vec。`DMCopyAuxiliaryVec` 是另一个独立 API。故正常粗层复制和 `CoarseCopyDiscNoBoundary` 后都必须单独安装粗层张量，不能依赖 fine 的辅助 Vec 或静态缓存。实现已在逐层复制后调用本层预计算。

独立源核发现 `DMPlexIsSimplex`（`plex.c:50–64`）对空 local cell stratum 返回 false。这会使高并行粗网格的空 rank 建立错误 reference FE 或被新检查拒绝。实现 agent 已将主 FE 与辅助场的判断改成全局一致的 `MeshIsSimplexCollective`：逐本地 cell 核实际类型，空 rank 贡献零，拒绝全空、未知和混合 cell family。实际空 rank probe 是该修复所需的独立运行证据。

## 审查证据与剩余门槛

配套 [compact 审查 JSON](../experiments/ddconf/evidence/20261120/stabilization-aux-independent-review-a1f2bb6.json) 固定新旧源码身份、15 项精确检查、九份实际 PETSc 源文件的 bytes/SHA256、probe 身份和各项审查依据。五个原公式函数逐字节不变；九个回调去掉新增 aux 参数后 body 与旧版本完全一致；`StabUpdateState` 只替换 Lookup 调用。它说明没有顺便更改 tau、动量残差或 Jacobian 公式，不说明新辅助场已经由实际 PETSc 正确积分。

该候选的 `verify/stab-metric-probe.cxx` 直接 include 当前或冻结旧 APP 源，调用真实 `StabPrecomputeMetrics/StabLookupMetric`，在 PETSc cell residual 积分的自定义 `MetricProbePoint` 内比较独立解析 P1 张量。fixture 包含等体积异形 pair、六四面体 cube、次序变化、两个 DM、两条粗层复制路径、ghost section、真正空 rank、主场 DOF 不变及不合法 aux 的负例。**这是 probe 源码审查，尚无实际计算结果**；其自定义 callback 也不能冒充九个生产稳定化回调已实测。它没有真实入口/壁面约束，完整 BC、Jacobian 和 TS gate 仍不可省略。

合入正式数值 cohort 前仍需：实际 PETSc 回调与独立几何张量逐单元相等；ghost 与空 rank；fine/coarse 自有不同 Vec；正常/skip-BC 两种粗层复制；缺 aux 的负例；真实 residual/Jacobian 和三步 TS 原门槛。旧缓存准备与 HDF5 全字节几何证明可以保留，旧数值 source 的代数门槛不能替代新稳定化的数学检查。

本文件行号对应深圳 pinned PETSc 源树 `/home/share/nsls_chenrl/ns-exo-port-20261119/software/petsc`，实际源码身份记录于独立审查 JSON。审查不宣称这些源码已经由本轮重新编译或在 compute node 执行；后续真实 probe 结果应另存，保留旧候选的预期失败证据。

## 实际 attempt 001：P4 未通过

后续只读核查了候选 `42255911ea697fd4618ba7b76c8c456643500c42` 的实际作业 `2185461/2185462`。其 FEM 仍为前述 `68e22…`。完整独立对账见 [实际失败审计](../experiments/ddconf/evidence/20261120/stabilization-aux-422-independent-actual-audit.json)：原始小文件 51 份、457524 bytes，源码/编译输入的实际 SHA 均与 build receipt 相符。

| 实际子项 | 独立核查结果 |
| --- | --- |
| P1/P2 正例 | 各六阶段完整，全部物理 shape 有见证，owned cell 为 2/6，主场 24 DOF，张量最大误差为零；P2 两个 cube 阶段记录 ghost cell 6、callback 168、每 shape 28 次。 |
| P4 正例 | 没有完成任何 phase；在 callback 前出现 `DMFieldCreateDSWithDG:1189` 的 `MPI_ERR_BUFFER`，随后 child 90 秒门槛触发 TERM，记录清理成功。不能把计划中的空 rank、owned 数或 24 DOF 当作已验收结果。 |
| 冻结旧版对照 | 真实 Lookup 完成六阶段，pair 的度量最大误差为 6，cube 为 2，拉伸 cube 为 6，保留原生 drun 聚合非零。 |
| 三项 API 负例 | existing/replaced aux 精确拒绝码 73，非 P1 精确拒绝码 56；原日志有相应 PETSc 错误与 `api_exit`，不是任意启动失败。 |
| 缺 aux fatal | 原日志有精确缺场消息、`StabLookupMetric` 栈和 `MPI_ABORT … errorcode 73`；原生作业确为 FAILED。但没有 final launch 或顶层 result，只能分开使用 compile 身份与 pre-exec placement/runtime 采样，不能补造 final actual-library 证据。 |

原生 main/fatal 均为 FAILED，完整 gate 为 false。P1/P2 的 final launcher 记录实际 `drun-pmix`、`tcp,sm,self`、正确 probe 路径、rank 数、互异单核绑定及 ldd 解析的 PETSc SHA `48cd4c9e…`。这些局部通过不能覆盖 P4，亦不是九个生产稳定化回调/BC/Jacobian/TS 已通过。

P4 的源码链支持 collective 错序诊断：空 cell rank 在 `plexfem.c:5295–5297` 提前返回，而非空 rank 于 `5333` 才触发坐标场懒创建；`dmcoordinates.c:853` 进入 `dmfieldds.c:1189` 的单整数 `MIN` collective 时，空 rank 已到 probe 的九整数 `SUM`。该解释需要新 attempt 验证，不能仅凭源码把新版本判为实际通过。

## 后续 eager coordinate-field 修复：仅源码通过

候选 `96649af8be69989f41684aa2c0ff38550fab495f` 仅在 FEM 新增五行：在每个 DM 的 collective `StabPrecomputeMetrics` 中、克隆辅助 DM 前统一 `DMGetCoordinateField`，并显式拒绝空 coordinate field。新 FEM SHA 为 `36d297eb717af8a4e3b279fd7ea0b8516c83778dc65a01a1fd0cfc95920f71cf`，独立十五项公式检查仍全部通过；见 [新源码审查](../experiments/ddconf/evidence/20261120/stabilization-aux-96649af-independent-source-followup.json)。

fine 的 `SetupProblem` 和 coarse 链中两种 disc-copy 路径均在所有参与 rank 调用该函数，首次 setup 的统一懒创建早于 cell 积分的空 rank 早退。相同 DM 的重复 setup 已在首次创建后经 marker 一致返回。这里要求各 rank 的 stabilization、degree、层次和 setup 状态一致。此条记录形成时仅有源码结论，尚须 fresh 空 rank/P4 计算确认；实际重跑另见下节，旧静态审查、失败原始记录和新源码身份分开保留。

## 实际 attempt 002：helper 门槛闭合

新隔离 SDK 固定同一 `96649af…`、FEM `36d297…`。独立一次性读取已闭合的原始证据后，实际 helper 主门槛通过：作业 `2185501` 为 SUCCEEDED、原生 exit/jobExit 均为零，七个 child 验收均为 true。独立解析没有复用被审 controller 的 verifier；见 [attempt 002 实际审计](../experiments/ddconf/evidence/20261120/stabilization-aux-966-independent-actual-audit-002.json)。attempt 001 原始失败与审计保持不变。

| 实际并行度 | 四个 pair/逐 DM 阶段 | 两个 cube/overlap 阶段 |
| --- | --- | --- |
| P1 | owned 2、empty rank 0、callback 28、每 shape 14 次 | owned 6、ghost 0、callback 84、每 shape 14 次 |
| P2 | owned 2、empty rank 0、callback 28、每 shape 14 次 | owned 6、ghost 6、callback 168、每 shape 28 次 |
| P4 | owned 2、empty rank 2、callback 28、每 shape 14 次 | owned 6、ghost 18、callback 336、每 shape 56 次 |

上述十八个正例 phase 都记录主场 24 DOF、全部物理 shape 见证及张量最大误差零。两条 disc-copy 路径、两个 DM 与另一个 DM 销毁后的重复访问实际通过。旧版 Lookup 对照仍产生六阶段错误（pair 6、cube 2、拉伸 cube 6）；三项 API 负例精确为 73/73/56，并经过明确 `api_exit`，保留 drun 聚合状态 255。

实际 source、数值源码集合、APP binary、probe binary、编译 receipt 及四项 PETSc 依赖的当前文件 bytes/SHA 均再次匹配。实际身份为 numerical source `f623735c…`、APP `92332297…`、new probe `3bb7dc1d…`，P1/P2/P4 final launcher 均指向 PETSc `48cd4c9e…`，实际 `drun-pmix`/`tcp,sm,self`、互异单核且处于该作业的记录 CPU 池内。完整身份及 47 份原始小文件的路径/hash 保存在 JSON；不以请求值代替观测值。

独立 fatal 作业 `2185503` 在另一节点原生 FAILED；日志精确显示缺 aux、实际 `StabLookupMetric` 栈与 `MPI_ABORT` 73。它仍没有 final launch/actual-library 或顶层 result，所以只作为精确拒绝的 negative observation，compile 和 partial placement/runtime 证据继续分层，不能把缺失字段补成成功。

这里闭合的是实际 `StabPrecomputeMetrics/Lookup` 单元传值、逐 DM 隔离与空 rank/overlap helper 路径。ghost/shape 见证为聚合计数，没有逐 ghost-cell visit ID；自定义 `MetricProbePoint` 也不是九个生产稳定化 weak-form 回调、真实入口/壁面约束、Jacobian 或三步 TS。后续小 PDE 门槛与大规模准入仍须独立完成，不从本表推导扩展性能。
