# 首轮新实验：已验收事实与边界

本表只使用本轮 ns-exo 新运行。原始数据仍在独立 frozen checkout 的
`runs/ddconf`；小型来源审计保存在 `experiments/ddconf/evidence/20261119`。
成功表示该项声明的验收范围通过，不自动表示全部物理模型或最终扩展性已证明。

## E0–E2 正式基础 pilot

szcs 源码 `b153f7c`、数值源码集合 SHA256 `8556fbb369670f55e8cc2e02b5261d9ce728aeae058129c8b7e44eb2db1d928d`，
新构建 `ns_fem` SHA256 `87812fb4516ab60b97a1f014ca95d2d63129ff9958418138212e1df6991df3df`。
逐次 `ldd` 实际 PETSc 与 build receipt 一致；源、输入和冻结二进制前后未变。

| 项目 | 新作业 | 已通过内容 |
| --- | --- | --- |
| E0 MMS | 2180714 | P2-P1 稳态非零压力制造解，n=3/5，速度 L2 阶 2.92698，压力误差下降、通量守恒、Jacobian 方向导数通过。 |
| E1 构造 | 2180715 | 普通点、中心线点、同点约束边；必须缺边的负对照 0→1；点集、正体积、表面 facet/marker 与依赖 hash 通过。 |
| E2 传递 | 2180718/2180719/2180720 | 1/2/4 rank，4 rank 两节点；原始点精确支撑、常数/仿射、边界约束和跨分区非仿射通过。 |
| 压力零空间辅助回归 | 2180783 | 独立 9c39300 checkout、同数值源码/二进制；traction/Dirichlet/RC 三模型真残差及非恒压 Schur 模检查通过。 |

E0 是稳态核心 FEM pilot，不覆盖 BDF 时间收敛或 RC/RCR 独立 ODE 精度。
辅助回归原作业 2180716 的左预条件停止范数与真残差门槛不一致，已作为失败保存；
重跑显式选择 right/unpreconditioned，保持原 rtol/atol/真残差 target。

Dawn v4 的同数值源码集合 `8556fbb...` fresh build 也已完成正式回归：
23277751（MMS）、23277752（E2）、23277755（压力辅助）、23277756（构造）全部通过，
实际计算节点为 f12r2n09 / f14r2n06 / f15r2n07 / f06r1n12。逐次真实 `ldd` 的 PETSc
与该平台 build receipt 一致；源、输入和冻结二进制前后未变。Dawn 与 szcs 的 n=3/5
MMS 按物理坐标与分量匹配，速度最大差 2.69e-16，压力最大差 2.22e-15；无缺失或
额外 DOF。两分辨率速度 L2 阶均约 2.92698。此项比较正确性，不比较两平台计时。
小型证据为 `dawn-foundation-v4-audit.json` 和 `cross-platform-e0-dof-comparison.json`。

wrap 修复后的 v6 新 binary `225cb6b...` 又以单 rank、显式 `sm,self` 完成正式 MMS
2181442：n=3/5 均 3 次 Newton 收敛，速度 L2 阶 2.92698，Jacobian 与通量门槛通过，
保持原 300 秒 child deadline。v5/v6 的四 rank 回归 2180997/2181271 在 n5 deadline
内未得到数值测量，整体失败照常保存。它们不证明数值退化，也不能因单 rank 成功就
认定原因一定在网络；已确认编译器和 `-O3 -mcpu=tsv110` 相同，四 rank 作业均非独占。
这些运行不是相同资源配置的计时重复。证据：`new-source-mms-isolation.json`。

E1 的“同点/固定表面”以实际输出审计为准，已经验收的 fixture 均通过；不能仅凭
`pYQzS0O0` 宣称 TetGen 对任意 PLC 都禁止附加点或完全不执行 repair/optimization。
后续源核查已据 pinned 1.6 实现修正该措辞，未改变原数据或执行配置。

Dawn E2 另用独立 stdlib CSR 读取器重算，两种 BC variant 的 512 个压力行和均为 1，
常数/仿射误差约 2.22e-16 / 8.88e-16，矩阵乘法与输出吻合。

E2 独立 CSR 审计确认 512 个压力行和为 1、物理重心误差约 2.22e-16、仿射误差约
1.11e-15，无跨 field/component 的非零串扰；非仿射矩阵乘法与输出相符。
约束 variant 的 69 个空行来自三速度分量各 23 行，压力空行 0；显式 coarse-skip-BC
diagnostic 空行 0。两种 variant 的固定 coarse 模式按物理坐标匹配跨 1/2/4 rank 一致。

## E3 当前小几何对照：修正源码、十组各三次

2181690 已完成 30/30 正式验收。源码 ac1b987、数值源码集合 `7d4a1cab...`、
binary `225cb6b...`；单节点 cn12055，4 rank、独占、controlled、显式 `sm,self`。
逐次 source/build/input/冻结 executable/实际 ldd/绑定/transport/真残差已独立复核。
每个 case 的 fine layout、ASM 与系统一致；十组各三次有效同政策重复，runtime 身份已知。

