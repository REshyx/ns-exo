# 稳定化 metric 的单元身份修复审查

已确定旧实现的 scalar volume key 不能识别单元。当前分支保留原 P1 `G=Σ∇N_a⊗∇N_a`、tau_m/tau_c 公式、物理项和 controlled 容差，改用各 DM 独立的 cellwise P0 tensor 辅助场。**第二次实际 PETSc 小 helper gate 已通过；九个生产弱式回调、生产 Jacobian/存储等价及三步积分仍须新独立 cohort 验证。**旧 `551559f…`、其输出和冻结 campaign 不修改。

## 确定的旧实现问题

原 `ns_exo_overlap_test.cxx` SHA `9761085c96fca198570cab585da2eef75d57bf53fe558f8c2adf0962c84551a8`：`StabPrecomputeMetrics` 1041–1073 按 cell 保存 G 和 `8*detJ`；`StabLookupMetric` 1085–1122 按 `constants[numConstants+2]` 匹配第一个近似相同的 scalar，并以不带 DM/cell 身份的 thread_local lastVol/lastG 缓存。后者可跨 DM 残留，冷查询最坏线扫全部 local cells。`1e-10*max(vol,1)` 还会合并近似、但并非相等的体积。

独立 P1 barycentric 梯度给出以下等体积反例（平移不影响 G）：

| tet | 顶点 | 物理体积 | 正确 G |
| --- | --- | --- | --- |
| A | `(0,0,0),(1,0,0),(0,1,0),(0,0,1)` | 1/6 | `[[2,1,1],[1,2,1],[1,1,2]]` |
| B | `(3,0,0),(5,0,0),(3,.5,0),(3,0,1)` | 1/6 | `[[.5,1,.5],[1,8,2],[.5,2,2]]` |

它们的 PETSc affine reference detJ 均为 1/8，传入旧 lookup 的 scalar 均为 1。先存 A 时 B 会拿到 A 的 G；交换存储顺序改变选择。`dt=.001, nu=.03, u=(1,2,3)` 时正确 tau_c 分别为 `41.66693012000045` 与 `23.809773961483526`。不能因为 transient 的 `4/dt²` 主导 tau_m 就断言 metric 选错没有影响。这是确定性反例，不测量已有患者 PDE 的误差大小。

[解析检查脚本](../verify/check-stab-metric-identity.py) 以 Fraction 精确求解物理 edge-map 的逆与 barycentric 梯度，绑定旧函数/完整源 SHA；覆盖同 DM 冷/热查询、存储顺序、跨 DM 缓存、近似体积碰撞及 10,000-cell 有界最坏扫描。其通过表示反例成立，**不是新 FEM 或大例通过**。结果见 [独立反例记录](../experiments/ddconf/evidence/20261120/stabilization-metric-identity-review.json)。

## 已核实际 PETSc 接口，不作越界猜测

SZ 候选源位于 `/home/share/nsls_chenrl/ns-exo-port-20261119/software/petsc`；运行库继续以 build/launch receipt 的实际 `48cd4c9e…` 身份为准。

- `dtds.c` 692/696 为 function constants 预留 3 槽；2575–2587 分配 n+3；2605–2610 写 n/n+1 的 fieldI/J；2627–2631 的 `PetscDSSetCellParameters` 写 n+2。`febasic.c` 446/845 传入 `fegeom.detJ*2^dim`。所以当前证据**不支持 constants[n+2] 越界**，但这里没有 cell ID 或完整 invJ。
- `plexfem.c` 按当前 cell 的 enclosure/auxiliary section 提取 aux closure；`febasic.c` 455/849 先评估辅助场，再把 NfAux/aOff/a 传入 residual/Jacobian 回调；429/811 要求 primary/aux 的 tabulation 点数一致。
- 官方 `src/snes/tutorials/ex12.c` 694–708 使用 DMClone、coordinate DM、aux FE、DMCreateDS；660–674 用 local Vec 和 `DMSetAuxiliaryVec(dm,NULL,0,0,vec)`。727–739 复制 primary quadrature 并逐 coarse level 设置辅助场。
- `PetscFECreateLagrange` 可显式构造 degree0、9 components；`dspacelagrange.c` 2024 将 order0 的 continuity 设 false。`PetscFECopyQuadrature`（fe.c727–737）同时复制体/面求积。
- `DMClone` 保留 point numbering、PointSF 与坐标；DMCopyDisc（dm.c6464–6469）只复制 fields/DS，不复制 auxiliary Vec。DMSetAuxiliaryVec 自身持有 Vec 引用，attach 后销毁本地句柄安全；新 marker 只是同一 Vec 的额外引用，不回指 fine DM。
- `PetscCheckAbort`（petscerror.h249）在 optimized/debug 均启用，可用于不返回错误码的 void 点回调。缺失/错误辅助场显式报错，不默默换成 isotropic 定义。

