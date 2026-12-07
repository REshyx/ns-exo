# 首轮装配与后续复用：静态机制及最小验证

本次只读审查冻结 APP4c/f623，未改C++、profile、预算或活作业，也没有新增MPI。
`centerline_pc.cxx=a5b9f6c3…`、`ns_exo_overlap_test.cxx=36d297eb…` 与实际APP一致。
当前大RAS首轮IJacobian已由其监测者记录完成，尚不能细分FEM/RC成本，也不能用该窗口
乘以后续Jacobian次数，或据此认定以后不会再扩容。具体大run验收仍依原结果闭包。

## 四层“复用”不能混称

| 层次 | 源码机制 | 不能由此直接推出 |
| --- | --- | --- |
| 同Mat对象/稀疏存储 | static TS/SNES保留Jacobian；数值清零再装配 | 后续不增长图、完全不分配内存、装配免费 |
| 同图的product/symbolic | hand请求MAT_REUSE_MATRIX；同nonzero-state可沿用factor结构 | RAP数值不更新、LU/ILU numeric复用 |
| 同一linear solve内factor共享 | controlled乘性pre/post共用inner对象 | 两次apply等于两套factor，或跨新J也不更新numeric |
| 物理1D coarse数值复用 | fine J变化而dt/实际Ro不变时跳过coarse rebuild/setup | 固定dt后永远只有一次分解，或3D Galerkin也沿用旧numeric |

APP `SolveNS:4787–4796` 只创建一个TS/DM，注册local IFunction/IJacobian；当前controlled
为static mesh、Newton、assembled operator，无adapt/reuse/lag额外覆盖。PETSc候选源码
`SNESSetUpMatrices`（snes.c:803–816）在没有jacobian_pre时才DMCreateMatrix并存入SNES；
BDF callback（bdf.c:385–403）将SNES给的J/P传回TSComputeIJacobian。因此正常静态TS
路径预期复用同一组Mat，而不是每次Newton都新DMCreateMatrix。这是源码机制，尚未在
大TS记录对象ID；若显式reset、换DM、不同matrix-free/profile或resize，须重新判断。

`DMPlexTSComputeIJacobianFEM`（dmplexts.c:222–228）先MatZeroEntries再组装。MPIAIJ
转调其A/B两个SeqAIJ块（mpiaij.c:849），SeqAIJ只把现有a数组清零，不重建i/j
（aij.c:1195–1204）。**这保留已有图，但MatZeroEntries仍增加数值object-state**
（matrix.c:6622）。APP随后每次调用 `WkAddOutletJacobian:628–643`，允许插入未分配
非零；因此新的支撑、数值路径、重建Mat或图变化仍可能扩容。不能把首轮成本全归入
一次性扩容，也不能反过来把4389s当每次Jac的固定成本。

冻结linear是另一条路径：`BenchFrozenSystem:4594–4604` 在每个新process创建自己的J，
只装配/求解一次然后销毁。不同formal linear run之间没有共享Mat或factor；它不观察
第二次TS Jacobian的复用。正常TS保留Mat的机制不能用来修改该首轮计时的定义。

## coarse、fine ILU与乘性边界

| 实际函数/行 | 更新及失效条件 |
| --- | --- |
| `CoarseMeshPCCreate:309` / `CenterlinePCSetupTransfer` | E（及物理1D的Rt）在准备阶段建立；当前static mesh不在每次Jac重建 |
| `CenterlinePCSetUp:1149–1156` | 每次真实进入shell setup，先向inner传当前A/P并setup；3D每次调用MatGalerkin，A0已有则MAT_REUSE_MATRIX，然后coarse KSP setup |
| `MatPtAP` matrix.c:10471–10485 | initial调用product symbolic+numeric；reuse替换输入后调用numeric。图相容性与后端条件仍须实测，不以请求次数冒充成功复用次数 |
| `MatGalerkin` matrix.c:11530–11553 | E相同时用PtAP；另查coarse零行并把相应对角补1。故包含零行处理的实际coarse operator，不应无条件称纯未修正RAP |
| `ClSetCoarseSolver:272–290` | 缺KSP才创建；默认PREONLY+LU+MUMPS，随后FromOptions可覆盖；每次被调用均SetOperators/SetUp |
| `CenterlinePCSetTimeStep:428–444` | 非Galerkin的dt差超过1e-14相对阈值或任一Ro逐值不等，就销毁KSP/A/粗向量并重新组装1D；否则返回。该分支不重建transfer |
| `CenterlinePCSetUp:1152` | 默认物理1D且KSP已有时不做上述coarse setup；fine J对流/数值变化本身不改1D A0 |
| `LoggedIJacobian:4422–4437` | 更新WK当前状态和tangent，SetTimeStep通知CL，再FEM组装和WK外积。1D重装若触发，落在这个IJac窗口，不在后来的coarse_factor窗口 |
| `CenterlinePCAttachKSP:1275–1287` / Apply:1216,1255 | 没有显式bench_post_ilu_levels就不创建post；乘性pre和post是同一inner PC两次apply。controlled正是此路径；显式同级post仍是另一个对象 |

