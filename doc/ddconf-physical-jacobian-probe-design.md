# 冻结 Jacobian 随机范数与跨 P 诊断设计

当前 `jacobian_probe_norm` 不能作为跨 P 的 Jacobian 等价门槛。它是本次生成的随机向量乘以 J 后的二范数，并非物理坐标模式，也不是矩阵范数。根线程报告 P128/P256 RAS 分别为 11.855541142874991、11.855368265105138；差异既不能证明 J 不同，相等也不能证明 J 相同。所报告的 RHS 范数约 0.405884835259 相同，同样只是一项标量一致。本次只读任务没有重新取这两个 solver raw，因此这些数值在证据摘要中标为根线程提供，未伪造两份 raw 的指纹。

## 当前源码确定的含义

实际 APP4c 的 `src/fem/ns_exo_overlap_test.cxx` 为 238205 字节，SHA256 `36d297eb717af8a4e3b279fd7ea0b8516c83778dc65a01a1fd0cfc95920f71cf`，属于已审 f623 数值闭包。

| 位置 | 实际动作 |
| --- | --- |
| `BenchFrozenSystem:4586` | 固定 `t=dt/2`、`shift=2/dt`。 |
| 4593–4604 | 复制同布局向量，组装 RHS 与 J。 |
| 4607–4609 | `PetscRandomCreate(comm)` 后直接 `VecSetRandom(probe,random)`；没有坐标投影、显式设 seed、`SetFromOptions` 或归一化。 |
| 4610–4614 | 输出 `||J probe||₂` 与 `||rhs||₂`。 |
| 4634–4638 | 之后才进入完整 KSPSolve 计时窗口。现有随机 MatMult 已在该窗口之外。 |

当前与已安装 PETSc48cd prefix/arch 匹配的候选源码给出以下机制：

| PETSc 文件 | 行号 | 机制 |
| --- | --- | --- |
| `src/sys/classes/random/interface/randomc.c` | 406–424，尤其416–422 | 取 communicator rank，默认 seed 为 `0x12345678 + 76543*rank`，默认类型为 rander48。 |
| `src/vec/vec/interface/vector.c` | 1398–1422 | 当调用者已经传入非空 random context 时，跳过内部 Create/SetFromOptions 分支。单加 `-random_seed` 不能当成此调用已采用该选项的证明。 |
| `src/vec/vec/impls/mpi/pbvec.c` | 480–484 | MPI Vec 的 setrandom 指向 `VecSetRandom_Seq`。 |
| `src/vec/vec/impls/seq/bvec2.c` | 111–118 | 按本 rank 的 local Vec 长度与存储顺序写随机数。 |
| `src/sys/classes/random/impls/rander48/rander48.c` | 35–46 | 用该对象 seed 初始化对象内部状态。 |

这些 PETSc 文件的完整 SHA 和原字节归档见 `experiments/ddconf/evidence/20261120/frozen-jacobian-probe-source-review.json`。没有不可变的完整历史 PETSc 编译输入清单，因此不把当前候选源码全文等同于已经证明的历史构建源码；运行时也没有打印 random 对象类型/seed。本结论的核心是 APP 本身没有定义跨分区固定的物理向量。

同一个物理 DOF 在不同 P 或分区下可能落到不同 rank、不同 local offset，从而得到不同的随机值。即使理想情况下 `J_P=Π_P J_phys Π_Pᵀ`，不同的 `probe_P` 也不满足物理重排后的同一向量关系。因此 `||J_P probe_P||₂` 不必相同。只固定 seed，甚至改为 global-ID 随机数，也不能解决随网格编号变化的物理配对问题。

## 待实现的最小坐标模式

以下为设计，未改 C++、未执行新 MatMult/MPI。应在独立诊断仪表分支上显式开启，并生成新的源码/二进制身份，保持当前正式 APP、profile 和容差不动。

