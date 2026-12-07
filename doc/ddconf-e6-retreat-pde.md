# Y65 端部退距：重新求解同一细系统

本试验从已经封存的 2193525 三份真实 coarse.e 出发，分别为 .25R、.50R、1R。
不重新生成网格、不修改同表面/64内点/三臂22、22、19加junction的预算。退距重新
安排整条分支上的点和连接，不能解释成只移动一个末端点。原 .25 精确空列校准
失败、原 2193525 FAILED 和旧 Y65 V 真残差失败都保留；支撑回升不是 PDE 通过。

新目录使用 Dawn 已验证 8256 源、NUM1a1e、binary7240、build32a0、实际 PETSc6649，
原 controlled、RC-off、GMRES30/ILU1 和原容差。外部控制器只调用公开 E6 linear。
各 P=1、2、4 分别求 RAS 和三退距的四份全新 frozen 系统，共12次 MPI。粗方法均
使用原三维粗网格乘性实现，weight=1；没有物理1D、E7新cycle或registered RC干预。
使用原细网格4af69、原BC/wave/RC字节，只改变明确的 coarse 路径。

每次导出完整 J/RHS/step 和物理坐标/分量。相同P的六对全部比较存储图（含显式0）、
J、RHS和四个 own/cross 原目标真残差，共18对；同方法三个P的三对再作物理对齐，
共12对。跨P图的存储差异单列，完整数值 J/RHS/四真残差仍必须通过。12行逐一保留
真实失败，失败的封闭导出可用于诊断但不通过原 public gate，不停止其余方法。
不从原迭代数、支撑增加、质量统计或预计粗DOF推断结果。

记录 ready/setup、系统 assembly、包含首次setup的完整 KSPSolve、其嵌套linear hook
及公开进程 wall/HWM。完整 KSPSolve 与 hook 不相加，两者之差不冒称独立因子时间。
每P只有一次共享小节点观察；方法首项轮换分散顺序，不发布强扩展或严格性能资格。

独立输入包含2193525原index、FAILED原生/控制器、原source/PLC/几何/质量/点表、三
coarse与完整BC闭包，共28份原字节；closure SHA为d2a1f256…、包共7,400,896B。
外层在prepare和执行前后核全部输入、源码、binary/build、公共预览及真实动态库；
复用已审核的compute-host-system-libraries-v2：共享数值库保持原指纹，节点系统库
明确建新cohort并在全部run前后逐项稳定，不把login节点系统库当计算节点资格。

资源为单Dawn debug节点、4真实共享核、8GiB、单线程，不独占，不更改任何在跑大
APP/SDK或深圳队列。child120/public145秒；总controller2400/native3000秒。
有限总预算覆盖startup120 + 12×(public145+cleanup15) + audit180 + close60，未完成
按原失败封存，不自动延时或重试。准备阶段只做source/输入/依赖和12次实际公开
dry-run；通过后才唯一提交本小分配。

入口为 `experiments/ddconf/numerics/e6_retreat_pde.py prepare/run/check`，构造与求解
来源分别固定，控制器独立SDK发布；数值APP8256及原构建记录不改。

首次实际作业23296311的12个public child全部通过，94.248秒后原native以FAILED结束。
失败发生在独立后审：控制器误用了8256尚未提供的`read_system_exports`接口，原
AttributeError、outer false和native FAILED完整保留。原691份/65,098,920B已逐SHA
封存，不通过重跑MPI来遮蔽这个后置软件错误。

兼容修订只使用历史已存在的`load_system`及其binary/物理DOF primitives：已通过
public的行沿用原reader；被拒的行仅在11导出全部闭合时暴露诊断数据，仍要求原
public通过才可接收。prepare提前核历史API，控制包含不具新接口的legacy namespace、
原失败不变、缺导出和改payload拒绝。新源码仅用于后续独立离线重放；不修改旧SDK、
原native状态、数值源、输入或阈值，后审通过也不把整批原生失败改写为成功。

独立后审已通过全部691个原件SHA、SDK的8个与APP的23个Git源文件、实际历史API、
26份同计算节点库快照及12组launch/cleanup/输入/完整frozen导出。18个同P全图对照
与12个跨P同法对照，合计30对/120个own/cross原目标真残差全部通过；最大J系数
差8.88e-16，RHS差0。细系统始终5705自由度。实际计算节点为i02r2n05，三档均为
2145粗自由度。原scontrol为FAILED/NonZeroExitCode而ExitCode字段为0:0，按原样
保存，不能据单个code字段改称成功；原outer false及1008B AttributeError也不改。

| P | 方法 | 迭代 | ready/setup 秒 | 完整首次 KSPSolve 秒 |
| --- | --- | ---: | ---: | ---: |
| 1 | RAS | 25 | 0.403606643 | 0.190523113 |
| 1 | .25R | 3 | 2.108642798 | 0.193443434 |
| 1 | .50R | 3 | 1.959426757 | 0.191870943 |
| 1 | 1.00R | 3 | 1.972689155 | 0.194925169 |
| 2 | RAS | 25 | 0.391311991 | 0.217327863 |
| 2 | .25R | 3 | 1.783516141 | 0.314347613 |
| 2 | .50R | 3 | 1.695606985 | 0.305465523 |
| 2 | 1.00R | 3 | 1.665865333 | 0.262371940 |
| 4 | RAS | 25 | 0.340987128 | 0.225240238 |
| 4 | .25R | 3 | 1.188215397 | 0.284008039 |
| 4 | .50R | 3 | 1.220399947 | 0.281857989 |
| 4 | 1.00R | 3 | 1.222432108 | 0.289532843 |

原PETSc Main Stage的PCApply最大计数，RAS在三个P均为26，三个粗方法均为4；
PCApplyOnBlocks最大计数分别为26和8，来自真实event原件，不从迭代数倒推。
这里保存的是全阶段event的max/ratio/time，不是新增cycle的逐rank B/C计数，也
不是FLOP或factor次数。原8256没有该新增动作counter，精确local/coarse总数列为
未测。全阶段MatMult还含构造/诊断，不能当作仅Krylov的MatMult工作量。

在本固定小例和原精度下，.50/1R确实改善了先前测得的列支撑，却没有将.25R的
3次迭代进一步减少。三粗方法的完整solve也没有一致的退距趋势；ready建层成本
比单层大。因而可汇报“端部退距能修复支撑缺失，但求解收益依赖具体系统”，不能
把0空列或25→3次迭代直接称为加速。后续独立模态/残差分解可用这些真实J/RHS/step，
不需要重跑或改写本组结果。

完整阶段、真残差、HWM与原PETSc事件见
`experiments/ddconf/evidence/20261120/e6-retreat-pde-dawn-23296311-summary.json`，
12行原值另存同名前缀CSV。它们明确区分public数值通过、独立后审通过和原整批FAILED；
没有新的MPI/原生查询或旧SDK改动。