上述是实际候选源的只读证据；没有不可变完整编译 inventory 时，不把候选源码本身称为所有动态库编译输入的逐字节证明。

## 当前补丁边界

仓库 source 先前没有其他 `DMSetAuxiliaryVec/DMGetAuxiliaryVec` 使用。新的 `StabPrecomputeMetrics`：

1. 按全局全部非空 cells 的 simplex/tensor family 确定 FE；空 rank 贡献0并继承全局 family，而不是用本地 `DMPlexIsSimplex(empty)==false`。全空、mixed 或未知 family 拒绝。此共识也用于主 `SetupDiscretization`，避免空 coarse rank 构造不同 reference FE。
2. 限定 velocity degree1 的 simplex metric。受审 controlled 本就是 P1；P2 unstabilized 不变，尚未定义的 P2 stabilized metric 显式拒绝，不新增另一种几何公式。
3. 每个 fine/coarse DM 单独 Clone、单个 P0 dim² component field，复制 primary quadrature。按该 DM cell section 的 field offset 填原 `StabComputeMetricCell` 结果，包括 local halo cells；校验 P0 cell/noncell dof、存储大小和有限值，不使用 primary solution global DOF 当 aux offset。
4. 九个稳定化 residual/Jacobian 回调均传递 NfAux/aOff/a 到 `StabUpdateState→StabLookupMetric`。读取当前 cell 的 tensor，不用 x/volume/调用顺序反查，不访问全局 g_app->dm 作为 metric 身份。
5. 已安装的本 DM Vec 只作静态几何下的 setup 幂等性检查；拒绝覆写其他 aux 或已被替换的 metric Vec。未新增 ALE/移动网格支持；坐标、拓扑、分区变化后应在对应新 DM 重建。

本次不改 tau、残差或 Jacobian 代数，也不把粗层/局部 factor 策略混入修复。旧源码下 J/RHS 与 Exo/cache 等价、小 TS 收敛只能证明**原实现下**的相应结论，不能覆盖单元 G 身份正确性。

## 第一次实际小 gate：失败保留

候选 `4225591`（FEM 与 `a1f2bb6` 相同，numerical `e7c5123d…`、binary `06646a69…`）的新旧 probe 已真实编译。main `2185461` 的 P1/P2 均完成六个阶段，每 cell callback 的解析 G 最大误差为0；旧代码真实反例及三项 graceful API 拒绝通过预声明负例检查，drun 原非零255保留。P4 两 tet/空 rank 在进入 callback 前遇到坐标场 collective 错序，child90秒 deadline 后完成 owned cleanup；main 原生 FAILED、7行总体未通过。

源链已独立复核：`plexfem.c` 5295–5297 空 cell rank 提前返回，非空 rank 的5333才懒调用 `DMGetCoordinateField`；`dmfieldds.c` 1189首次构造坐标 FE 需要 communicator 的 cell-type reduction。空 rank 此时已经进入 probe 自身的另一 collective，出现 `MPI_ERR_BUFFER`。后续最小修复是在本次 **stabilized setup 的所有 rank** 先显式 `DMGetCoordinateField`，再 clone/装配，不改 datatype、不跳过空 rank、不改变坐标或 G。没有把其他 unstabilized 空 rank 路径推广为已修复。

fatal `2185462` 单独原生 FAILED，stderr 精确包含缺 P0 辅助场和 `MPI_ABORT ... MPI_COMM_SELF`；controller/launcher来不及写最终 receipt，只有 rank-placement/runtime-affinity 和原生日志。它仅是预期拒绝；final actual-loader metadata 未捕获，保留编译/prelaunch ldd 身份并明确分层，不能伪造 final launch。

[第一次原始结果摘要](../experiments/ddconf/evidence/20261120/stabilization-metric-probe-attempt-001.json) 保留全部失败/通过单元行、两份 native 原字段和 archive index；125个原文件、3,161,661字节已逐文件校验。该候选尚未准入新正式 PDE。后续必须新提交、新干净 SDK/build、新原生 gate，不修改此失败作业或422源。

## 第二次实际小 gate：helper 闭合，生产验证仍待完成

`96649af8…` 的干净新 SDK 强制构建，数值源码 `f623735c2cf65f4f2ef41fa40f12265afd29e04089b8c041fe6ac945d6f374c6`，application binary `923322974d3cf6a69b560334d68a3c0d6e27a1c1feeb2602b6b8a3af1d6e035b`，实际 PETSc `48cd4c9e…` 不变。新 probe `3bb7dc1d…`、冻结旧源 probe `a59c53b5…` 均有真实编译/loader receipt。

主 job `2185501` 在 `cn12078` 原生 SUCCEEDED（exit0/job0），七个子项全部通过其预声明的正/负条件；全部 owned cleanup 完成、source/input before/after 不变。每个新实现 processor-count 都完成六个真实积分阶段，结果如下：