Ro不只是dt：`WkUpdateTangents:617–620` 用
`Rp + 1/(1/Rd + s_d*C) + X_tShift*L`，`s_d=(havePrev?1.5:1)/dt`。
accepted step的 `WkCommit:778–781` 改变havePrev；所以固定dt也可能在startup后改变
tangent。非零L、shift变化、dt变化都可能使1D失效。代码对Ro使用精确不等比较；不能
仅凭打印的低精度相同dt/Ro判定缓存未失效。ν/graph/basis在当前对象中固定，没有
通过SetTimeStep动态更新这些输入的承诺。

PETSc `PCSetUp`（precon.c:1087–1105）在明确reusepreconditioner或数值state未变时可
直接返回；若新数值而nonzero-state相同，标SAME_NONZERO_PATTERN。Pmat对象改变则
PCSetOperators重置state（1288–1291）。当前SNES默认lagJac/lagPC=1（snes.c:1875/1878），
controlled没有stale-PC配置。**即使重新装配后的矩阵数值恰相同，state已被写入改变，
也不等于无需numeric更新**；“重复solve但完全未重装配”才是另一种warm条件。

PCASM按图状态选择新建或reuse子矩阵，再KSPSetOperators（asm.c:294/390/403）；
ILU setup首次/异图做symbolic（ilu.c:121–155），每次真实setup做MatLUFactorNumeric
（163）。PCLU对应首次/异图symbolic（lu.c:76–116）、真实setup的numeric（130）。这
解释PETSc层对默认MUMPS路径的预期调用，**不是大run中实际MUMPS分析/分解次数**；
真实子solver对象view/后端内部行为与逐对象event未测时分别标source-inferred/unknown。

同一cycle的第二次inner apply，正常不会因再次apply就重新factor；但shell没有
setup-on-blocks hook，local numeric可能在首次PCApply中的子KSPSolve才发生。原生RAS
则可在outer PreSolve前完成blocks setup。因此BENCH linear monitor窗口不是跨方法统一
的纯iteration时间。主linear成本保留完整BENCH frozen KSPSolve；coarse_factor又嵌在
其中，3D含RAP/零行处理/粗setup，1D不含提前发生的物理A0组装，不能重复求和。

## 下一轮first-vs-reuse最小矩阵（只设计，未执行）

1. **装配存储控制**：一个新diagnostic进程中，实际force callback装配J0，再同Mat/同
   状态装配一次，最后同图新状态装配J1，并另用fresh Mat组装同一J1作数值参照。
   记录callback次数避免TS缓存把“没调用”误当快速重装；逐次记录Mat对象ID、数值state、
   nonzero-state、type、assembled后累计mallocs/nz及RSS HWM。mallocs差只在完整assembly
   后解释；MatInfo.memory不冒充RSS。拟用独立新cohort的stage仪表区分WK update/FEM/
   RC insert/assembly；对象ID只作同run/rank追踪，不跨P或跨run充当物理矩阵身份。
2. **factor控制**：在同一PC上，先cold setup/solve，再完全不改J的重复solve，再同图
   新值J1，最后tiny图改变。每次reset初猜和按原target重算真残差。分开数product
   symbolic/numeric、ILU symbolic/numeric、coarse LU symbolic/numeric；不把setup请求
   数直接代作factor数。新值后的结果与fresh J1/PC对照，不能把旧numeric偷称更新复用。
3. **coarse策略控制**：同一几何/维数下分别核3D更新RAP与物理1D保留；对1D独立改变
   dt或Ro以触发失效。actual dt/shift/havePrev/Ro完整精度及coarse generation都保存。
   这些诊断不是同物理参数的性能重复，不并入formal scaling。
4. **smoother控制**：固定同子域/填充/shift/ordering，比较pre/post共用inner与显式
   独立同级post；两者每cycle都是2次local apply。分开对象级factor与apply计数，不能
   把“独立两份”额外成本归因填充阶。现有E7的RAS×2、无post等接口仍是待实现控制。
5. **积分摊销**：小例先核仪表和数值/J方向导数，再少量真实TS分startup与后续step
   计量，保存每次真实Jac和solve，不以accepted steps数猜Jac次数。大TS时间/内存预算
   仍待该证据，不能将一次大Jac×固定8，也不能先假设以后接近零。保留超时/拒步/
   不收敛，计入累计研究成本，只有达标solve可用于速度比。

旧551小TS中hand有8个coarse窗口、1D有2个的观察见原[小积分成本笔记](ddconf-small-ts-cost-research.md)；
其数值源码不同，原计时不改、不混入f623或新大数据，也不当未来大TS复用次数承诺。

PETSc路径为匹配48cd安装的当前候选source tree，完整SHA在同日source-review JSON；
实际库身份已独立固定，但无不可变历史完整编译inventory，以上不把候选源码等同已
完全证明的原编译输入。全部机制结论需后续新、明确instrumented cohort实际events补齐。
