# E7 最小实际组合对照

`numerics/e7_pipeline.py` 只驱动已冻结 APP9d1/NUM1839/bin2149 的公开
`run.py --experiment E7 --composition ... --frozen-export`，不修改数值源码。
固定 Y30 原 fine、coarse-on 三维粗网格、原 graph/BC、controlled_rc_graph、
GMRES30、ILU1、权重1以及 P4/单节点/TCP/NEON。三轮各含 RAS 一次、三维
additive/multiplicative、1D additive/multiplicative，总计15次；首项按
RAS、三维乘性、1D乘性轮换。每个入口都创建全新目录，失败继续保留并列入表。

`prepare` 生成15份真实公开预览、固定 argv/输入/来源与依赖闭包，不执行 MPI。
计算端 `run` 只允许实际4rank/1node、每rank2GiB、独占的既定提交，并在同一分配
中依序运行。child120s/public150s、总controller3000s/native3600s：15×(150+15)
+startup120+独立审计180+final60=2835s，余量不代表预计耗时。失败不增加原时限。
跨 session 清理沿用已审的 six-TS 有界 invoke 和冻结的 owned-process helper。

每次必须保留11份 J/RHS/step 与物理坐标导出。独立检查全部 stored CSR 行列，
包括显式零位置；再按物理自由度比较 J/RHS，检查原容差下自身及交叉 step 的真实
残差。仅允许 composition、粗空间和输出路径这些声明轴不同，不允许暗改容差、
物理或局部配置。每个成功入口还检查原公开 source/input/build/bin/dependency、
绑定与实际TCP传递证据。计算端保存主机、父 affinity、原 CPU 信息、实际 ldd 和
七库/PETSc 内容的前后闭包。这些不能取代 SDK004 的独立性能资格。

时间表分别保留 ready/setup、system assembly、完整 frozen 求解窗口和公开进程
总墙钟。linear monitor 窗口嵌套于完整 frozen 内，不相加；原 BENCH full frozen
窗口为本轮完整 KSPSolve 口径。乘性比加性多一次 local apply，因此本轮只说明
完整 pipeline 的成本/收敛差异，不把迭代下降解释为纯粗空间效应；不宣称相同 local
sweep 预算、额外周期实现或 TS/生产性能资格。历史 work7 只作为来源说明，未计入
这15份结果。

Dawn 另有独立的 `e7_dawn_math.py` 五项数学控制，复用已验8256构建与原 controlled
profile（RC graph预分配不存在/关闭），不重新构建。它与SZ的9d1/RC-on不是同一工程
profile；只比较物理 J/RHS 和原 true-residual 目标，不汇合计时。五项都是Y30/P4，
共享四真实核/8GiB，child120/public145/controller1000/native1200秒。相同粗输入下的
加性每外层PCApply一次局部作用、乘性两次为源码合同；不以迭代数推算实际累计次数。
实际PETSc、全部解析动态库、主机、绑定、原矩阵与残差各自保留，跨平台比较须在两端
原件均闭合后独立执行。

Dawn首尝试23295942在运行入口前拒绝：登录节点和计算节点的完整动态库表不相等，
五个solver入口均未启动。旧记录保留；旧检查未在raise前保存逐库实际指纹，不能据此
推断是哪一个库变化。v2明确另立 `compute-host-system-libraries-v2` 数学环境：共享
前缀中的PETSc/MPI/ScaLAPACK及其余非系统路径依赖仍须与准备阶段完整路径/内容相等，
只有既有 `/lib64/`、`/usr/lib64/` 系统库可选择计算节点的独立profile；库名称集合不许
增加或缺失。计算端第一份完整表定义该批次cohort，随后每个公开入口的前后表必须与其
逐项相等。登录/计算差异、原ldd、完整指纹和拒绝原因均先保存，再决定是否继续。
这不是跨平台或跨计算节点性能资格，也不将编译器运行库差异隐藏为同一计时组。

固定PETSc配置记录 `BLASLAPACK_LIB=-lflapack -lfblas`（配置声明），实际动态库表未见
独立fblas/flapack ELF；完整PETSc ELF SHA保持6649...。该观察不能重新证明历史静态库
归档的链接来源，且不把当前archive指纹冒充旧build见证。公开入口原PETSc配置/实际
ldd/solver依赖验收、11份导出、完整stored graph、物理J/RHS和原四真残差门槛均不改变。