冻结相同输入的包围盒与坐标单位，定义 `ξᵢ=(xᵢ-aᵢ)/(bᵢ-aᵢ)`。`a,b` 取同一个冻结小配置，不能由每 rank 自己的局部包围盒决定。模式值只依据 `(物理坐标, velocity/pressure component)`；不得使用 rank、global ID 或遍历顺序。建议首批六个模式：

| 模式 | 解析 nodal generator（其余分量为0） | 用途 |
| --- | --- | --- |
| P0 | `p=1` | 压力块与边界耦合；不预设常数压力属于 nullspace。 |
| PA | `p=ξ₁+2ξ₂-3ξ₃` | 低阶压力梯度及坐标/field 配对。 |
| U1 | `u₁=1+0.1 sin(πξ₂)` | 速度分量及自然出口响应。 |
| U2 | `u₂=1+0.1 cos(πξ₃)` | 独立速度分量。 |
| U3 | `u₃=1+0.1 sin(π(ξ₁+ξ₂))` | 独立速度分量。 |
| MIX | `u=(sin(πξ₁),cos(πξ₂),sin(πξ₃))`，`p=sin(πξ₁)cos(πξ₂)+ξ₃²` | 混合块响应和一个非仿射模式。 |

必须按实际 P1 section 的**自由 DOF**赋值，速度 essential 约束的扰动为0；不把解析非零边界值重新注入被消去的 DOF。这是光滑解析 nodal generator 在实际齐次约束空间的投影，不宣称投影后在不规则 Dirichlet 边界仍具有同一解析光滑延拓。三个速度模式允许自然出口非零，避免只用内部 bump 完全漏掉 RC 通量外积。可另加一个冻结内部球的光滑 bump 作 FEM 内部响应对照，但不替代出口敏感模式。

模式的速度/压力幅度必须在配置中分别明确为代数 DOF 单位；不把混合二范数解释成有物理量纲的能量范数。可参考当前 `DdconfTransferExportDofs` 的 coordinate/component 配对逻辑（2671起），但新模式不调用其全向量文件导出路径。

## 小输出与比较口径

每个模式生成 `v_k` 后，在**同一个已经组装的冻结 J**上执行一次 `y_k=Jv_k`。输出模式定义 SHA、实际 P/各 field 自由度、`||v_k||₂`、`||y_k||₂`、按 u/p 分块的范数与有符号和。再输出六个测试向量的双线性矩 `v_iᵀJv_k`，只有36个标量；它们提供方向信息，避免只看非负范数。

可从冻结几何中预先选最多64个 `(坐标精确值,component)` 的自由 DOF，核对每项有且仅有一个 owner，输出这些点上的 `Jv_k`，而非按 global ID 取点。坐标/field 缺失、重复 owner、约束类型变化必须显式报错，不能 nearest 替代。此抽样仍不是全向量逐值等价证明。

运行只需复用两条工作向量，不保存六条完整 image；36个矩可重建小模式或分批处理。N=23151328 时两条 double Vec 的 aggregate 存储约370MB，按 P 分摊；这是额外内存设计估算，不是实测。所有诊断耗时单独报告，不混入原完整 KSPSolve 时间，不导出 GB 级 J/向量。

先在现有 tiny、1/2/4rank、Exodus/cache 上用可导出的物理重排矩阵验证模式配对和 MatMult，沿用既有小矩阵 `rtol=1e-11/atol=1e-12` 参照，不改原真残差 target。添加明确改变一个已命中矩阵项、交换分量、使用 local-bbox、遗漏约束/owner 的反例。大型标量归约的比较容限应在看大结果前单独声明并依据浮点归约误差评估；失败保留并定位，不能看到差异后放宽。

这些模式只能约束少量方向；即使所有模式、矩和抽样都相同，也不能证明2300万维矩阵完全相同。其定位是跨 P 的低成本一致性诊断。任何模式不一致也应先区分向量配对、约束、状态/shift、装配及浮点归约，不能直接替代当前严格数值/runtime验收或宣布方法收敛失败。