| 方法 | coarse DOF，y30/y65 | 迭代，y30/y65 | 完整 KSPSolve 中位数秒，y30/y65 | 已记非重叠阶段合计中位数秒，y30/y65 |
| --- | ---: | ---: | ---: | ---: |
| RAS | 0 / 0 | 23 / 25 | 0.2361 / 0.3549 | 1.3112 / 1.7389 |
| coarse-off | 786 / 1,148 | 4 / 4 | 0.2533 / 0.4133 | 1.8985 / 2.5529 |
| coarse-on | 670 / 892 | 4 / 4 | 0.2462 / 0.3848 | 1.9161 / 2.4514 |
| 中心线 | 154 / 154 | 8 / 7 | 0.2583 / 0.3641 | 1.3274 / 1.7800 |
| ParMMG | 1,976 / 2,261 | 4 / 4 | 0.3116 / 0.4936 | 3.5569 / 4.1836 |

完整 KSPSolve 包含初始 PC setup。阶段合计逐 run 求 `setup+assembly+KSPSolve` 后取
中位数，不是独立测得的端到端时间；内部 transfer/factor 窗口不再重复相加。
迭代下降稳定，但这两例的两种总成本中位数均未优于 RAS。当前乘性每次两次 local apply，
纯 RAS 一次；点预算/表面不同，仍不能解释成纯粗空间或加边的因果效果。

这是同一 allocation 上固定方法顺序的三次重复，不是跨节点或多机器稳健性结论。
ParMMG 每次重新生成，coarse DOF 相同而未导出拓扑 hash，只能称同政策 pipeline 重复。
投影数仍为 y30 off/on 1,291、ParMMG 1,150；y65 off/on 1,537、ParMMG 1,413。
这些几何限制不会因真残差通过而消失。逐次数据、分组 min/max 与全部独立复核在
`szcs-e3-v6-synthetic-np4-r3-sm-{audit.json,runs.csv,groups.csv}`。

## E3 v3 首轮小几何 pilot（保留版本）

两批均为单节点四 rank、独占请求、controlled 配置、冻结 BDF 启动线性系统、每项一次。
细网格 y30 为 8,477 tet / 4,432 free DOF；y65 为 10,825 tet / 5,705 free DOF。
五方法的系统、layout 和 ASM 对照通过，均满足同批真残差门槛。

| 方法 | coarse DOF，y30/y65 | 迭代，y30/y65 | 含初始 PC setup 的 KSPSolve 秒，y30/y65 |
| --- | ---: | ---: | ---: |
| RAS | 0 / 0 | 23 / 25 | 0.2289 / 0.3461 |
| 手工 coarse-off | 786 / 1,148 | 4 / 4 | 0.2920 / 0.4487 |
| 手工 coarse-on | 670 / 892 | 4 / 4 | 0.2484 / 0.3848 |
| 中心线 | 154 / 154 | 8 / 7 | 0.2370 / 0.3547 |
| ParMMG | 1,976 / 2,261 | 4 / 4 | 0.3082 / 0.4863 |

完整周期的迭代下降已经可见。main multiplicative 每次包含两次 local PC apply 和额外
fine-Jacobian matvec，RAS 每次只有一次 local apply；不能把全部迭代下降归于粗空间。
上述时间还不包括全部网格/离线生成成本，且仅一次计时，不能据此宣布总时间优势。
后续需要同 sweep 预算、重复计时、初始构建和长期复用的拆分。

独立全局 barycentric 审计确认：y30 的 coarse-off/on 均有 1,291/2,176 个 fine 顶点在
全局粗域之外，y65 均为 1,537/2,705。它们是几何非同域导致的投影，不能用定位漏搜
解释，也不是固定点集、相同粗预算的约束边消融。当前 local nearest 投影的分区依赖
仍需专门研究。v3 wrap centroid partial-hit 问题后来单独定位并修复；本轮为保留版本的
正式 pilot，最终排名需要在修正 cohort 中重跑。

## E3 中等患者网格：迭代、建层与总成本分开看

作业 2180832 使用相同 v3 冻结源码、二进制与 controlled 配置，单节点 16 rank，
独占请求；细层 1,668,027 tet / 899,569 free DOF。四方法的 fine layout、ASM 与
冻结线性系统探针一致。全部为一次新运行，尚无重复计时统计。

| 方法 | coarse DOF | 迭代与验收 | 准备阶段秒 | 含 PC setup 的 KSPSolve 秒 |
| --- | ---: | --- | ---: | ---: |
| RAS | 0 | 600，DIVERGED_ITS，未达真残差门槛 | 55.968 | 31.951（失败耗时） |
| 手工粗网格 | 71,611 | 6，通过 | 156.782 | 10.112 |
| 中心线 | 7,665 | 15，通过 | 56.418 | 8.693 |
| ParMMG | 71,616 | 58，通过 | 76.134 | 16.947 |

