# E6：同表面、同预算的手工粗网格新生成实验

首轮深圳计算已完成。12 项中有 10 项通过了几何验证，三组点预算得到完整 V/P/E 对照。下文保留最初的实验设计。实测网格数、角度、非嵌套见证和两项未完成原因见[当前结果](ddconf-large-current-results.md)和[逐行数据](../experiments/ddconf/evidence/20261120/e6-vpe-2192088-first-matrix.json)。

日期：2026-11-19。状态：源码核查与下一实现设计；本文件没有生成新血管粗网格、修改后端或提交计算作业。对照阅读的主仓库版本为 `a48e6b977f4dec5a62349817ddec1fcf3e934cdf`；下列行号以本次读取的文件为准。E6 的后续结果必须使用新的生成目录、冻结输入、源码和 run ID。

最先应完成的实验是：冻结一个带完整 BC 标签的 PLC，在相同内点预算下分别放普通体点与中心线点，再对**完全相同的中心线点集**切换内部线段约束。先做 y30/y65 小矩阵，确认生成、同域和转移门槛，再生成患者粗网格。当前患者 `hand` 的新求解结果不能替代这项新生成实验。

## 1. 现有实现能复用什么，不能据此声称什么

| 源码位置 | 本次核查到的行为 | E6 的用法或缺口 |
| --- | --- | --- |
| `geometry/generators/bifurcation.py:11`，`make_mesh` | OCC 融合三根圆柱；按端面几何中心分类边界；每次从几何重新生成 3D 网格 | 可复用几何定义；不能把每次重新剖分后的边界当同一冻结 PLC |
| 同文件 `:31` | embed 时新增原点和靠近三个端面的点，再嵌入三条线；端点退到 cap 内部 | 并未用 `graph.txt` 的全部采样点；off/on 连输入点集也没有固定 |
| 同文件 `:112`，`write_graph` | 另生成每臂 25 段的图，端点到达 cap；图与 Gmsh 嵌入几何是不同离散 | 不能直接把 graph 所有点都称为严格内部 Steiner 点 |
| 同文件 `:144`、`:151` | fine/off/on 分别生成；matched 通过另一组 size 搜索匹配 free-DOF 估计 | matched 仍改变表面、点位置、连接和生成搜索成本，不是加边的因果对照 |
| `experiments/ddconf/numerics/tetgen_driver.cxx:9` | 入口已经可读任意三角 facet、facet marker、点和内部边，不仅能读盒体 | 可以作为一般 PLC 首版后端；当前没有 holes/regions、行为参数合同和阶段计时接口 |
| 同文件 `:35`、`:46`、`:64` | 输入 `edgelist`；固定字串 `pYQzS0O0`；输出点、tet、带 marker 的边界三角形 | 保留旧字串作为已知策略，但必须以后验点集和表面审计决定是否满足严格合同 |
| `numerics/meshes.py:59`、`:88`、`:178` | `boundary`、`quality`、`write_exodus` 由 unit-box 坐标重建 inlet/wall/outlet，writer 固定三个 side sets | 一般血管要新增显式 surface/marker 输入，不能将这些函数原样用于患者 |
| `numerics/meshes.py:115` | coarse-off 使用扰动后的普通盒体内点；points/on 又追加 5 个轴点，只有 on 加 4 条边 | points/on 可作同点加边对照；off/points 不是等内点预算的布点对照 |
| `numerics/meshes.py:141`、`suite.py:211` | 双锥缺边负对照，off 中轴边缺失，on 中恢复 | 保留作为后端回归；普通曲线的边原本就存在，不能单独证明约束发挥作用 |
| `numerics/meshes.py:163`、`suite.py:169` | 按坐标和 marker 审计 facet、同点集、体积和边；核外部 TetGen 文件哈希 | 复用证据结构；增加一般 PLC 拓扑、点 ID、BC 和实际 PETSc DOF 验收 |
| `experiments/ddconf/manifest.json:15`、`:41`；`geometry/catalog.json:19`、`:180` | 打包既有 y30/y65 和患者网格，catalog 保存来源和哈希 | catalog 证明输入身份；没有证明既有患者 hand 的生成过程可重放 |
| `experiments/ddconf/run.py:246`、`:280` | manifest 中非 ras/centerline/parmmg 方法可映射到独立 coarse 文件，走相同三维粗空间路径 | 新方法名可由新 manifest 声明，不应将“3D 中心线布点”命名成保留的 `centerline` 方法；后者是物理 1D 粗空间 |
| `doc/ddconf-report-story.md:205` | 已要求拆开点位置、加边、实际 DOF、质量与累计成本 | 本设计给出其构造合同和最小落地顺序，不新增已完成成果 |

