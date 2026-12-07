# 闭合三步 BDF2 的按步工作表

当前只重放两个已严格接受的P256原件：手工三维粗空间2188282，以及物理中心线
2189132。两者均为APP4c/FEMf623、binary923/buildfb1/PETSc48，真实完成3个接受步、
0个拒步，到达`t=0.003`。原final/native、求解日志与有效options均从显式封存索引
解析，没有读取活动路径、运行MPI或查询调度器。

| 方法 / job | 接受步 / 物理区间 | 实际SNES Newton次数 | 各次外层KSP迭代 | Krylov总数 | 打印TS监视器间隔 / s |
| --- | --- | --- | --- | ---: | ---: |
| hand / 2188282 | 1 / 0→.001 | 4+2 | 15/16/10/7/8/9 | 65 | 2211.942 |
| hand / 2188282 | 2 / .001→.002 | 5 | 10/10/8/7/8 | 43 | 404.982 |
| hand / 2188282 | 3 / .002→.003 | 3 | 7/11/11 | 29 | 252.625 |
| centerline / 2189132 | 1 / 0→.001 | 4+2 | 48/48/26/21/26/28 | 197 | 2984.756 |
| centerline / 2189132 | 2 / .001→.002 | 5 | 28/26/19/19/20 | 112 | 649.504 |
| centerline / 2189132 | 3 / .002→.003 | 3 | 19/29/30 | 78 | 427.852 |

第一接受步内有BDF2启动的两段实际SNES求解；整个三步有4段SNES、14次Newton迭代
及14次外层KSP。手工/中心线的累计Krylov数分别为137/387。每个SNES的原因、
短格式函数范数、所属KSP编号和原日志行号均保留。短格式范数仅是打印值或上界，
没有用它伪造独立的高精度SNES范数。

28次KSP均从原`BENCH linear`逐项读取RHS范数、原因、真残差和显示target，独立重算
`max(1e-6,1e-4*rhs_norm)`，要求显示target一致且真残差不超过该目标。目标随Newton
RHS变化，不是给所有求解套用第一条`4.058848e-5`。全部28条通过。
[KSP逐次表](../experiments/ddconf/evidence/20261120/p256-bdf2-closed-ksp.csv)
[SNES表](../experiments/ddconf/evidence/20261120/p256-bdf2-closed-snes.csv)
[按接受步表](../experiments/ddconf/evidence/20261120/p256-bdf2-closed-steps.csv)

## 计时归属

| 窗口 | 手工 / s | 中心线 / s | 归属 |
| --- | ---: | ---: | --- |
| 原始ready | 1506.798126 | 1451.016121 | 构造就绪，在TSSolve外 |
| 首个IJacobian打印回调 | 1649.039 | 1941.762 | TSSolve内，第1接受步/第1SNES |
| 完整TSSolve | 2869.562234 | 4062.121685 | 原`BENCH transient`计时 |
| 公共MPI进程窗口 | 4403.551466 | 5540.819292 | 原公共result.execution |
| 外层公共CLI子进程 | 4475.487245 | 5630.681034 | 原控制器记录，含公共前后置工作 |

原件没有独立的“首次完整系统装配”计时；首个IJacobian不是完整首次装配的同义词。
它已包含在第1接受步和TSSolve中。函数/Jacobian回调内部打印的时长，与其两个
TimingNote消息之间的时差分别保留，不互相替代。

每步另列IFunction/IJacobian次数和打印时长之和、KSP hook时长之和及粗层设置窗口。
这些是嵌套的诊断窗口，不拼成互斥耗时分解。`BENCH linear`是pre/post-solve hook
窗口，不是包含全部设置的完整KSPSolve；没有独立完整SNESSolve计时。粗设置窗口
次数为手工6/5/3、中心线1/1/0，保留原义，不能改写成独立数值因子分解次数。

TS间隔来自0.001s精度的打印时钟，三个间隔之和分别为2869.549/4062.112s；完整
TSSolve与之相差约0.013234/0.009685s，含初末边界和打印精度因素。每步拒步0是从
原全局非负拒步总数0推导的，没有捏造额外逐步计数器。

## 同方法跨P接线

[closed_bdf2_work_by_step.py](../experiments/ddconf/numerics/closed_bdf2_work_by_step.py)
接受带完整指纹的封存索引和原始严格final。P128终态归档后，只需将其索引描述符与
`{job_id, final}`追加到新的配置副本。现有结果没有P128占位成功，也没有跨方法时间比。

跨P配对仅对同方法启用。分组键包含完整source/NUM/binary/build/PETSc身份、profile、
物理共享配置、细系统规模、方法输入、composition/weight、实际CPU class、每host七库、
profile、MPI版本、传输与采样协议。任一不同，时间比输出null。不同构建的数据仍可
并列表述，性能组保持分开。合法配对也保留每步Newton/Krylov工作量差异和粗空间计数；
没有将不同工作量归一化掉，或据相同输入证明跨P转移矩阵逐项相同。

本轮重新核验3,547条索引记录（68,041,760 B，含共享证明的重复记录），对应3,094个
不同原始路径。对旧`p256-bdf2-work-by-step.json`的两条run进行完整投影比较，所有既有
字段，包括日志行号、每步时钟差、迭代与粗设置窗口，逐项完全相等。
Windows/WSL各31项解析、目标伪造、缺步、拒步、已验证后漂移和跨构建拒绝控制通过。

实际复放配置、完整报告、CSV和解析索引位于本地
`work/performance-evidence/bdf2-work-by-step-replay-001/`，最终输出为`output-006`。
`output-006/replay-command.json`给出精确命令，只需替换为新的空输出目录。
[指纹与完整按步原件](../experiments/ddconf/evidence/20261120/agent-platform-p256-bdf2-closed-work-by-step.json)
同时保留旧参考表的独立字节副本，供仓库后续变化后的复放。

仓库中的CSV仅将派生表的行尾规范为LF，逐字段值与本地原CSV一致；本地原CSV及其指纹保留。
