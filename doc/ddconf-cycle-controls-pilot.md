# 显式cycle：最小同local预算试验分支

本分支从Dawn已验 `8256b5b437e8d7264873ec7c9696a386649cb120` 数值来源开始，
另建source/build，不修改旧8256或SZ9d1 APP、库与结果。原无`--cycle`路径仍走原
composition实现；这里不实现TS/steady/replay、独立post填充或3+层递归周期。

公开入口新增E7线性阶段的 `--cycle ras|ras2|additive|pre-coarse|pre-coarse-post`。
ras/ras2只准`--method ras`；其余只准coarse-on或centerline。cycle自动匹配旧
composition家族，显式冲突拒绝。profile和`--`都不能暗设cycle。

| cycle | 动作（C含固定权重） | local | coarse | fine残差MatMult |
| --- | --- | ---: | ---: | ---: |
| ras | B r | 1 | 0 | 0 |
| ras2 | B r + B(r-JBr) | 2 | 0 | 1 |
| additive | B r + C r | 1 | 1 | 0 |
| pre-coarse | B r + C(r-JBr) | 1 | 1 | 1 |
| pre-coarse-post | B r + C(r-JBr) + B[r-J(Br+C(r-JBr))] | 2 | 1 | 2 |

显式周期用同一个新Shell，post复用inner对象；local-only不创建coarse对象。早期
拒绝coarse/graph/ParMMG/refine等local-only冲突，并在创建coarse PC前再核无隐式
coarse DM。粗方法保留原三维Galerkin和物理1D的限制、算子、出口RHS处理与权重，
没有将物理1D改成Galerkin。残差依赖alpha/额外诊断与独立post参数均不在本pilot中。

新Shell在setup中显式做inner `PCSetUpOnBlocks`，使R1/R2与粗Shell采用相同的
eager local setup策略。这只作用于新显式cycle；属于新数学/工程cohort。不能将它
与旧E7 hook时间直接当作相同factor阶段。setup请求计数不冒充实际symbolic/numeric
factor事件；原PETSc日志仍须保存。

每次真正成功完成Pre/Post/Coarse/FineImage调用后计数；ClApplyCoarse内部还分别
记录实际restriction、粗KSPSolve和prolongation。输出每rank的solve-delta/lifetime
原值及min/max/sum，包含started/completed以保留中断语义。公开验收要求所有实际
rank齐全、配置一致、实际调用比例、两scope与聚合一致；不能由迭代数推次数。
集体粗解的rank求和不是多个独立coarse epoch。stats报告位于完整KSPSolve计时之后。

`bench_cycle_core.hxx`是生产与独立测试共用的组合接缝。无PETSc的C++ driver注入
可计数的矩阵动作；Python `fractions.Fraction` 从闭式构造期望M及误差传播因子，
J/B/C不交换，另用D=B和D=B/2检查post顺序。4组×7输入×5周期共140个动作，局部
cycle的coarse调用设为poison，另核实际callback计数、原错误传播与无效枚举拒绝。
WSL O2与ASan/UBSan均过，最大动作差4.44e-16，预设阈值1e-12。这只证明组合接缝，
不把注入的矩阵动作称为真实RAS/粗网格或PDE验收。

后续新Dawn小分配必须先核真实PCASM、3D/1D两种coarse动作和计数，再对同Y30
八配置（R1/R2、3D/1D各add/pre-coarse/pre-coarse-post）保存完整J/RHS/11导出、
全stored graph、原真残差、ASM域与actual依赖。新source独立冻结、重新build，继续
使用原PETSc6649库与现有mux。仅小样通过才扩重复；没有P128或新大网格任务。