准备阶段为 `BENCH ready setup_s`，包括细粗网格、分区、overlap、BC、离散化及传递；
不能解释为单独粗空间时间。各方法另有约 54–56 秒冻结系统 assembly。
RAS 真相对残差约 0.01822，其他方法均满足原门槛，不可用失败 RAS 的耗时计算达标
speedup。手工粗网格迭代最少，但本次准备成本更高；中心线的低维与低建层成本值得
后续在相同工作预算、复用次数和新时间状态上研究。当前记录不是最终性能排名。

手工/ParMMG 分别有 228,167 / 211,221 个 owned fine 顶点投影，最大距离
0.2740 / 0.1420 cm。此批仍为 wrap 修复前的 v3 pilot，需在统一新 cohort 复跑。
实际 MPI transport 环境的逐 rank 记录也是后续性能比较的必备项；旧数据不会补造该项。
证据：`experiments/ddconf/evidence/20261119/medium-np16-audit.json`。

## 新大输入与扩展测试

新输入作业 2180821 已生成并验收 7,183,990 节点、37,563,960 正 TET4，全部入口自审通过。
这相当于 [Liu 等预印本 Table 1](https://www.fst.um.edu.mo/personal/wp-content/uploads/2022/11/liusiam_2022.pdf)
最大 1,497,225 节点 / 8,050,242 单元的约 4.7982 / 4.6662 倍。
这是输入分辨率提升；相同解剖几何的均匀细化不增加分叉或端口。实际 PETSc free DOF、
PDE 结果和可扩展性须由新 large campaign 测得。输入派生预测 23,151,328 free DOF
暂不冒充实测值。

原 Fine1 的 P32 新测试 2180789 已完成，细层 4,695,495 tet / 2,646,221 free DOF。
RAS 达到 600 次仍未满足真残差 target；中心线 21 次通过，真相对残差 7.5916e-5。
手工粗网格已完成 533.687 秒准备阶段，但在 assembly 完成前达到原 600 秒墙钟上限；
没有线性收敛结果。ParMMG 在 30 次时 breakdown，真相对残差约 0.2790。
这些状态分别记为迭代上限、验收通过、墙钟超时和线性 breakdown，不相互替代。
最大 rank HWM 约 2.954 GB，各 rank HWM 和最大约 37.545 GB；未观察到 OOM。
该和不是并发节点峰值。完整审计在 `fine1-np32-audit.json`，仍属 wrap 修复前的 pilot，
不能据此形成最终扩展曲线。

P128 原批次 2180853 的前三方法均在 BC 大块广播处出现 HMPI/HUCX RoCE UD timeout，
尚未进入 `CreateMesh` 或线性求解。已停止该批次并保留原日志；这不是算法扩展性结果。
后续先在独立平台探针中验证传输配置，再以新 cohort、显式配置与实际逐 rank 环境证据
运行 37M 输入。单节点共享内存探针通过不能代替跨节点网络验证。

节点普通可调度内存、huge pages、OS reserve 与 MemTotal 分开记录。后续模板必须使用
真实 allocatable memory，不能仅凭物理总容量配置 512 ranks/node。

新 37M v6 构造作业 2181350 已按原 public 1740 秒上限终止；调度 wall 1760 秒，
reported maxMem 105,989 MiB（约 103.5 GiB），未见 OOM 或先前 UD 错误。
日志尚在 CreateMesh，未输出 `mesh_time`、`ready` 或 `fine_dofs`，未进入任何线性求解。
因此实际 free DOF 仍为 null；这是构造超时，不是成功大 PDE 或线性收敛失败。
下一轮优先验证完整 topology/coordinates/SideSets 的 PETSc HDF5 缓存与原 Exodus BC
双输入，不据此直接扩大 P 或冒称纯 IO 瓶颈。

完整证据索引、当前队列和后续状态在执行记录中追加。报告主线与后续控制矩阵见
`ddconf-report-story.md`。

## 拓扑缓存与 BC 双输入：小例正确性已闭合

2182312 在同一单节点四 rank allocation 中完成十个子 launch：1 rank 转换，原
Exodus probe 与 cache 的 1/2/4 rank probe、独立准入、默认/双输入 BC audit、
cache mesh 及一对冻结系统，全部通过。固定 PETSc storage3.0.0、无 named distribution，
2176 顶点/8477 tet、全部八类 labels、2936 个边界面及面积/外法向保持。

两种拓扑均为 4432 free DOF，编号和分区确有变化；按物理 DOF 同时重排 J 的行列后，
最大差 1.33e-15，RHS 差零。own/cross 真残差约 2.73337e-5 / 1.84900e-5，均低于
原 target3.41287e-5。近似 Krylov step 最大差 0.07127 仅报告，没有声称有限容差下
两个近似解逐值一致。几何准入与 FEM 验证分层，generation receipt 不能代替准入。

代码、fresh build 与原始数据指纹见 `mesh-cache-y30-validation-summary.json`；
源码和使用合同见 `ddconf-bc-source-mesh.md`。这证明当前小例的格式/BC/物理系统
正确性，不证明性能改善，也不准入 37M。大文件还需要独立的流式穷尽验证合同。
