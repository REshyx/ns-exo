# 汇报主线与下一轮实验：几何约束的独立三维粗空间

2026-11-20 更新。报告从手工粗网格的实物和构造方法讲起，接着检验非嵌套传递、深圳超算上的收敛与扩展，最后比较不同光滑器与粗空间的成本。[英文报告与中文讲者备注](ddconf-nonnested-coarse-spaces.pptx)

- **患者手工粗网格。** 逐个核对全部 156,679 个粗四面体后，全部 3,773 个内部顶点都与中心线点一一对应，3,772 条中心线段全部是直接网格边。小分叉的点/边对照可以进一步区分布点和显式边约束各自的作用。[患者图与网格的完整对应](../experiments/ddconf/evidence/20261120/patient-3d-centerline-embedding.json) [同表面与同预算的 12 组构造](../experiments/ddconf/evidence/20261120/e6-vpe-2192519-complete-matrix.json)
- **正式大算例。** 37,563,960 个四面体、23,151,328 个自由度。在 128 和 256 个进程上，手工三维与物理一维中心线分别用 15、48 次迭代达到冻结系统的真残差目标，单层 RAS 均在 600 次后仍超标。P256 的两种粗方法分别用 137、387 次 Krylov 迭代完成三步 BDF2。[规模、时间与原始作业](ddconf-large-current-results.md)
- **工作量和扩展性。** 基线手工三维在 P128/P256 均接受三步，各用 14 次 Newton、135/137 次 Krylov。完整 TSSolve 为 8428.48/2869.56 s，每个布局各一次。首步包含首次 Jacobian 装配，三个物理步的时间比分别为 3.19、2.09、2.12。早期首次装配超时、不同方法的粗层构造与全部冻结重复计时均随同报告。[跨布局逐步配对](ddconf-baseline-hand-bdf2-cross-p.md) [冻结求解和失败原件](ddconf-large-current-results.md)
- **不同版本的数据用途。** 大规模正式基线固定为 4c/f623/923，采用按单元保存的 P0 稳定化张量。较早 `ns-exo` 小规模实验展示构造和传递细节，并保留其实际软件版本。新 RC 结构预分配候选 9d1 已通过小生产矩阵对照、六组三步积分和 P1/P2/P4 粗矩阵重建试验。大网格构造和求解分别重跑，结果见[最新大规模记录](ddconf-large-current-results.md)。[稳定化核查](ddconf-f623-protocol-independent-review.md)、[六组原始残差复核](../experiments/ddconf/evidence/20261120/root-rc-six-ts-v4-2190606-independent.json)

## 可以先讲清楚的成果

建议以“怎样为复杂血管网络构造便宜、可控、可复用的三维粗空间”开场：给定冻结表面和中心线，把内部点与线段约束交给约束四面体生成器，得到独立于细网格的粗网格；随后解决非嵌套传递和并行实现，再检验真实几何与深圳超算上的代价。光滑器、加乘性和中心线先验的适用区间放在后半段，解释收益从哪里来、什么时候值得付建层成本。

在早期独立的小规模对照中，两平台稳态制造解、受约束四面体构造和 P1/TET4 跨分区传递通过各自检查。y30 同一软件版本的重复运行中，RAS 用 23 次迭代，四种粗校正方案用 4/4/8/4 次，但这些算例的完整 KSPSolve 和阶段总耗时中位数均未优于 RAS。当前乘性周期比 RAS 多一次局部求解。[S1、S8、S9]