| MPI ranks | 每个 pair 阶段 owned / empty ranks | 每个 cube 阶段 owned / ghosts | primary free DOF | 六阶段最大 G 误差 |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 2 / 0 | 6 / 0 | 24 | 0 |
| 2 | 2 / 0 | 6 / 6 | 24 | 0 |
| 4 | 2 / 2 | 6 / 18 | 24 | 0 |

四个 pair 阶段涵盖顺序、另一 DM 的 DMCopyDisc、CoarseCopyDiscNoBoundary、销毁另一 DM 后返查；两个 cube 阶段涵盖连接 mesh 的 halo 及 determinant1 stretch+反序。np4 的 pair 每阶段实际 callbacks28（两形状各14），cube callbacks336（六形状各56）。callback 含本地 halo 评估，计数不解释为只装配 owned cell，也不从此推断生产残差装配次数或性能。

旧源负对照真实六阶段出现错误 G（最大误差6、failures6），保留 drun 聚合非零255；existing/replaced aux 与 degree2 三项分别输出 API73/73/56，并经过明确 Finalize 路径，保留各自非零255。它们不是 PDE 不收敛。

独立 fatal job `2185503` 在 `cn12165` 原生 FAILED（10001/job1），精确观察缺 auxiliary tensor、`MPI_ABORT ... MPI_COMM_SELF` 和 errorcode73；仍无 final launcher/controller 身份，不补造缺失的 final actual-library 记录。这个预期拒绝与主正例 gate 分开。

[第二次原始结果摘要](../experiments/ddconf/evidence/20261120/stabilization-metric-probe-attempt-002.json) 已不调用 controller verifier 地重读 raw log/launch/native 字段；126个原文件、3,195,803字节、双 probe/application binary 和所有 prepare/submit/raw 记录均逐文件归档校验。第一次失败行与旧 archive/index 保持原样。当前结论只到 helper 的单元身份正确性，不能提前作为生产 J/RHS、真实 BC、三步积分或 P128/P256 PDE 已通过的证据。

## 验证覆盖与后续生产门槛

`verify/stab-metric-probe.cxx` 直接 include 生产 application 源以调用真实 precompute/lookup；另以完整冻结旧源构建 LEGACY=1 二进制。参考 G 独立来自解析 barycentric 公式，不以生产 helper 的输出充当 expected。

这个 probe 的 f0 是自定义 `MetricProbePoint`，不等于九个生产稳定化回调的数值验证，也没有实际 inlet/outlet BC 约束；静态贯通审查和后续生产 Jacobian/BC/TS gate 必须另闭合。

- 两个等体积异形 tet；两个同时存活 DM、交换形状和 cell 顺序、销毁另一个 DM 后重查。两 tet/P4 必须实际含空 rank。
- 连接的六个 Freudenthal tet 及 determinant1 的 stretched cube；P2/P4 distribution + overlap1 必须实际覆盖 ghosts。校验每 cell 回调 G、global owned count、primary free DOF 不变、aux chart/PointSF 与每 cell9/noncell0 dof。
- 分别覆盖 DMCopyDisc 和 CoarseCopyDiscNoBoundary；每 DM 自建辅助向量，不能复制 fine 的 tensor。
- 缺 aux、预存错误 aux、安装后替换、degree2 stabilized 等负对照明确拒绝。旧实际二进制必须在解析相同的等体积 fixture 失败，保留其原日志/非零退出。
- 新受审 binary 上跑 stabilized 生产 Jacobian 方向差分（已有 `-check_jacobian_direction`）、必要三出口/原真残差门槛；再做 Exo/cache 的几何/BC、冻结 J/RHS 和原 target，最后六组真实 controlled 三步。新的 source/numerical/binary pins 及 TS protocol 由主审显式准入，不能沿用551名义。

编译和门槛均在新独立 SDK 进行；上述两次小 probe 前已给主审完整 import、实际 CLI dry-run、源码/可执行文件/依赖身份与小 allocation preview。尚未执行本修复的生产 PDE/TS 或大型作业，37M prepare/reader 仍只提供几何输入证据。

`experiments/ddconf/numerics/stab_metric_probe_gate.py` 仅提供编译、计划和 allocation 内执行，不带提交功能。主 gate 预览为1节点4rank、2048MiB/rank、900秒，含新 P1/P2/P4 正例、旧代码精确 metric 失败及 existing/replaced/degree2 三个可返回的 API 拒绝；API 错误由 probe 记录并经过 Finalize，原非零退出保留。缺 aux 的 void callback `PetscCheckAbort` 单独用1rank/180秒原生 job，严格匹配本错误与 MPI_Abort，不能把任意 startup 非零当成功。该独立 job 可能使 controller 来不及写终态 receipt，必须保存原始 command/log/rank proof，再与实际 scheduler 终态单独核对，不能仅凭 marker 或计划判作已通过。