旧 y30/y65 off/on 的表面不一致已由正式数据和独立全 coarse-cell 几何检查确认；旧 y30 off 的 2176 个 fine 点中有 1291 个真实域外点，y65 为 2705 中的 1537。它们适合研究“不同域独立网格及投影”的兼容性，不能解释为只改变了中心线边。已有患者 hand 与 Fine1/medium 的关系也没有同 PLC、同点和同预算的生成合同。

## 2. TetGen 1.6 的精确合同：参数请求与实际输出分开

本次另只读核查了 pinned 外部源：SZ 的 `ddconf-deps-20261119/TetGen-1.6.0`。`tetgen.cxx` SHA256 为 `622d043ed2fb20f3807ce78bc524c5ddc7f12425990cd3eccfcc8f97ddb87bea`，`tetgen.h` 为 `50afcf03c480629284548b6f137caa7fc1839b5fa06657649ced6231f14ef32e`。

- `tetgen.cxx:14259` 的 `identifyinputedges` 明确处理不属于任何 facet 的内部浮动线段；`:14684` 在建立表面后插入 `in->edgelist`。因此当前 adapter 的内部边有真实后端路径，不能只按示意图理解。
- `tetgen.cxx:3446` 的 `S0` 设置的是 behavior 的 `steinerleft`；mesh 构造函数 `tetgen.h:2335` 将自己的 `steinerleft` 初始化为 `-1`。`tetgen.cxx:29159` 在 `delaunayrefinement` 中才从 behavior 复制预算，主流程 `:36325` 仅在 quality 开启时调用该阶段。不能从字串推断它限制了所有边界恢复和后续处理。
- `tetgen.cxx:3512` 的 `O0` 只把 `opt_max_flip_level` 设为 0。`tetgen.h:793` 的优化方案、`:795` 的 3 次优化迭代、`:824` 的 7 次 smoothing 默认值没有因此全部清零。
- 主流程 `tetgen.cxx:36337` 仍有满足条件即执行的 smoothing，`:36353` 对 PLC 仍调用 `improve_mesh`。完整函数 `:31528`–`:31686` 没有因 flip level 为 0 而早退；`:31607` 设置初始 flip level 为 1，`:31614` 可执行 flips，`:31631` 仍按迭代预算调用 `repair_badqual_tets(true,true,true)`。

准确表述是：**当前 E1 小 fixture 已实际通过同点集、固定 facet/marker 和缺边恢复审计；`pYQzS0O0` 本身不足以证明任意 PLC 上没有额外点或没有优化阶段。** 本设计不否定 E1 已验收结果，也不改 frozen cohort；后续不要把一个库开关当作几何可剖分性的保证。