`numerics/e7_cycle_pilot.py`为该首次有界小分配的外部controller，数值APP固定b97，
编译记录NUM0bf7、ns_fem a445、build b459、SELF action driver470a。它先在分配中
执行真正的一进程SELF小矩阵，按完整4×4 B/J/输出重算2B-BJB，并要求R2既不同于B
也不同于2B、四次basis动作和实际计数都齐全；失败则不启动八个PDE入口。
随后八项各自走公开run.py并完整导出，原child120/public145，controller1800/
native2100。一个分配内1进程单元证明与P4物理求解是不同scope：前者是显式SELF
域、ILU0，不冒称生产DMPlex域；后者保持原controlled的几何ASM/ILU1。

该控制器复用ff63已审的有界JSON/子进程与计算节点库cohort合同，独立SDK发布，
不往b97数值APP添加源码。SELF通过taskset请求父进程实际允许集合中的一个CPU、MPI世界
大小由真实程序强制为1；不为其发布严格逐进程硬件/性能证书。八个真实P4公开
入口仍需各自完整launcher/binding/实际PETSc/原依赖验收，所有失败原样保留。

首个实际23296039在SELF setup时退出60，八个PDE入口均未启动。原117份/
2,921,482字节及全部失败stdout/stderr保留。原因在fixture：先对原PC绑定4×4 J取B，
再KSPSetPC替换为Shell后直接KSPSetUp；新PC没有继承原operators，读到局部尺寸
−1/−1的占位矩阵，向已用4×4的inner回传时被PETSc拒绝。没有新cycle Shell动作或PDE
结论。Attach前的四次reference原生ASM basis调用按已到达代码路径已完成，但失败前
没有导出B或单独计数原件，不补造缺失数据。

独立修订只在fixture的Attach之后显式关闭DM计算、重新KSPSetOperators同一个J/P，
记录真实GetOperatorsSet前后及4×4/同对象见证。生产BenchFrozenSystem原本就在
Attach之后绑定J/P，因此不改cycle core或FEM数值语句，不改变阈值、原八方法和预算。
实际安装源码显示KSPSetPC仅Reference/Destroy/赋新PC、不会迁移operators；本Dawn
版本的KSPSetDMActive是三参数bitmask API。源码观察另留SHA和行号，不冒充历史
lib6649的不可变源码清单；下一次实际公API见证和完整门槛才算修订后的验证。

修订后fresh APP固定287745a、FEM数值库存仍0bf7（源码diff确认Makefile/src/config
完全相同），重新编译ns_fem仍为a445；新build receipt202245、SELF driver5b003。
新controller只接受这个tuple，并硬核每个cycle的bound/setup_done两组实际公API
operators见证、4×4、同J/P和跨setup相同ID，之后才验作用矩阵与真实调用数。
SDK001/23296039原件不改；新attempt仍沿完全相同的方法、阈值与2100秒native预算。

修订后的实际 Dawn 作业 `23296112` 已完整通过（COMPLETED，exit 0:0，g09r3n07）。
SELF 的 R2 完整作用矩阵与 `2B-BJB` 的最大差为 `5.55e-17`，并实测其不同于 B
和 2B；绑定前、绑定后及 setup 后的公 API 见证均保留。八个 P4 公开线性入口的
细系统均为 4432 个自由度、186670 个 stored CSR 项，ASM 四个域的实际签名相同。
全部 28 对完整 stored graph（包括显式零）、J、RHS 相同，112 次 own/cross 真残差
按原目标通过；与旧 8256 RAS 的八次物理系统校准也全部通过。501 份原件共
32,655,451 字节已逐 SHA 封存，另以精确 SDK/数值 Git blob 独立离线重放。

