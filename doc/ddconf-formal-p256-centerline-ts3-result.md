# 原始 controlled 的 P256 中心线三步积分

job2189132已由原冻结SDK003一次finalize通过，ROOT又使用同SDK完整只读重放通过。APP仍为4c6568e / NUMf623 / binary923，未启用新的RC图预分配候选。完整原始数据1728件、30,848,247B已逐SHA归档；ROOT独立proof另作1件补充，旧archive/index不覆盖。

| 实测项 | 结果 |
| --- | --- |
| 细网格与实际自由度 | 37,563,960 tetrahedra / 23,151,328 free DOF |
| 并行布局 | 256 ranks，2 hosts × 128，单核绑定 |
| 粗空间 | 3773 graph nodes / 3772 segments / 7665 DOF |
| 时间积分 | BDF2，dt=.001，接受3步，拒绝0步，t=.003 |
| 非线性 | 4次正常norm收敛，Newton迭代4+2+5+3=14 |
| 线性 | 14次求解、合计387迭代；逐条重算原target均通过 |
| 建层窗口 | BENCH ready 1451.016120641s |
| 完整TSSolve窗口 | 4062.121685062s |
| 完成时最大rank RSS high-water | 2,123,784,192B |

当前centerline是1D Stokes beta0图粗空间，实际使用nodal速度基、lumen压力支撑；它不是中心线作为Steiner点生成的四面体粗网格。与手工3D粗空间的预算不同，不能把迭代或时间差归因于单一技术。末解范数42101105.903547458只作有限性诊断，不证明完整物理场等价或PDE精度。

14个打印IJacobian窗口、2个coarse setup窗口及各linear monitor窗口均保留在JSON/CSV中。这些窗口互相嵌套，不能相加，也不能当作独立symbolic/numeric factor次数；首个IJac与后续窗口的差异未被细阶段仪表归因。完整TSSolve是本行的时间口径，单次结果不构成伸缩比或因果速度优势。

同allocation严格硬件/7库/实际main CPU覆盖与原生SUCCEEDED0/0通过；kernel cpuset仍为unknown，采用预声明的native-exclusive替代策略。performance_qualified=true表示本行满足该运行合同的计时资格，不能推广到其它P或未运行行。原计划中的其它失败/未运行记录保持不变。

机器可读证据为`experiments/ddconf/evidence/20261120/formal-p256-centerline-ts3-result.json`及同名CSV。原始SDK一次finalize：`independent-observation-002/transient-final-001.json`，SHA7447e26fae7af028b6abfe8a57dd73ea4ce862e71c02e2cd849c37f7498a9ce4；原生JSON终态SHA b70f415d2555582d196808cea5532bd9f5ef936b03ef730e02a54f549e9820d8。ROOT独立proof SHA f9df608d73edf0ec1e6068e01323032c9f4c7b6a6f7e09e739d236f2bd58ba66。只读监测首个SSH连接断开及新唯一监测进程的恢复记录也完整保留，原job、源码与预算均未更改。