患者中心线图有 4 个入口、56 个出口、58 个三度节点。新细网格的点数和四面体数分别为 Liu 等论文表 1 最大输入的约 4.80 倍和 4.67 倍。沿二度节点压缩出的 117 条分支，其弧长/弦长中位数为 1.155，最大值为 2.517。Liu 工作报告到 1024 个子域，本次正式大规模 PDE 对照使用 128 和 256 个 MPI 进程。[患者形态实测](../experiments/ddconf/evidence/20261120/patient-centerline-morphology-szcs.json) [Liu 等作者稿 §4.2](https://www.fst.um.edu.mo/personal/wp-content/uploads/2022/11/liusiam_2022.pdf)

**v3 的定位是首轮正式 pilot。** wrap centroid `NONE` partial-hit 映射缺陷已独立修复为
`REMOVE`，实际 PETSc 探针和 v5 E2 回归通过。原 cohort 不热改，原残差与性能观察保留；
当前小例已采用修正源码的 v6 三次重复，不能混用旧 source 的 RAS 与新 source 的 hand。
v6 同源单 rank MMS 在原门槛下通过；四 rank 的
n5 超时照常保留，原因尚未确定。两节点显式 TCP 通信门槛已通过，不等同于 PDE 扩展性。

## 1. 主张、证据与边界

| 层次 | 现在可以陈述 | 还需要证明 |
| --- | --- | --- |
| 构造 | 真正的 TetGen 1.6 PLC 点/内部线段入口可重放；负对照中缺失轴边由约束恢复，点集不变；表面 facet/marker 与 Exodus 标签已验收 | 患者表面的新受约束粗网格、生成成本、质量和物理几何误差；中心线约束是否提高求解效率 |
| 正确性 | E0 非零压力制造解 n=3→5 的速度 L2 阶约 2.927。E2 同域盒体上的常数、仿射、非仿射粗函数跨 1/2/4 rank 一致。两种 P256 粗方法均通过三步积分的全部 SNES 和 KSP 检查 | 时间离散阶、独立 RC/RCR ODE 响应、复杂几何与更高阶 FE 的传递误差 |
| 算法效果 | y30/y65 小例上粗校正减少迭代。37M 正式 P256 手工三维和一维中心线的完整冻结 KSPSolve 分别为 132.892 s、178.979 s | 相同局部求解次数下的粗空间贡献、重复计时分布及不同粗网格生成方式的收益 |
| 几何 | 患者图的点和边全部嵌入手工粗网格。小例 Y30、32 点的 V/P 第五百分位最小二面角为 1.75°/12.44°。Y65、64 点的极小角单元从 3 个增加到 8 个 | 实际患者几何上的 V/P/E 对照，复杂性指标与求解成本的关系 |
| 规模 | 7,183,990 个顶点、37,563,960 个单元、23,151,328 个自由度，两种粗方法均已在 P128/P256 达到冻结真残差目标。手工三维在两个布局均已完成三步，一维也已完成 P256 三步 | 收齐同版方法的重复与瞬态，研究更多并行度 |

“非嵌套”和“1D 粗空间”已有相关研究。新贡献宜落在具体的几何先验构造、可核查的并行传递、复杂多入口网络和总成本证据上；文献检索完成前不使用“首次”结论。参见 [Liu 等的 1D 两级方法](https://epubs.siam.org/doi/10.1137/22M1496773)与[非嵌套两级血流方法](https://doi.org/10.1002/cnm.3392)。

## 2. 关键 slides 的顺序与证明任务

### Slide 1：先提出手工粗网格，再给出可重放的实现

- **主张**：少量几何先验可以定义一个独立的三维粗空间，粗网格不必由细网格逐层细化/合并得到。这里的“手工”应落实为表面选择、点预算、中心线采样和约束规则，保存输入与参数。
- **必要新图**：同一血管表面上的普通体采样点、中心线 Steiner 点、线段约束、最终粗四面体四联图；附真实 coarse free DOF 与构造时间。
- **对照与反例**：无中心线、仅中心线点、同点集加边约束；另保留同样数量但不在中心线上的内部点。粗网格点数更多或质量更差时，也要保留。
- **预期/失败解释**：先证明能稳定生成、保留约束和边界。若构造失败或产生劣质单元，说明该采样/边约束需要质量与可行性条件；不能直接跳到求解器比较。
- **已得到的图与实测。** 患者全域、分叉四面体截面以及中心线边均取自正式求解读入的同一份网格。历史生成器选项仍缺原件，患者的 V/P/E 重新生成将固定这份粗网格的标记表面并记录实际命令。[实物与截面](ddconf-large-current-results.md#几何规模与分支形态)

### Slide 2：约束边确实改变了四面体化

- **主张**：内部线段约束被后端实际执行，而非只向程序传了一个开关。
- **必要新图**：三角双锥负对照的无约束/有约束剖面，标出缺失→恢复的轴边；并列点数、边保留、体积、最小体积及 mean-ratio 质量分布。
- **对照与反例**：同点集、同表面、同 TetGen 参数。普通曲线的四条边本来就存在，不能单独作为“边约束生效”的证明。
- **预期/失败解释**：E1 已证明操作生效。它没有证明“有边一定更好”；强制非 Delaunay 边也可能损害质量并增加后续优化成本。[S1]

实现说明：中心线样点作为预置内部顶点，属于几何意义的 Steiner 点。当前保留确切
`pYQzS0O0` 参数，但同点集和固定表面由输出坐标/点集、facet/marker 审计保证；
不能只凭 S0/O0 推断任意 PLC 都不会附加点或执行 repair。预置点与质量加密时自动
插入的点须分别记录。已接受 E1 fixture 的同点集对照确实通过，后端一般保证另行研究。

### Slide 3：复杂性先看拓扑，再看局部几何，规模另外列

- **主张**：研究对象已从小分叉走向多入口、多出口完整网络；中心线采样密度与解剖复杂性分开统计。
- **必要新图**：把 degree-2 采样点压缩后的网络图，入口/出口/三度节点分别标色；另给曲率、分叉角、管径比、最小半径、狭窄程度和非平面性分布。原始 3773 点只放采样信息栏。
- **对照与反例**：同一拓扑只提高采样密度，不算更复杂；同一几何只加密网格，只算规模/分辨率提升。控制几何实验先只改变一个指标。
- **预期/失败解释**：可以陈述更丰富的拓扑对象；若某指标增加却迭代不变，说明粗空间可能已捕获相应低频误差，或该指标不是困难来源，不能据此否定全部几何先验。

| 统一口径 | Liu 文中最大患者例 | 当前完整患者输入 |
| --- | --- | --- |
| 入口 / 出口 | 1 / 12 | 4 / 56 |
| terminal（入口+出口） | 13 | 60 |
| 三度 junction 数 | 未从同定义原始图提取 | 58；不直接与“12-branch”标签相除 |
| 中心线采样点 | 文中粗离散信息，与拓扑数不同 | 3773 点、3772 边；不是 3773 个分支 |
| 已有 Fine1 输入点 / 四面体 | 文献最大：1,497,225 / 8,050,242 | Fine1：1,010,795 / 4,695,495 |
| 新 red 输入点 / 四面体 | 与上行文献最大输入对照 | 7,183,990 / 37,563,960，P256 两种粗方法已完成三步积分 |
| 并行计数 | 表中最多 1024 子域 | 新 37M 输入在 P128/P256 均通过构造与两种粗方法的冻结求解。手工三维的三步求解已在两个布局完成 |

论文称该例为 twelve-branch，正文明确给出一入口、十二出口。比较使用同定义的端口数。论文网格数来自表 1，子域数来自表 4–7。当前患者的达标求解使用更大的细网格，已验证的并行范围仍为一至两个 128 核节点。[作者稿 §4.2、表 1、4–7](https://www.fst.um.edu.mo/personal/wp-content/uploads/2022/11/liusiam_2022.pdf) [本次达标求解](ddconf-large-current-results.md)

输入规模与达标求解状态分列：Fine1 目前已读取/装配并出现正式 RAS 失败，不能仅凭规模表写成已成功求解。Liu 的常阻力出口与当前 RC、物理参数、流态、网格、粗空间和迭代设置也不同；当前 startup frozen 的 4 次迭代不能与论文收缩/舒张阶段的平均迭代直接作优劣比较。先完成同定义参数参照实验，再讨论相对方法表现。

### Slide 4：非嵌套传递必须同时正确处理几何、边界与 MPI

- **主张**：独立粗网格需要按物理点找支撑；包含 halo 的本地搜索、远程精确补回、原始全局列号和真实 essential BC 必须一致。
- **必要新图**：fine owned 点→本地 owned/halo 支撑→远程 exact 支撑→真正粗域外点的流程图；旁边给 formal E2 压力行和、物理重心、仿射与跨分区非仿射误差。
- **对照与反例**：本轮新开发负对照显示重复外 rank 行写会污染支撑；只滤 owner rows 仍不能修复漏搜 halo。旧 work* 不进入该图的数据。[S1,S2]
- **预期/失败解释**：同域 P1/TET4 fixture 已闭合：np4 的 512 个压力行和误差≤1.11e-16、重心误差≤2.22e-16；跨分区检查通过。69 个空行均属于速度分量，不能当作压力或几何丢点。
- **边界**：全局粗域外点当前仍可能保留 rank-local nearest 投影，尚未证明这类映射的 partition invariance。不能把同域 E2 的结论延伸到所有输入。

### Slide 5：先给基础数值正确性，再谈快慢

- **主张**：新结果以实际误差、守恒、Jacobian 和真残差验收，避免把成功退出当作数值成功。
- **必要新图**：正式 np4 稳态制造解的 L2 误差随 h 变化，精确通量 1/36 的相对误差；角标标明两种分辨率是 pilot，增加至少一个更细分辨率后再讨论渐近阶。
- **对照与反例**：解析入口直接求值，避免 IDW2 污染；只积分 owned cells，避免 halo 重复统计。压力块常数零模不等于完整 Jacobian/Schur 零模。
- **预期/失败解释**：现 E0 速度误差约 5.614e-4→1.259e-4、流量偏差 0.3086%→0.0400%；稳态方向导数通过。原辅助 nullspace 求解因左预条件残差提前收敛而失败，记录保留；right/unpreconditioned 设置在相同二进制、同容差下新正式运行通过。该结果仍不证明瞬态阶或独立 RC ODE 精度。[S1]

### Slide 6：小例先证明周期有效，成本另外验收

- **主张**：完整粗校正周期稳定减少迭代；两小例尚未建立总时加速证据。
- **版本边界**：wrap 修复后的 v6、显式 `sm,self`、同一独占 allocation 上三次重复，只比较该受控配置。
- **必要新图**：五方法迭代与完整 KSPSolve/准备成本并排，附 local apply 次数及逐次 min/max。
- **对照与反例**：共享细层系统与 ASM，但 coarse-off/on 的表面和 DOF 不同；粗方法当前乘性周期每次两次 local apply，RAS 一次。因此不能把全部下降归因于粗空间或边约束。

正式 y30，4 rank、单节点独占，8477 tetrahedra、4432 free DOF。三次冻结 BDF 启动系统的共同真残差 target=3.41287e-5，十五次全部通过。RAS 实际为单层 local apply；metadata 的 composition 请求值不表示存在粗校正。[S9]

| 方法 | coarse free DOF | 迭代（三次相同） | 完整 KSPSolve 中位数 / s | 已记阶段合计中位数 / s |
| --- | ---: | ---: | ---: | ---: |
| RAS | 0 | 23 | 0.2361 | 1.3112 |
| coarse-off | 786 | 4 | 0.2533 | 1.8985 |
| coarse-on | 670 | 4 | 0.2462 | 1.9161 |
| centerline | 154 | 8 | 0.2583 | 1.3274 |
| ParMMG | 1976 | 4 | 0.3116 | 3.5569 |

阶段合计逐 run 求 setup+系统组装+完整 KSPSolve 后取中位数，未独立测得完整端到端；min/max 与逐次数据随审计保存。固定顺序、同一 allocation 的三次重复不代表跨机器统计稳健性。ParMMG 每次重新生成，未保存 coarse 拓扑 hash，只称同政策 pipeline 重复。父进程 elapsed 含 MPI 启动与证据采集；内部 transfer/factor 窗口不再与完整时间相加。

默认物理 1D Stokes 粗层不叫 RAP；3D Galerkin 窗口才包含 RAP，当前未拆分。纯 ASM 的 block setup 在 monitor 前完成，当前 Shell 内部 ASM 却可能在首次 apply 时才 factor，故旧 monitor 的“迭代区间”不是跨方法统一的纯迭代成本。完整 KSPSolve 窗口覆盖这些工作；E7 须显式处理 setup-on-blocks 和真实 factor 计数。

y65 的十五次新运行也全部达标：RAS/off/on/1D/ParMMG 迭代稳定为 25/4/4/7/4，完整 KSPSolve 中位数为 0.3549/0.4133/0.3848/0.3641/0.4936 s。这是第二个小案例，仍非可扩展性曲线或完整时间积分。[S9]

### Slide 7：把真实几何不一致单独放到图上

- **主张**：同域非嵌套与细粗几何不一致是两个实验问题，必须分别测量。
- **必要新图**：fine/coarse 表面叠加；标出精确包含、全局粗域外点和投影距离 d/r（局部管径或半径归一化），按 inlet/wall/outlet/interior 分组。
- **对照与反例**：独立全 coarse-cell 几何测试确认 y30 coarse-off/on 均有 **1291/2176** fine 点真实域外（tol=1e-8、1e-6 一致）；这里 1291 是分子、2176 是总点数。y65 对应 1537/2705。不能作为同表面点/边约束消融。[S5]
- **预期/失败解释**：真残差达标证明当前代数预条件器可用，不证明几何同域或投影算子跨分区一致。若差异只集中在域外点，应修订几何映射策略/输入关系，不能再归为 E2 halo 漏搜。
- **下一实验**：先从同一个冻结 PLC 重新生成几组 coarse，确保同域；旧输入只保留为“现有独立粗网格+投影”兼容性案例。

### Slide 8　深圳超算上的构造、求解与扩展性

- 左侧画出从 Exodus、流式拓扑核对、5.65 GB 缓存到实际 P128/P256 主程序构造的过程。两个并行度均得到 23,151,328 个自由度。较早的 P128 构造超时保留在时间线上。[两种并行度的构造](../experiments/ddconf/evidence/20261120/large-p128-p256-capacity-consistency-001.json)
- 右侧用同一行展示每种方法的粗自由度、冻结真残差、完整 KSPSolve 和完整 TSSolve。P256 手工 3D 为 71,611、3.99084×10⁻⁵、132.892 s、2869.562 s。一维中心线为 7,665、3.74103×10⁻⁵、178.979 s、4062.122 s。两行均为单次达标观测，各有 4 次 SNES 和 14 次 KSP 求解。[大规模结果表](ddconf-large-current-results.md)
- P128 的两次原超时发生在首次 Jacobian 装配，RAS 的 600 次不收敛有独立真残差记录。达标冻结系统按同版、同方法配对。三步手工三维基线的完整 TSSolve 时间比为 2.94，各布局各一条轨迹。[同一方法的两布局三步求解](ddconf-baseline-hand-bdf2-cross-p.md)
- 同一患者网络均匀细化后网格分辨率提高。Slide 3 的入口、出口、分叉与局部形态指标承担解剖复杂性比较。

### Slide 9：为什么不同 coarse 空间需要不同的 smoother

- **主张**：粗空间应覆盖 local RAS 之后仍难消除的误差；更高的三维表达能力只有在相应误差显著时才值得付费。
- **必要新图**：同一新生成状态和高精度参考解下，RAS 后的轴向速度、横向速度、截面平均压力、截面内压力波动，以及一次 coarse correction 后的变化；用共同的测量图/切片定义所有方法的误差。
- **对照与反例**：直管/温和分叉应让 1D 占优或接近；弯曲、偏心狭窄、非平面汇流作为可能保留横向误差的反例。不能只按哪个案例让 hand 获胜来筛图。
- **预期/失败解释**：如果 RAS 已消除横向误差，3D coarse 没优势很合理；若 3D 表达了相应模态仍无收益，应继续查投影、预算、质量或平滑器耦合，而非仅增加 coarse 点数。

### Slide 10：加性、乘性与相同工作预算

- **主张**：比较完整周期的达标效率，同时用等 local-sweep 对照解释 coarse 的贡献。
- **必要新图**：五种周期的操作图与 residual-vs-local-apply / walltime 曲线；报告 J matvec、restriction/prolongation、local apply、coarse solve、各类 factor 次数。
- **对照与反例**：RAS×2、additive 一 local+coarse、pre+coarse 无 post、当前 pre+coarse+post；固定粗网格、同 J/RHS、同子域、ILU、重启与容差。
- **预期/失败解释**：若 RAS×2 已复现主要迭代下降，则收益不能全归于 coarse；若乘性更少迭代但更多 matvec/coarse apply 时间，应按累计达标成本判断。
- **实现状态**：RAS×2 与关闭 post 的控制目前未实现；不能用 weight=0 或不存在的 flag 假装已有。最小改动设计见第 6 节。

### Slide 11：粗空间光滑器与建层成本要放到长时间积分里

- **主张**：相同单次迭代不代表相同累计成本；transfer、局部分解和 coarse 因子的重建频率可能决定长期结果。
- **必要新图**：新时间积分的累计达标时间、实际 Newton/BDF 系统数、P 构造次数、RAP 次数、local/coarse factor 次数与更新原因；再画 cold-start 与复用两种成本曲线。
- **对照与反例**：3D Galerkin 与物理 1D coarse；同阶 ILU 的 pre/post 共用 factor 与独立 factor；固定 dt/tangent 与发生变化的窗口分开。独立 post 的额外 factor 不能都归因于填充阶。
- **预期/失败解释**：若 1D 借复用粗层而长程更快，这也是方法优势；若 3D 每次重建消耗了迭代收益，应研究可控滞后/复用，再用真残差和物理结果验证，不能先默认复用无害。

### Slide 12：中心线 Steiner 约束的适用区间

- **主张**：在相同表面、相近实际 coarse DOF 和可比单元质量下，某些几何/流态中中心线点或边约束能改善 coarse correction；需要通过 E6 验证。
- **必要新图**：优势/无收益/失败三类案例图，横轴用弯曲、管径比、狭窄或分叉指标，纵轴用总成本与误差削减，标明 coarse 预算、质量和约束边长度。
- **对照与反例**：体采样与中心线采样保持相同内点数；点/边消融严格用同一点集。纳入直管、局部宽腔/强偏心、细小分支过密约束等反例。
- **预期/失败解释**：细长且轴向低频误差主导时中心线先验可能经济；强横向流动时三维空间可能必要。约束造成 sliver、过小尺度或粗层过大时可能更差。最终应给“什么时候用哪种 coarse”的范围，不承诺普适优胜。

## 3. 接下来最小可实现的 E3/E4/E5 矩阵

以下是新实验建议，不是已提交/完成清单。优先完成一条可解释证据链，再扩大参数。

| 组 | 最小范围 | 固定项与分层 | 通过后才能推进 |
| --- | --- | --- | --- |
| E3-A 小例复核 | 当前 y30/y65 五方法各补到至少 3 次有效计时；另建一个同 PLC、同域的可控粗网格案例 | 同细层状态/子域/配置；主结果是完整周期效果；旧 coarse-off/on 不作因果消融 | 真残差、输入身份、计时不重叠；投影保留；再分析中位数和波动 |
| E3-B 真实网络 | medium P16、Fine1 P32：RAS/hand/1D/ParMMG；先 startup frozen，再从新轨迹取收缩/舒张各一状态 | 每个状态共享 J/RHS 与 RC 状态，不能读取旧 work* 快照；当前 controlled 与 robust-ilu3 分成不同 cohort | 每种配置独立验收；失败保留。若改 restart/ILU，全部方法同名新 profile 另跑 |
| E4-A 几何机制 | 同拓扑的直/温和曲率、强曲率/偏心狭窄三组；先 RAS/1D/新 hand | 先控制 topology、Re 与 coarse free-DOF 预算，逐项改变几何；质量/表面误差另报 | 新生成几何和网格审计、物理状态与同域传递通过 |
| E4-B 外部有效性 | 当前完整患者网络一个案例，medium/Fine1 是其分辨率序列 | 使用同一 4/56 terminal 图；单独记录局部几何指标；不把加密算复杂性提升 | 跨时间阶段与各入口/出口 QoI 一致，才讨论完整网络稳健性 |
| E5-A 固定 Fine1 | 先 P32/64/128，随后按收敛和内存决定 256/512；分别 setup、frozen linear、短 transient | 固定网格/物理/coarse 输入；每种方法报告实际 coarse DOF 随 P 是否增长 | P0 与 P 均达标才算效率；核实节点/core/绑定/独占；失败点不入速度平均 |
| E5-B 新大网格 | P128/P256 均已完成手工/一维冻结求解，基线手工三维已在两端完成相同三步 | 固定源码、网格、物理和容差，收集各版独立重复与其余三步轨迹 | 记录冻结解、完整三步、建层、内存及各次失败的位置 |

强扩展用同一实际网格，`S(P)=T(P0)/T(P)`、`E(P)=S(P)/(P/P0)`；按 setup、solve 和明确的端到端口径分别计算。弱扩展另建满足实际 `N_free/P` 近似恒定的系列；固定几何加密与扩大几何域/网络不是同一实验，需标明 h、coarse 预算和拓扑是否变化。

BC 数组当前存在按 rank 复制的内存成本；Fine1 仅该 payload 约 69.84 MB/rank，不能代替全程序内存。报告 rank HWM 最大值和分布，rank HWM 之和不叫同时刻节点峰值，也可能重复共享页。P32 RAS 首个失败记录无 OOM，仍不代表所有方法/规模的内存已充分。[S6]

输入审计给出的 BC payload 为 489,615,520 字节/进程。名义 P1–P1 未约束未知量为 28,735,960，主程序在 P128 和 P256 上实测约束后的自由度均为 23,151,328。P256 三步终态各进程历史峰值的最大值，手工为 2,137,128,960 字节，中心线为 2,123,784,192 字节。[S7、S10]

## 4. MMG / ParMMG “界面锁定”的实际语义与最小审计

源码审查依据是实际使用的 ParMmg 1.5.0 源档（SHA256 `0baec7914e49a26bdbb849ab64dcd92147eff79ac02ef3b2599cb05104901a7a`）及当前 PETSc adaptor/项目 patch。

- `niter=1` 指一次重网格迭代；`libparmmg1.c` 的非末轮分支仍会调用 repartitioning，所以 `niter>1,nobalancing=1` 不能解释成各轮不移动界面。见[参数定义](https://github.com/MmgTools/ParMmg/blob/v1.5.0/src/libparmmg.h)与[迭代流程](https://github.com/MmgTools/ParMmg/blob/v1.5.0/src/libparmmg1.c)。
- `nobalancing=1` 跳过的是末轮输出 graph load balancing，不是一个通用“所有界面实体不变”开关；初始 group 处理和其他阶段也必须纳入观察。见[末轮与非末轮分支](https://github.com/MmgTools/ParMmg/blob/v1.5.0/src/libparmmg1.c)。
- `tag_pmmg.c` 把并行节点、边、面标为 required，支持每轮局部 remesh 中保护这些实体；这与跨轮界面位移、最终 rank ownership、物理外表面是否修改是不同问题。见[并行实体标记](https://github.com/MmgTools/ParMmg/blob/v1.5.0/src/tag_pmmg.c)。
- `no_surf` 控制表面修改，项目通过 PETSc adaptor 传入，与 nobalancing 分开。当前日志写的 `freeze interfaces` 是实现意图，不是输出几何的验收结果。内部 MPI 分区界面和血管壁/入口出口物理边界也要分开统计。

在 Y30 的九项新输出中逐一匹配分区面。一次重网格且关闭末轮再平衡时，P2 的 74 个、P4 的 192 个原界面三角面全部保留相同邻接秩。三轮后，P4 原来的 192 个面均未保留，最终界面有 116 个面。另三项因缺少物理边界标签被拒绝。[输出逐面核对、源码与失败原件](ddconf-parmmg-interface-audit.md)

最小新矩阵：同一 fine 分区与目标尺寸，先比较 `(niter,nobalancing)=(1,1),(1,0),(3,1),(3,0)`，在两个 P 上生成粗层；物理 `no_surf` 固定，之后另作开/关配对。保存适应前后共享接口的坐标、无向边、三角面几何签名和 rank 归属，避免用会重编号的局部 ID 判断是否锁定。分别报告共享界面点/面移动、增删、几何距离、owner 迁移、owned/halo cell 数、coarse DOF、质量、负载均衡和 transfer exact/remote/projected 点数。若锁住界面但 coarse DOF 随 P 增长，应把它解释为扩展性与可粗化程度的权衡。

## 5. 全局粗域外点：下一轮要测一个确定的几何映射

当前 `MeshResolveRemoteSupports` 优先以 bbox 路由请求精确包含；收到 exact 支撑会替换本地候选。真正全局域外的点找不到 exact 回复，保留本地 search 的 nearest 候选并打印 unresolved。这可以定义一个代数预条件器，但本地候选集合随 coarse 分区/halo 变化，因而**可能**引入 partition-dependent 投影。现有同域 formal E2 没有覆盖这一类点；y30/y65 域外已由独立全 cell 检查确认。[S2,S5]

下一轮建议先做小型几何实验，而不是在当前正式 cohort 上更改算法：

1. 固定一对当前不一致的 fine/coarse 输入及其哈希，在 P=1/2/4/8 与至少两种分区上重放同一 coarse nodal 函数。对精确域内点、真实域外点分别按物理坐标比较，保存 projected 坐标/距离/support 的全局身份。
2. 同域固定 PLC 对照应维持零投影和 E2 原始点仿射再现。非同域对照另定义几何映射：例如可证明的全局最近粗表面/单元点，使用确定的全局 tie-break；不能把“第一个本地 nearest”当作全局最优。
3. 给映射明确容差与单位，报告 d/r、受影响边界类型和物理 QoI。若显著域外点不应允许投影，另列拒绝/重建 coarse 的策略；这也可能是更合理的输入合同。
4. 对映射后的算子检查常数、在映射点上的仿射以及跨分区非仿射一致性。几何确实不同的点不能再要求在原坐标上严格再现任意仿射函数。

如果差异仅在真实域外点，结论是投影策略需要规范化；若同域点也有差异，再查支撑或 DOF 装配。该实验不追改当前已保留的正式 y30/y65 结果。

## 6. E6/E7 最小矩阵及确实需要补的接口

### E6：把“点在哪里”和“边是否约束”拆开

先选两种几何/流态：一例细长、轴向误差主导，一例弯曲/偏心、可能有横向残差；两档实际 coarse free-DOF 预算。每档至少三种构造：等内点数的普通采样、中心线采样、与中心线采样完全同点但加内部边。保留现 E1 的缺边负对照，避免约束本来存在造成假阳性。

在固定表面、相同 P1 节点约束的实验中，同点集的 free DOF 应相同，必须实测核对；tet 连通性、数量和质量仍可能变化，不能用同 DOF 宣称质量等价。主指标为 RAS 后一次 coarse correction 的误差削减、达标累计时间和生成成本，而非只看约束边保留或最小单元质量。先完成这一小矩阵，再扩中心线采样间距/半径归一化边长；不展开所有组合。

### E7：先按实际工作量设计周期，再比较填充与复用

记 local apply 为 B、coarse correction 为 C（含其权重）。下表不含 GMRES 自身的 J matvec，也不含额外诊断操作；次数均以一次 PC 调用为单位。

| 周期 | local apply | coarse apply | 额外 J matvec | 当前接口状态 |
| --- | ---: | ---: | ---: | --- |
| RAS | 1 | 0 | 0 | 已有；实际 composition=none |
| RAS×2：第二次修正第一次的残差 | 2 | 0 | 1 | 尚需实现独立控制 |
| additive：B r + C r | 1 | 1 | 0 | 已有 |
| pre+coarse，无 post | 1 | 1 | 1 | 尚需明确关闭 post |
| 当前 pre+coarse+post | 2 | 1 | 2 | 已有 multiplicative |

源码 `CenterlinePCApply` 先 local apply，再对残差作 coarse，最后在 multiplicative 分支无条件再作一次 local apply。因此 23→4/8 是完整周期的迭代比较。`bench_post_ilu_levels` 只设置独立 post 的填充阶，不能禁用 post；3D `CoarseMeshPCCreate` 要求 weight>0。即使 1D 路径允许 weight=0，也不能据此宣称 coarse 构造/求解已被跳过或得到真正的 RAS×2 控制。

下一实现分支可命名 `codex/ddconf-cycle-controls`，最小功能是：显式周期枚举覆盖上表；coarse-disabled 路径真正跳过 P/粗算子/factor；post-off 路径真正跳过第二次 apply；每个 apply/matvec/符号与数值 factor 均计数，并把这些结构选项纳入 manifest/公共入口身份。这里是接口设计，**不是当前已存在的命令行 flag**。

源审查还支持以下成本假设，但需要实际计数：

- `CenterlinePCSetUp` 的 `(cl->galerkin || !cl->ksp)` 使 3D Galerkin 在每次 fine Jacobian 的 PC setup 中进入 A0 更新/粗求解器设置窗口；应测量 RAP、symbolic reuse、numeric factor 的实际次数。默认物理 1D coarse 在 dt 与出口 tangent 不变时可以保留 KSP；`CenterlinePCSetTimeStep` 在这些量变化时会销毁并重建。不能把两者都假定为“只建一次”或“每次都建”。
- controlled 的 post 默认复用 inner PC；`robust-ilu3` 显式设置 `bench_post_ilu_levels=3` 会创建独立 post 对象。即使 pre/post 同为 ILU(3)，也可能维护两套数值 factor。先补“同阶共用对象/独立对象”控制，再讨论填充阶自身的设置成本。
- 当前固定 ILU/preonly/MUMPS 与固定权重可作为固定线性 PC 的 GMRES 对照。若启用残差依赖的 `alpha_opt`、自适应内层求解或动态 coarse，使 PC 不再固定线性，应另列 FGMRES cohort，不能沿用普通 GMRES 的同名对照。

最小 E7 顺序：一个小/中等同域案例 × 上表五周期 × 固定 ILU(1)；选出有解释力的两周期后，再比较 ILU(1)/ILU(3)、共享/独立 post factor。最后在同一新轨迹的 startup、收缩期、舒张期与至少一段连续时间系统上复核。新参考状态和快照全部在 ns-exo 生成。

成本可按不重叠的计时写成；K 是实际尝试的线性系统数，失败和重试不能从累计时间中删去：

`T_online(K) = T_mesh/transfer + Σ_j[T_assembly,j + T_local-setup,j + T_A0-update/factor,j + T_iteration,j]`。

另报离线 meshing/人工操作和一次性数据准备。手工 coarse 若预生成而 ParMMG 在线生成，应同时展示 cold-start 全准备成本和复用后的在线成本。E3 现有窗口尚不足以把 local setup、RAP、coarse factor 全部分开；先补计时再画堆叠图，避免重复相加。复用带来的交叉点可以由测得的固定成本与每系统成本求得，不能凭单次冻结结果外推整心动周期。

## 7. 制图与结论的验收清单

- 每幅性能图标明 case/实际 cells、nodes、free DOF、coarse free DOF、rank/node、profile、周期、重复次数和达标标准。缺失结果不是零；失败保留并与达标时间分开。
- coarse-off/on 的旧输入对照标“不同既有粗网格”，新 E6 才标“同点/边消融”。投影点数和距离跟随结果呈现。
- 迭代图旁边给实际 local/coarse 工作预算；粗层时间统一写“coarse setup/factor（3D 含 RAP）”，直到有更细计时。
- 规模、拓扑、局部几何三组指标分表；Liu 比较先对齐 terminal/junction、网格点/单元/free DOF、子域/rank、模型与阶段。
- 在规模图中分别标记 P128、P256 的构造、两种粗空间的冻结求解以及已完成的三步积分。扩展性线只连接同版、同方法、同物理和同计时范围的达标运行，标注样本数和实际迭代数。
- v3 只保留为首轮正式 pilot；wrap centroid partial-hit 修正后的新 source/cohort 复跑通过，才形成最终方法排名。
- 最终可以形成的结论应包括收益区间与反例：什么几何、什么 smoother、多少系统复用之后，哪种 coarse 更合适。

## 8. 证据索引与复现入口

源码核查以本分支基点 `a6a73fc` 为准，本文只新增 Markdown。正式 SZ v3 源为 `b153f7c`，辅助修正 clone 为 `9c39300`；两者数值源码集合 SHA256 均为 `8556fbb369670f55e8cc2e02b5261d9ce728aeae058129c8b7e44eb2db1d928d`，SZ binary SHA256 为 `87812fb4516ab60b97a1f014ca95d2d63129ff9958418138212e1df6991df3df`。Dawn 的 CLI 兼容修正另有提交，引用其数据时须保留实际来源，不混作 SZ 同一计时 cohort。

Dawn 同数值源码集合 `8556...` 的 fresh build 与 v4 正式
23277751/23277752/23277755/23277756 已全部通过。与 szcs 的 n=3/5 MMS 按物理
坐标和分量匹配，最大差 2.22e-15。此前因 `/work1` 挂载点防护 false positive
撤回的四个自有作业尚未运行，不计为数值失败。

- **S10　正式 37M 方程求解。** 每种方法的冻结与三步结果、两种布局的构造及失败，均可追溯至独立数值审计和调度器原件。[当前对照表](ddconf-large-current-results.md)
- **S1 基础正式审计**：本地 `work/foundation-formal-v3-audit.json`；远程 SZ v3 `runs/ddconf/foundation-formal-v3/foundation-derived-evidence/audit.json`。包含五项 core formal pass、原 auxiliary 失败与新 right auxiliary pass、原始 run/result/build 的路径和哈希。E0/E1 的具体 pilot scope 保留在 receipt 中。
- **S2 E2 独立审计**：本地 `work/formal-e2-derived-audit.json`；远程同 campaign 的 `e2-derived-evidence/audit.json`、`analysis.py` 和四份 coarse-sample/nonaffine comparison JSON。独立读取 CSR/field IS/向量，不调用 PETSc。
- **S3 y30**：本地 `work/performance-evidence/y30-np4-audit.{json,csv}`；远程 SZ v3 `runs/ddconf/foundation-v3-szcs-e3-y30-np4-r1/batches/controlled-linear-y30-np4-r1/audit-compact.{json,csv}`。作业 2180767，单节点独占、一次重复；原始五方法 parent receipt、系统/ASM 可比性与时间定义在 audit 中。
- **S4 y65**：本地同目录 `y65-np4-audit.{json,csv}`；单节点独占、一次重复。与 y30 是两个输入，不能合并为重复计时样本。
- **S5 几何独立检查**：本地同目录 `y30-global-containment.json`、`y65-global-containment.json`；脚本 `work/performance-previews/geometry_support_audit.py`。用所有 coarse tetra 的物理重心坐标测试每个 fine 点，不依赖 PETSc/hash/MPI/NEAREST；报告两个容差下相同的全局域外数。
- **S6 Fine1**：`experiments/ddconf/evidence/20261119/fine1-np32-audit.json` 已收齐四方法：
  RAS 600 次不达标、手工准备 533.687 秒后在 assembly 完成前墙钟超时、中心线 21 次通过、
  ParMMG 30 次 breakdown。`fine1-np128-transport-stop.json` 记录独立广播传输失败与自有作业停止，
  未执行完成的方法不作数值失败。medium 新结果见同目录 `medium-np16-audit.json`。
- **S8 Dawn 与跨架构正确性**：同目录 `dawn-foundation-v4-audit.json`、
  `cross-platform-e0-dof-comparison.json`。这是两平台本轮新求解的字段级检查，不是计时比较。
- **S9 当前小例三次重复**：同目录 `szcs-e3-v6-synthetic-np4-r3-sm-audit.json` 及 runs/groups CSV，
  2181690、ac1b987、binary225cb6b，30/30 独立正式验收，runtime 已知；当前 Slide6 使用此表。
- **S7 新 red 输入**：canonical `experiments/ddconf/evidence/20261119/fine1-red-v4-summary.json`；作业 2180821、生成器 `de38dacac41b79815a010dd8e9fa39e8103b0f51`。输出 mesh SHA256 `585d00735179fd10571905bbf3bc0200b178e17a33c5521bfb4f1c92fb1094fe`；摘要保留构造、输入审计、入口、体积、字段替换和调度证据哈希，scope 明确为 input only/no PDE。
- 计划与清单：[研究计划](ddconf-research-plan.md)、[实验清单](ddconf-experiment-checklist.md)、[执行日志](ddconf-execution-log.md)、[大网格生成合同](../experiments/ddconf/RED_REFINE.md)。
- 源码位置：`src/fem/mesh_transfer.cxx`、`mesh_transfer_remote.cxx`；`centerline_pc.cxx` 中的 `CoarseMeshPCCreate`、`CenterlinePCApply`、`CenterlinePCSetUp`、`CenterlinePCSetTimeStep`、`CenterlinePCAttachKSP`；`ns_exo_overlap_test.cxx::CoarsenMeshParMMG`；`config/petsc/source.patch`。

外部一手来源：

- **L1**：[Liu、Qi、Cai 论文 DOI](https://epubs.siam.org/doi/10.1137/22M1496773)，以及[作者稿](https://www.fst.um.edu.mo/personal/wp-content/uploads/2022/11/liusiam_2022.pdf)。本次还读取 Dawn 上同名作者稿 PDF，SHA256 `5b88c8d1fcee8eadfac2c7ec546ad8aa04c3ecbc18b9765363ccfd21ed8d1263`，核对 §4.2、表 1、4–7。
- **L2**：[Chen 等，parallel non-nested two-level blood-flow method](https://doi.org/10.1002/cnm.3392)；该相关工作也列在 L1 的参考文献 7。本文不据未取得的原始几何作逐表复现声明。
- **M1**：[ParMmg v1.5.0 参数头文件](https://github.com/MmgTools/ParMmg/blob/v1.5.0/src/libparmmg.h)。
- **M2**：[ParMmg v1.5.0 重网格/再平衡流程](https://github.com/MmgTools/ParMmg/blob/v1.5.0/src/libparmmg1.c)。
- **M3**：[ParMmg v1.5.0 并行界面实体标记](https://github.com/MmgTools/ParMmg/blob/v1.5.0/src/tag_pmmg.c)。