[TetGen 官方手册](https://www.wias-berlin.de/software/tetgen/1.5/doc/manual/manual005.html)说明 `Y` 请求保留表面，`q` 为质量加密、可插入点；固定表面的请求不等于所有质量要求都能达成。这里的具体行为以已哈希的 1.6 源和输出审计为准。质量评估也不能只用 radius-edge ratio，因为它不能充分识别 sliver；参见[官方质量说明](https://www.wias-berlin.de/software/tetgen/switches.q.html)。

首版采用两个分开的策略身份：

| 策略 | 输入与验收合同 | 可回答的问题 |
| --- | --- | --- |
| `fixed-input-observed` | 相同 frozen PLC、相同后端/参数，不启用 q/a/尺寸场；所有预置点必须一一使用、坐标不移动、无额外点；表面三角形和 marker 完全一致；不宣称库内部未做 flips/扫描/优化尝试 | 固定输入预算下布点或加边的完整生成流程效果；不合格即记录失败 |
| `quality-capped`，待实现 | 显式固定 q、优化/平滑配置、最大额外点预算和时限；保存实际新增、删除、移动点、约束线细分及所有质量分布 | 在同一生成政策下的实用质量/成本折衷；输出 DOF 不同时不是纯同预算消融 |

如果以后研究“完全跳过 post optimizer”，应提供有计数证明的独立后端路径或受审补丁，并生成新的 dependency receipt。仅把 `O0` 改写为另一个未经测试的字串不能完成该合同。必要的约束恢复与 Delaunay 连通性调整也应与可选质量后处理分项说明。

`fixed-input-observed` 通过实测后可以称“输出没有额外 Steiner 点”；预先放入的中心线内部顶点属于几何意义的 Steiner 点，与后端为恢复/质量自动增加的点分别计数。若后端需要额外点才能完成某 PLC，严格策略允许失败，不得偷偷进入 quality 策略后继续沿用同一实验身份。

## 3. 三组构造与两个不同的因果问题

固定 surface 顶点/有向三角形/marker 及其哈希为 S，固定普通背景内点集 B，实验内点预算为 K。用同一个输入编号规则：surface、B、实验点；输入顺序也属于 recipe。所有内点必须严格在域内，不属于 essential 边界。建议方法名分别为 `e6-volume`、`e6-cl-points`、`e6-cl-edges`，均生成三维 TET4 粗网格。

| 组别 | 内点 | 内部线段 | 严格比较 |
| --- | --- | --- | --- |
| V | B + K 个普通体采样点 | 无 | V 对 P：点位置的总效果，内点数相同 |
| P | B + K 个中心线采样点 | 无 | P 对 E：相同坐标、编号、预算，只开关线段 |
| E | 与 P **逐点相同** | 连接已验收的相邻中心线采样点 | 输入唯一区别为 segment 列表及其哈希 |

所有组共用同一版本后端、相同数值行为配置、线程数和确定性种子。P/E 的点文件直接复用同一只读文件，不能分别重新采样后仅比较点数。V/P 的 B 也直接复用，避免“中心线组另外多放背景点”。普通体采样使用固定低差异候选或确定性体积采样，并按同一个最小间距规则筛选；不要按求解器表现挑 seed。最低成本的体积候选可按冻结 fine/master 的 tet 体积抽样，在所选 tet 内取均匀重心分布点；仅均匀抽取 fine 顶点会继承 fine 的尺寸场偏置，不能称均匀体采样。全部失败、拒收、重采样和尝试时间保留。

中心线预算按预先规定的弧长或半径归一化弧长分配，记录每条拓扑分支获得的点数、最大 `h/r`、junction 去重和 cap 退距。图的 3773 个采样点不等于 3773 条分支；预算不足以满足预先规定的分支覆盖时，记录该预算不可行，不暗中漏掉细支或增加点。患者首轮先算必保 junction/内部端点的最小预算，再选两档 K；不预先承诺 K=128 一定覆盖完整网络。

同一组三次重新求解，是计时重复；改变体点 seed 或中心线相位，是几何重复。两者使用不同字段，不把同一确定性网格生成三遍当成三种几何。

加边会改变质量，质量本身可能是机制的一部分。主结果保留全部通过几何/非退化门槛的配对及其质量分布，不按求解结果删除 sliver 较多的一方。若另做“相近质量”子组，要预先规定分档并报告被排除比例；它只能作为机制补充，不能替代完整处理效果。

## 4. 怎样低成本得到真正同表面的 fine/coarse

必须区分“相同物理分片平面表面”与“相同表面三角形编号”。E6 三种 coarse 应使用完全相同的 S；fine 可以对 S 的每个平面三角形作可追溯细分，只要坐标仍在原 facet 上、保留父 facet/marker 和入口场的 P1 关系，物理域仍相同。不能因为 fine/coarse 的三角形哈希不同就认定域不同，也不能因为都来自同一个 CAD 就认定物理域相同。

### 路线 A：先复用小例现有 fine 的全部表面，验证生成与同域门槛

按 Exodus `(elem,side)` 和 TET4 face 顺序提取 y30/y65 的带标签三角形，冻结这份 PLC；丢弃 fine 内点，只给 TetGen 新的 B、V/P 点和 E 的内部线段。fine 原文件不变。对于小例，这比重新做 CAD/表面简化更便宜，而且保留 fine 的全部入口节点和场值。

本次在本机只读解析现有文件得到下表。另重建全部 tet-face incidence，已确认面邻接数为 1/2、side sets 恰好一次覆盖全部 exterior faces、surface 每条边恰有两个面；两文件 SHA256 与 catalog 一致（y30 `53db875f...`，y65 `4af69be5...`）。这仍未检查几何自交。DOF 推导采用当前 RC/traction 的 P1 三维速度+压力约束，不能代替 PETSc 实测。

| case | fine 点/tet | 已标记 surface 点/三角形 | inlet∪wall 点 | 无内点时的 coarse free-DOF 下界 |
| --- | --- | --- | ---: | ---: |
| y30 | 2176 / 8477 | 1470 / 2936 | 1424 | 1608 |
| y65 | 2705 / 10825 | 1751 / 3498 | 1705 | 1889 |

这比旧 coarse-on 的 670/892 DOF 大，不能预期直接复现旧粗层成本。路线 A 的用途是尽快获得严格同表面新生成对照、验证“旧投影来自域不一致”的解释；预算下限必须呈现。

患者直接保留 Fine1 的全部细表面会过贵。已有正式 Fine1 的 1,010,795 点、2,646,221 free DOF 在当前 P1/RC 合同下对应 465,653 个 essential 速度顶点；光保留这些点的压力未知量就至少 465,653 DOF，已经大于现有 hand 的 71,611。该推导是预算下界，不是新 coarse 的实测规模。因此不能同时要求“逐个保留 Fine1 表面三角形”和“得到约 7 万 DOF 的粗层”。

### 路线 B：主构造实验共用便宜 PLC，再生成一次共同 fine

先确定适度分辨率 S：小例可新增只生成一次 2D 表面的入口，或冻结一次粗表面；患者可从现有带标签表面提取后做**一次**保 marker、cap 和 rim 的简化。简化不能逐构造组重做，也不能把细小分支删掉再称原网络。已有 hand 可以提供候选表面，但这会定义一个新的公共多面体域，必须审计与原患者表面的差异，并明确标注。

在 S 内另外生成一份独立 master 体网格，再用已有 `red_refine.py`/`tet4_red_refine.cxx` 的父子映射细化生成共同 fine；master 的内点不使用 V/P/E 的实验点集。表面细分共面、同 marker，细网格生成只做一次。三种 coarse 始终从 S 和各自实验点重新 TetGen，绝不把已有患者 hand 文件改名成“新生成”。也不把 fine 从某一个被比较 coarse 直接细化得到，从而只给该组制造嵌套优势。

同表面不要求嵌套。应保存 master/fine 父子关系、三种 coarse 的独立生成关系，并给出 coarse facet 穿过 fine cell 的几何交叠证据；仅“没有 DM parent 指针”不足以证明函数空间不嵌套。

路线 B 内部比较的几何误差对各组共同；外部物理准确性另测 S 到原患者表面的双向距离、体积偏差、逐入口/出口面积和法向偏差、最窄分支和连接性。先冻结这些指标的门槛，再进行求解，不能为让某一组收敛而重新选 S。

## 5. 生成之前的域、线段和 BC 准入

**PLC。** 坐标有限且单位明确为 cm；索引合法；无零面积/重复 facet；无未配对边、非流形边或自交；每个 exterior face 恰好一个 marker。以有向三角形法向和包围体积校验朝向。不要用 `-c` 保留凸包来掩盖缺口，这会改变凹血管域。首版只接受一个闭合流体域；孔洞、多 region 不在当前 adapter 的输入合同内，遇到就拒收而不是猜测。

**点。** 对所有 B/V/P 点做原坐标严格包含测试，同时计算到表面的距离；内部点不得以 NEAREST 投影后再称“在域内”。单位/坐标容差相对冻结包围盒尺度记录；点与点、点与表面的间距阈值在采样前固定。graph 的 cap 端点先按明确退距规则变成内部点；去重后必须重新补齐 K，P/E 共用最后的同一表。

**线段。** 两端在域内不保证整段在域内，尤其弯曲患者分支的直线弦会穿壁。用 segment–surface 相交测试和分段严格包含见证检查整段；检查非邻接线段相交、重叠和近交。真实 junction 合并为一个输入顶点；若线上存在其他输入点，先显式拆成相邻子段，P/E 两组仍使用同一点表。不得默许新增交点后继续声称点集相同。

**BC。** 从已有 side set 的 ID/name/role 映射导出标签，而不是按最近端面重新猜患者 outlet。保留 `boundary.json`、所有波形和 `outlets.csv` 的完整 closure、顺序、单位、时间、RC 参数哈希。患者当前 inlet ID 为 64–67、wall 为 63，outlet 绑定应由 CSV 完整核查，不能套用盒体的 11/21/101。

`input_audit.py:197` 的 `boundary_config`、`:221` 的 `bindings` 和 `:282` 的 `coverage` 可复用元数据、字段名、完整入口节点与有限值审计。`coverage` 当前检查源坐标精确匹配；对新增 cap 细分点，必须另有逐父三角形 P1 prolongation 证据，不能把“精确匹配失败”改为宽松最近点后声称通过。`red_refine.py:200` 的原始入口保护和细化 receipts 可复用；新增目标对自己的 BC 源审计仍不替代与父入口的场一致性。

这些所谓 normal 字段可能已经含抛物线幅值，并非单位法向；不得自动归一化。y30/y65 用原解析 profile；患者 cap 尽量保留原节点，新增点按带 marker 的父 cap 三角形插值。保护所有真实入口原始有限值，绝不将入口 NaN 修成 0。域外无关字段若采用现有 runtime-zero 语义，要显式记录后再做插值；不能让未声明的 NaN 传播改变入口。每个入口比较离散流量、profile 插值误差和波形，而不是只看字符串标签相同。

## 6. 后验验收和必须保存的指标

1. **生成身份：** 源 PLC、点表、线段、采样 recipe、种子、后端和依赖、完整 behavior/开关、编译器和单位哈希；输入与输出前后未变。稳定 input-ID→output-ID 映射必须一对一；仅 13 位 round 后构造 dict 会隐藏近重复碰撞，需碰撞拒收并保存最大坐标误差。
2. **严格几何：** 所有输入点已使用、无新点/丢点/移动点；所有规定 facet 和 marker 完全保留；外部面与 tet incidence 重建结果一致，内部面恰有两个邻接；体积与 PLC 包围体积相符；TET4 非退化，按统一朝向规范化后正体积。尺度相关容差替代盒体专用的绝对 `1e-14`。
3. **边：** 统计输入段、原本已有段、由约束新恢复段、直接 mesh-edge 保留率和几何 segment 覆盖率。严格无新点、且预先拆好线段的 E 组要求每个相邻段对应 mesh edge。允许 q 细分时应验证共线、有序且覆盖整段的边链；“端点之间没有一条直连边”不自动等于 PLC 约束失败。
4. **规模：** surface/背景/实验/后端新增点分别计数，tet 数、真实 P1 constrained/unconstrained DOF、矩阵 nnz、粗因子内存。当前 RC 下可预检 `Nc = 4*Nvertex - 3*|inlet∪wall|`，同点 P/E 应相等；最终以 PETSc global section/实际 coarse 向量为准，不能用 tet 数或 TetGen 的目标 h 当 coarse DOF。BC 边缘顶点取集合并集，不能重复减约束。
5. **质量：** min 和分位数的体积、mean-ratio、radius-edge ratio、最小/最大二面角、极短边与高度；sliver 比例、最差单元位置和距中心线/分叉的关系。现 `quality` 的最小/平均 mean-ratio 和体积只是起点。相同点/DOF 不意味着相同质量，也不意味着 ILU/RAP 同样便宜。
6. **域与传递：** coarse/fine 表面相同或可追溯共面细分；双向域覆盖。公共并行转移保存原始坐标，报告 remote queries/repaired、最终 unresolved、最终 snapped 数和最大位移、负重心权。严格同域组期望最终 unresolved=0、位移在预定舍入容差内；NEAREST 返回全命中不是覆盖证明。保留串行和跨分区常数/仿射再现、BC 空行和独立 CSR 审计。
7. **生成成本：** surface 准备、体/轴点采样、合法性检查、TetGen、导出和审计分别记 wall time、peak RSS；TetGen 内核窗口与进程/JSON I/O 分开。共同 S/fine 的一次性成本单列。失败和预算搜索重试计入实际构造成本；人工选择 cap/采样规则的步骤和工时另列，不能藏进“手工”二字。
8. **求解与机制：** 同一 fine layout、ASM 子域、物理参数、J/RHS 或相同新快照、ILU/restart/容差和周期；真残差、失败原因、迭代、setup/P/粗算子及因子/solve 分项，累计到达目标的成本。生成成本与在线建层成本分开，复用 K 个系统后报告累计交叉点。RAS 不收敛时保留失效区间，不能用其截断时间算加速比。

现有 `ns_exo_overlap_test.cxx:1462`、`:1472`、`:4436`、`:4613` 已有 snapshot/replay 和共同 RAS 误差分解入口，`BENCH coarse_error` 可分轴向/横向/压力误差。正式 E6 要把快照与参考向量纳入公共 manifest 的输入 closure；不能从遗弃 work* 借状态。误差削减是作用机制，完整周期和生成后累计达标时间是实际效果，两者都报告。

## 7. 最小实现接口与执行顺序

下面的文件/子命令是**待新增接口设计，不是当前可执行命令**。首个实现分支建议 `codex/ddconf-e6-plc`，先做 Python 一般化和严格后验；不要求先改求解器。

| 待新增/扩展接口 | 最小职责 |
| --- | --- |
| `experiments/ddconf/construct.py inspect-plc` | 从 Exodus side sets 提取并冻结 S、label map、BC closure；预算下界、闭合/自交/域审计；输出只读 planning receipt |
| 同文件 `sample` / `generate` | 读取单一 recipe；生成 B/V/P 同预算点表和显式 E；用当前 pinned adapter；逐项审计，输出三份新 coarse.e、独立 receipts 和一般质量表；拒绝覆盖 |
| `numerics/meshes.py` 的一般 helper | 新增显式 `surface_faces/side_sets/nodal_fields` 的 boundary/quality/writer 路径；保留旧盒体函数和 E1 回归，不把坐标分类函数改成隐式猜标签 |
| `tetgen_driver.cxx` 后续版本化入口 | 继续兼容旧输入；增加 policy/实际 behavior 输出、稳定点映射及核阶段计时。quality 策略另做允许开关白名单、anchor/Steiner 上限和后验；完全跳过 optimizer 需单独验证，不能只包装 O0 |
| `construct.py admit` + 新 manifest/catalog | 仅将几何/BC/点集/边/DOF 验收完成的产物加入新 `coarse_meshes`；保存 PLC/recipe/construction receipt closure，生成后再冻结源码/求解器 cohort |
| 新 `matrix-e6.json` | 固定新 case 和 V/P/E 三种 3D coarse 方法；共同 RAS 控制；不借用旧 `coarse-off/on` 名字掩盖输入差别 |

构造 receipt 至少区分 `generation_passed`、`fe_admission_passed` 和 `solve_passed`。生成成功时实际 free DOF 仍可为 null；先经公共 `phase=mesh`、相同 P1/BC 配置获得 PETSc global coarse DOF，再准入正式预算组。`ns_exo_overlap_test.cxx:4843` 的 `BenchMeshSignature` 使用 coarse global vector 尺寸，`:4957` 的 mesh 阶段先报告它而跳过 P/粗因子，适合这一步；它不能验收 transfer 或完整线性求解。随后单独 `setup`/转移检查，再冻结正式线性输入，不能用一个笼统 passed 混淆三个门槛。

最小顺序：

1. **一般 writer 和 marker 回归。** 先让 unit-box 通过新显式标签路径，并加多 outlet、缺 marker、乱序 point-ID、相交/域外 segment 的拒收样例；继续跑现缺边负对照。一般路径的输出经 Exodus 重读确认 `(elem,side)→facet marker`，不能只审 TetGen JSON 后直接信 writer。
2. **一个 y30 pilot。** 路线 A 固定现 fine 表面，K=32 个实验点、B 先取空；V/P/E 三份新生成，当前固定后端策略，不启用 q。若某组无法满足严格输出合同，记录失败，不自动加背景点；随后预先新增共同 B=固定普通体 scaffold，作为另一个 recipe 重做三组。先用小串行和 4-rank 同域转移门槛，再对同一冻结线性系统求解。
3. **最小正式小矩阵。** y30/y65 × K=32/64 × V/P/E，共 12 个新 coarse；只有同一对的 PLC/B/点预算和策略严格匹配。构造稳定后，同输入各做至少三次有效计时；普通点 seed 稳健性作为后续几何重复，避免一开始组合爆炸。两种角度还不能代表所有曲率/偏心反例。
4. **一个患者新生成 pilot。** 路线 B 先冻适中 surface 和共同 fine，通过 BC/域误差门槛；按分支最小覆盖预算选一档 K，再做 V/P/E。实际 coarse DOF 和生成峰值到齐后才扩大预算/并行。完整网络仍要 4 个入口、56 个出口和原拓扑；局部裁剪可作开发反例，但不能称完整网络成果。
5. **后续 quality-capped。** 只对已理解的失败/质量案例扩展；预先规定两档 q/Steiner 上限、DOF 允许偏差（例如事先选定的 ±2%）及最大尝试次数。不同输出预算的记录独立分组；预算匹配搜索全部成本保留，不能按最终 solver 胜负挑一组。

若要因果解释 P/E 的“边”作用，最有价值的机制图是同点图、改变的 tet/edge、质量分布、一次共同 RAS 后的 coarse correction，以及累计成本曲线。直接上患者十几种 q/h/seed/线段密度组合既昂贵也难解释。

## 8. 必须保留的反例和预期效果

| 反例 | 容易出现的失败 | 该怎样解释 |
| --- | --- | --- |
| 直管，普通点网格本来就含所需轴边 | 开关边后连接/求解几乎不变 | 有效零效应；不能据边保留率 100% 宣称约束带来收益 |
| 弯管/偏心宽腔 | graph 两端在域内但弦穿壁；轴点不能覆盖横向结构 | 前者构造拒收；后者可能需要普通体点/完整三维粗空间 |
| 狭窄或靠壁中心线，h/r 太大 | 约束跨越细颈、局部短边/sliver、质量或因子成本恶化 | 保留失败和分支位置；不能偷偷投影中心线或只删差单元 |
| 中心线过密或多条近交 | 输入去重、极小特征、额外 Steiner、超时 | 严格策略失败；质量策略单独报告新增 DOF/成本 |
| 复制 graph 的 cap 端点、cm/mm 混用 | “内点”变边界点/域外点，改变约束 DOF 或整个域定位失败 | 准入拒收；不靠大容差或 NEAREST 修饰成通过 |
| 保留所有患者细表面却要求很小 coarse DOF | surface 压力 DOF 已超预算 | 是预算矛盾；应使用共同粗 PLC 与新 fine，或诚实报告较大粗层 |
| q 只让一组自动补点/移点，或分别 Gmsh 重新剖面 | 质量/DOF/几何同时变化 | 属于不同生成政策/网格的比较，不能当同点加边消融 |
| 剥离 outlet marker、丢 cap、仅比较总体积 | 不同边界值问题仍可能总体积相近 | BC/PLC 失败；不能进入求解性能表 |

可检验的预期是：细长分支、轴向低频误差明显时，中心线布点可能以较少内部点定义有效粗校正；内部边可能提高这种先验在连通性中的保持，也可能因质量恶化得不偿失。普通体点在宽腔/横向结构中可能更好。同点 P/E 即使 DOF 完全相等，也不保证因子成本和收敛相同。最终输出应是一张适用范围和成本交叉点图，而不是预设中心线约束必胜。

深圳作业 2192519 已完成两种 Y 分叉、两档内点数和三种点边策略的全部 12 项。四组 P/E 同点网格连接相同，中心线布点对最差单元的影响随几何和点数而变。两次运行均完成的 10 项生成了字节相同的粗网格。患者已有手工粗网格的 PDE 结果、此处新生成网格的几何质量以及相应 FE 试验各有独立输入记录。[完整几何结果与反例](ddconf-large-current-results.md#中心线-steiner-点与约束边)