| 方法 | 迭代 | 实际 PCApply/rank | 实际 local 总调用/rank | 实际 coarse/rank | 内部细残差 MatMult/rank | 完整 KSPSolve 秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| RAS1 | 23 | 24 | 24 | 0 | 0 | 0.132329288 |
| RAS2 | 15 | 16 | 32 | 0 | 16 | 0.140337727 |
| 3D add | 10 | 11 | 11 | 11 | 0 | 0.161714189 |
| 3D pre-coarse | 5 | 6 | 6 | 6 | 6 | 0.176543342 |
| 3D pre-coarse-post | 4 | 5 | 10 | 5 | 10 | 0.177590632 |
| 1D add | 30 | 31 | 31 | 31 | 0 | 0.190129865 |
| 1D pre-coarse | 10 | 11 | 11 | 11 | 11 | 0.164560310 |
| 1D pre-coarse-post | 8 | 9 | 18 | 9 | 18 | 0.176041644 |

这里的 PCApply 和各动作数直接来自每 rank 的成功动作记录，不能由迭代数推算。
一次 local 是一次全局 ASM 动作，不是一个子域的 FLOP 数；setup 请求数也不是
symbolic/numeric factor 事件数。表内只有组合接缝内部的细残差 MatMult 计数，没有
冒称整个 Krylov 与诊断过程的全部 MatMult。相同每次 PCApply 的 local 预算不等于
相同总工作：RAS2 虽少迭代，实际 local 总调用由 24 增到 32；3D pre-coarse 相对
add 的 local 总调用由 11 降到 6，1D 由 31 降到 11。增加 post 又分别变为 10 和 18。
这为下一轮规模/算子实验提供候选，不能由一个微小共享节点样本断言时间优势。

表中的完整 KSPSolve 包含首次 setup 与 hooks；原 linear hook 是其嵌套窗口，不能
相加，也不能把两者之差直接称为独立 factor 时间。ready、assembly、完整 solve、
hook 和公开进程时间均在紧凑证据中分别保留。该实验是新显式周期、RC-off 的
Dawn PETSc6649 数学 cohort，不与旧 Dawn 或 SZ 的计时混组，不授 TS/性能资格。

证据入口：`experiments/ddconf/evidence/20261120/cycle-dawn-23296112-equal-local-budget.json`。
保存了每个 PDE 最终 frozen J/RHS/step 和物理 DOF，以及 SELF 的完整 B/J/R1/R2
作用矩阵；没有输出 PDE 中间的 x_RAS、残差或单独 coarse correction，不能追溯补造。


## 显式周期与出口 Jacobian 稀疏图的联合验证

Dawn 作业 23296292 暴露了一个合并后的错误。显式周期的 shell 包含一个局部 ASM 对象。RC 稀疏图增长时，原程序无法识别这个所有者，四个开启预分配的显式周期在求解前以 PETSc 错误 56 退出。另五项导出了完整冻结系统，实际四个进程均被采到，但短求解结束时采样文件的最终发布标记缺失。原批次九项全部保留失败。修复为每个已识别的显式周期登记一次内部 ASM，含粗空间时复用现有粗空间所管理的同一个 ASM。未知 shell 仍由原错误路径拒绝。[首批失败与导出复算](../experiments/ddconf/evidence/20261120/merged-dawn-23296292-original-failure.json)

作业 23296365 的四自由度作用矩阵检查成功，控制脚本随后误读了输出标签，九项 PDE 均未启动。修正脚本后在新目录运行 23296391，沿用相同源码和相同二进制。预分配启用与关闭时，双扫 RAS 都用 15 次 GMRES，手工三维先局部后粗校正都用 5 次，一维相同周期都用 10 次。手工三维的默认完整乘性和显式完整乘性均用 4 次。九项公开求解与原生批次全部成功。36 对冻结系统逐项比较得到相同的稀疏图、矩阵值和右端，144 次自身与交叉原方程残差均通过。全部四个进程在 0.6 s 观测窗中留下实际运行样本和完成标记。此项验证针对 Y30、4,432 个自由度的功能集成，患者性能表沿用各自封存的观测窗。[控制脚本终态](../experiments/ddconf/evidence/20261120/merged-dawn-23296365-controller-failure.json) [九项成功运行与独立回代](../experiments/ddconf/evidence/20261120/merged-dawn-23296391-rc-cycle-frozen.json)
