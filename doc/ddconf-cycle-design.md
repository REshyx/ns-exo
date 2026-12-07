# E7：按真实工作量比较粗校正、光滑器与分解复用

原设计以集成提交 `a48e6b977f4dec5a62349817ddec1fcf3e934cdf` 为基准。下文源码行号、已有行为和拟议接口均以该版本为准。2026-11-20 的实现增加了双局部周期、关闭后扫的粗校正和逐进程实际动作计数。Dawn 作业 23296112 在同一份 Y30 冻结方程上完成八项对照，28 对矩阵与右端完全相同，112 次独立真残差回代通过。三维先局部后粗校正用了 5 次 GMRES、6 次局部求解，增加后扫后分别为 4 次、10 次。单层 RAS 从单扫换成双扫，迭代由 23 减至 15，局部求解由 24 增至 32。作业 23296039 保留首次失败记录。两次作业均采用物理 RC 出口并关闭出口稀疏图预分配。[当前实现、计数和完整实验条件](ddconf-cycle-controls-pilot.md)

首轮 E7 要回答两个分开的量：同一个 local sweep 预算下，粗校正改变了什么；达到同一真残差所需的完整成本是否降低。当前 multiplicative 每次 PC apply 做两次 local apply，RAS 做一次。因此迭代数下降不能全部归因于粗空间，也不能用迭代数代替总工作量。

## 1. 从源码可确认的现状

行号属于上述提交，后续实现时以函数名和提交共同定位。

| 文件、函数、行号 | 已核实的行为 | 对 E7 的含义 |
| --- | --- | --- |
| [centerline_pc.cxx](../src/fem/centerline_pc.cxx#L1206)，`CenterlinePCApply`，1206–1259 | 先 `inner`；乘性时对剩余残差作 coarse，再对新残差作 `post ? post : inner` | 当前乘性是 pre→coarse→post；缺少 post-off 和 RAS×2 枚举 |
| 同文件，`ClApplyCoarse`，1173–1188 | 3D 用 `E^T`，物理 1D 用 `Rt^T` 并清零出口速度 RHS；随后粗层 `KSPSolve` 和 `E` 延拓 | 一次 coarse apply 包含限制、粗解、延拓；1D 不能统一写成 `E(E^TJE)^{-1}E^T` |
| 同文件，`CenterlinePCAttachKSP`，1262–1298 | 保存原 local PC，外包 PCSHELL；无独立 post 时复用 inner 对象；显式 `bench_post_ilu_levels` 才创建另一 PCASM | 两次 apply 不等于两套 factor；显式同填充阶仍可能是两套对象 |
| 同文件，`ClSetUpPostSmoother`，1085–1135 | 检查 pre/post 的 outer/inner IS 相等，检查 ILU，再设置 post 填充阶 | 已有同子域检查；它不提供关闭 post 的功能 |
| 同文件，`CenterlinePCSetUp`，1141–1161 | 向 inner/post 传递当前 A、P；Galerkin 分支更新 `E^TPE` 并设置粗求解器 | coarse 使用 PC 的 P；当前冻结实验 A=P=J。不能在一般情形把 P 偷换为 J |
| 同文件，`ClSetCoarseSolver`，269–290 | 默认 PREONLY+LU+MUMPS，随后 `KSPSetFromOptions` 可覆盖；每次被调用时 SetOperators/SetUp | 默认配置是固定直接粗解；实际选项仍须保存和检查 |
| 同文件，`CenterlinePCSetTimeStep`，423–444 | 非 Galerkin 1D 在 dt 或出口 tangent 改变时销毁 KSP/A/粗向量并重建 A | 物理 1D 的 factor 可能跨 fine-Jacobian 更新复用；dt/RC 变化时失效 |
| 同文件，`CoarseMeshPCCreate`，294–316；`CenterlinePCCreate`，873–927 | 3D 要求 weight>0；1D 允许 weight=0，但构造图、算子和传递仍会发生 | weight=0 不是通用、真正免建层的 coarse-disabled 控制 |
| [ns_exo_overlap_test.cxx](../src/fem/ns_exo_overlap_test.cxx#L3513)，`CreateMesh`，3513–3559；主流程 4953–4966 | 加载/生成 coarse 在 CreateMesh 中已发生；之后才构造 coarse PC | 只在 Apply 中跳过粗解，不能省去离线/在线建层成本 |
| 同文件，`BenchFrozenSystem`，4530–4590；`BenchLinearStart/End`，4447–4525 | frozen 包住完整 KSPSolve；linear monitor 使用 KSP pre/post 回调；compare 先共享 setup，再按 additive→multiplicative 顺序求解 | cold setup、warm compare 和 monitor 时间是不同口径 |
| 同文件，主流程 4955–4958 | 只取一次 `DMGetCoarseDM`，构造一套 E、A0 和粗 KSP | 本方案是两层；生成多个 DM 层不等于已有递归 3+ 层周期 |

`-bench_composition` 当前只有 additive/multiplicative/compare（1453–1459）。NS 的 `SolveNS` 在 4763–4765 设置乘性状态；steady 路径 `SolveSteadyFEM` 在 4164 直接 Attach，没有同样的 setter。新的显式 cycle 解析应在统一 Attach 前落实，分别验证两条路径，不能据 NS 的行为推断 steady 已支持全部枚举。

`bench_post_ilu_levels` 目前还要求 multiplicative、DM-based ASM、非负填充阶（1281）。它不能作为 additive/no-post 的通用 overlay。`-bench_composition compare` 初始状态也不是 multiplicative，不能假定它与独立 post 选项任意组合均可运行。

## 2. 周期的代数定义与每次 apply 的工作量

令 J 为本次固定线性系统的算子，B 为一次 pre RAS，D 为一次 post RAS。下式中的 C 已包含固定权重 ω。

- 3D Galerkin：`C = ω E (E^T P E)^{-1} E^T`。固定 profile 中 P=J。
- 默认物理 1D：`C = ω E A_cl^{-1} Q Rt^T`；Q 将 `outlet_u` 对应粗 RHS 置零。`Rt` 在源码中存成 fine×coarse，限制实际使用其转置。压力限制与延拓基不同，见 `CenterlinePCSetupTransfer` 1045–1056。

对输入残差 r，每次 PC apply 从零修正开始，目标动作如下。B、D、C 均在一次 KSPSolve 内固定。

| 周期 | 修正 `M r` | local apply | coarse apply | 额外 fine J matvec | 当前状态 |
| --- | --- | ---: | ---: | ---: | --- |
| RAS | `B r` | 1 | 0 | 0 | 原生已有 |
| RAS×2 | `[B + B(I-JB)] r` | 2 | 0 | 1 | 待实现；不是 `2Br` |
| additive | `(B+C) r` | 1 | 1 | 0 | 已有 |
| pre+coarse | `[B+C(I-JB)] r` | 1 | 1 | 1 | 待实现 post-off |
| pre+coarse+post | `[B+C(I-JB)+D(I-JC)(I-JB)] r` | 2 | 1 | 2 | 当前 multiplicative |

计数不含 outer Krylov 自身的 J matvec、传递矩阵乘、额外诊断和 local 子域内部可能的工作。每次 coarse apply 还应单独计数一次 restriction、一粗解、一 prolongation；物理 1D 另有 RHS assembly。

独立的顺序校验是误差传播：完整乘性应满足 `I-MJ = (I-DJ)(I-CJ)(I-BJ)`；pre+coarse 去掉左侧 post 因子；RAS×2 对应 `(I-BJ)^2`。这些矩阵一般不交换，测试不能只用对角 J 或取所有算子相同来验证顺序。

还需保留两个现有例外，避免表格变成假计数：

1. `centerline_diagnostic` 在每次 setup/reset 后前两次 apply 增加 `Jc` 和 norm/dot 检查；它不改变固定权重，但会增加工作（1220、1235、1242）。性能主矩阵关闭该项，诊断单独计数。
2. `centerline_residual` 使用 `r1=(I-JB)r`、`c=C_unweighted r1`、`α=ω Re((Jc)^*r1)/||Jc||²`，小分母时取零；返回 `Br+αc`。这是依赖 r 的动作，不能作为上表的固定线性 additive。它需要两个额外 J matvec 和归约，且源码禁止与 multiplicative 同开（1167）。

1D 的 weight=0、multiplicative=true 在代数上可退化成带 post 的两次 local 修正，但源码仍调用粗解并做两个 J matvec；additive weight=0 虽提前返回 B，建层和 setup 也已发生。两者均不能充当 E7 的免粗层成本对照。

“同 sweep 预算”先按每次 PC apply 分组：RAS/additive/pre+coarse 为一 sweep；RAS×2/完整乘性为两 sweep。求解达到同一真残差时，另报实际累计 local/coarse apply、matvec、分解和总时间。不能把每周期预算相同解释为整次 Krylov 求解工作量相同，也不能假定 PC 调用数必等于迭代数。

## 3. setup 与 factor：必须区分的三种复用

### 3.1 当前 linear monitor 不是统一的纯迭代窗口

本次只读检查 SZ 的 PETSc 安装源码 `/home/share/nsls_chenrl/ns-exo-port-20261119/software/petsc`：`petscversion.h` 标为 3.25.3、release=0；实际运行库身份继续以对应 build/runtime receipt 为准。

- `itfunc.c` 854–855 在 `KSPPreSolve`（872）之前调用 `KSPSetUp` 和 `KSPSetUpOnBlocks`。
- `PCSetUp_ASM` 在 `asm.c` 398–407 创建/更新 local KSP 的 operators/options，真正 local KSP setup 在 `PCSetUpOnBlocks_ASM` 410–422，或 `PCApply_ASM` 内的 local KSPSolve（459–460）。
- 当前项目的 Shell 只注册 SetUp/Apply（1292–1293），没有转发 setup-on-blocks。PETSc `PCSetUpOnBlocks` 在无对应操作时直接返回（`precon.c` 1148–1157）。

因此原生 RAS 的 local block factor 可发生在 `BenchLinearStart` 之前；Shell 内的 inner/post factor 则可能延迟到首次 apply。当前 `BENCH linear wall_s` **不能跨方法统一称作纯 iteration 成本**。首轮主对照的 `BENCH frozen wall_s` 包住完整 KSPSolve，仍涵盖这些工作；不能把两者再相加。

拟实现时在 Shell setup 内完成 inner 和实际存在的独立 post 的 `PCSetUpOnBlocks`，并以事件核实已完成 factor；将这一改变冻结为新 source/cohort。RAS×2 的 local-only Shell 也走同样 eager setup。旧数据及当前 v6 不热改。

### 3.2 pre/post 共享对象与跨 Jacobian 复用不是一回事

| 策略 | 合法条件 | 需要证明的成本 |
| --- | --- | --- |
| 同周期 pre/post 共用一个 PC 对象 | 同子域、同 operator generation、同 local KSP/PC/填充/shift/ordering 等配置，D=B | 两次 apply、一套 local factor；不能再创建/重复 setup 一个 alias |
| 两个对象、同配置同填充 | 明确要求 separate，保留同 IS 检查 | 动作应近似相同，但通常是两套 local factor 和内存；实际次数由事件确认 |
| 只复用 symbolic/存储 | 图结构及后端条件允许；新矩阵值仍做 numeric 更新 | `MAT_REUSE_MATRIX` 本身不证明 numeric factor 被复用 |
| 跨不同 J 保留旧 numeric factor | 单独声明为 stale-PC 策略，禁止冒充已更新因子 | 质量和成本另作实验；首轮 MVP 不增加该策略 |

3D 的 `CenterlinePCSetUp` 每次实际进入时走 Galerkin 更新分支，再调粗 KSP setup；是否重用 symbolic、是否重新 numeric factor，要读事件，不能按函数调用数推断。默认物理 1D 在 dt、RC tangent、ν、几何不变时可保留其粗 KSP；fine J 的对流项变化不自动改变物理 A_cl。当前 dt/RC 失效条件由 423–444 明确实现，tangent 更新入口见 NS 的 4373–4379。

post 填充阶在 `PCSetUp(post)` 后设置（1094→1128），但这**不必然意味着先做错阶 factor 再重做**：ASM 此时可能还未分解子域矩阵。实际 PETSc `PCFactorSetLevels_Factor`（`factimpl.c` 122–133）仅在 sub-PC 已 setup 且 levels 改变时 reset 旧因子。新设计应在 eager block setup 前确定填充阶，计数并区分首次延迟 factor 与真正的 reset/rebuild；不能把二者混称为 ILU(k) 自身成本。

## 4. 最小接口与改动边界（均待实现）

建议下一分支 `codex/ddconf-cycle-controls` 只增加以下结构接口，不先做任意 sweep 数或递归层数。

| 拟新增接口 | 语义与检查 |
| --- | --- |
| `-bench_cycle ras|ras2|additive|pre-coarse|pre-coarse-post` | 直接对应第 2 节五个公式；ras/ras2 内部定义 coarse_enabled=false |
| `-bench_post_factor reuse|separate` | 仅两次 local 的周期有效；reuse 要求 post 配置等于 pre，否则拒绝；单 sweep 周期不创建 post 对象 |
| 现有 `-bench_post_ilu_levels k` 的严格合同 | 只允许 separate 且周期确实有第二次 local；填充在 block factor 前落实；同 k 也可刻意 separate 作成本控制 |
| `-bench_cycle_stats` | benchmark 中默认保存逐 solve/lifetime 两套计数、参数和对象复用身份；不能用诊断 applications 代替统计 |

RAS×2 的第二次 local 在代码/统计中记 post 角色，但不需要粗层。默认 reuse；若需要另一个填充阶，可显式 separate，作为额外实验而非主同预算基线。

不新增一个可与 cycle 矛盾的 weight=0/coarse-off 快捷方式。真正 coarse-disabled 必须满足以下合同：

1. 在 `CreateMesh` 的 coarse load/ParMMG 前解析 cycle；local-only 不加载 coarse/graph，不建立 coarse DM、E/Rt/A0/粗 KSP，也不做 coarse factor/solve。
2. 公共入口 `--method ras --cycle ras2` 仅携带 fine/BC；与 local-only 冲突的 coarse 输入、ParMMG、post/coarse weight 选项应明确拒绝。不能静默忽略选项再把已花的成本删除。
3. 现 Attach 要求 E（1269），故需一个可无 coarse context 的 local-cycle Shell，或将现 context 的“有 coarse”条件显式化；不能为了复用 Attach 先假造 E。
4. fine 分区/overlap 不能随 skip-coarse 偶然变化。首轮排除 `mesh_coarsen_serial_first`/`mesh_repart_both` 等会改变 fine 分区的组合；对照必须核对 fine layout、ASM IS、J/RHS。必要时重放同一冻结 fine 系统。

C++ 最小触点：`AppCtx/ProcessOptions`（cycle 解析）、`CreateMesh`/主流程（是否构造 coarse）、`centerline_pc.hxx/.cxx`（可选 coarse context、枚举 apply、post 所有权、eager blocks 和统计）。独立 post 仍保留现 IS 等价检查；使用单独选项前缀/对象选项副本设置 post 参数，不能临时污染全局 PetscOptions。保留原 pre 的子域设置，再只覆盖声明的 post 参数，并检查实际解析结果。

公共入口随后增加结构化 `--cycle/--post-factor`，纳入 argv、run identity、manifest 和 campaign 允许轴；普通 `--` override 不能绕过身份。旧 composition additive/multiplicative 在未指定新 cycle 时保留原语义；显式冲突拒绝。compare 的固定顺序、共享 setup 不作 cold-start 主结果。

E7 有意改变 cycle/fill，不能放宽旧 E3 的 `comparable.passed` 规则。对 E7 另外核对同一 measured physical system、local 配置和预声明变化轴；保存独立 cycle/smoother identity。性能重复仍受实际 transport、布局、source/binary cohort 约束。实现涉及数值源码，必须重新 build/freeze 并做必要基础回归，不能复用当前旧 binary 来宣称新选项有效。

## 5. 最少应记录哪些次数和时间

| 记录 | 最小语义 |
| --- | --- |
| `cycle_apply`、`local_pre_apply`、`local_post_apply`、`coarse_apply` | 只在真正调用动作时增加；另区分 outer solve、PC-action 诊断调用 |
| `fine_residual_matmult`、`fine_diagnostic_matmult`、`restriction_mult`、`prolongation_mult` | 按目的分开；不能把所有 MatMult 统称 fine-J 工作 |
| `shell_setup_entered`、`local_setup_requests`、`coarse_operator_update`、`coarse_ksp_setup_requests` | 函数/请求次数，名称不冒充分解次数；带 operator generation |
| local/coarse `symbolic`、`numeric`、`solve` 的实际事件 | 分开报 pre/post/coarse，无法观察时填 unknown，不能由 setup 请求数代算 |
| `post_factor_policy`、pre/post 对象及 factor 身份 | reuse 只有一份所有权；对象 ID 仅在该 run 内用于证明共享，不跨 run 比 ID |
| transfer、local block setup、A0 update、coarse setup/factor、Krylov、验证的时间 | 不重叠窗口；完整 KSPSolve、完整过程另报，不能和内部窗口重复求和 |

实际 SZ PETSc 事件名可核到 `dlregismat.c` 194–207：`MatILUFactorSym`、`MatLUFactorNum`、`MatLUFactorSym` 等；ILU 的 numeric 路径调用 `MatLUFactorNumeric`（`ilu.c` 163），不能寻找一个并不存在的通用 `MatILUFactorNum`。事件在各 setup 阶段前后取差，检查该 build 的可用性，并保留原始 `petsc.log`。缺事件不等于次数为零。

每 rank 的 local factor 事件报告 min/max/sum 和子域数；分布式 coarse factor 的 collective epoch 与 rank-local event count 分开，不把 P 个 rank 的一次 collective factor 加成 P 个独立粗分解。reuse 的期望是每个 local 子域一套 factor，separate 同配置通常两套；精确次数应由 tiny/event 回归确认。

outer J matvec 也应观察，而非从 KSP iterations 推算。最小版本保存阶段内 PETSc MatMult/Transpose 原始总数及上述可直接计数的子项；仅在已验证的 PREONLY-ILU/PREONLY-LU 严格 profile 下，才用可审计差值得到 outer-J 数。存在内层 Krylov/其他 MatMult 时标未分解；tiny 测试可用带计数的矩阵动作代理独立核实。诊断 J probe、末尾真残差 Jx 另计，不放进每-PC理论预算。

`applications` 当前在 setup 和 SetMultiplicative 时清零（1160、1169），且只为诊断使用。新统计需 lifetime 累计和 solve delta，不能让 reset 或第二个 comparison solve 抹去第一段成本。

## 6. 固定线性 PC 与 FGMRES 的边界

固定 J/P、固定 B/D/C、固定 ω、零起始的固定系数光滑动作构成线性 PC。非嵌套、非对称、不同 pre/post ILU 阶数、乘性组合本身都不要求 FGMRES；普通 right-GMRES 可用于这一明确合同。

以下情况另开 flexible cohort：启用残差依赖 α_opt；在一次 outer solve 内更改 coarse/basis/权重/factor；内层容差驱动迭代求解使动作随 RHS/残差变化。固定内层 Krylov“迭代次数”本身也不保证线性，不能据此免除检查。PETSc 官方明确 GMRES 要求线性 PC，FGMRES 可使用非线性/变化的 PC，且只支持 right preconditioning。见 [KSPFGMRES](https://petsc.org/release/manualpages/KSP/KSPFGMRES/)。

每个 Newton/TS 线性系统之间更新 factor 是正常 setup，并不自动要求 flexible；关键是同一次 KSPSolve 内是否固定。FGMRES 也不替代“固定线性系统 J”的要求，不能用它掩盖同一 solve 中无声明地更换 J。

实际 local/coarse KSP 类型、PC 类型、子域、fill、shift、guess 与 reuse 设置须从解析后的对象/选项输出核实。默认 PREONLY 的动作是一次 PC apply，不是按 rtol 迭代收敛；见 [KSPPREONLY](https://petsc.org/release/manualpages/KSP/KSPPREONLY/)。外层验收始终使用独立真残差，不能把内层 PREONLY 的 reason 当作 PDE 已收敛。

## 7. 先实现哪些测试（本轮尚未执行）

### T0：tiny 显式矩阵的 PC 动作

将 cycle 组合与 FEM/几何分离出一个小测试接缝，注入可数的 B、D、C 动作；这不是把 mock local PC 称为 RAS 科学实验。使用例如：

```text
J = [[ 4, 1, 0, 0],     E = [[1,0],
     [-1, 3, 1, 0],          [1,0],
     [ 0,-1, 3, 1],          [0,1],
     [ 0, 0,-1, 2]]          [0,1]]
B = diag(1/4,1/3,1/3,1/2)
D = (1/2) B  # 非复用顺序测试；复用测试另取 D=B
C = E inverse(E^T J E) E^T
```

用独立 `fractions.Fraction` 稠密代数从第 2 节闭式构造 M_expected，不复刻生产 apply 的分支顺序。对所有基向量 e_i 调生产 PCApply，拼出 M_actual；检查矩阵相对误差 ≤1e-12，并独立检查 `I-MJ` 的因子式、零输入、固定 seeded 线性组合。J/B/C 不交换，能抓到错误的 coarse 输入残差、顺序、漏 post 或 `2Br` 冒充 RAS×2。阈值在实现前固定，后端有条件数问题时先更换预先定义的良态 fixture，不能为失败事后放宽。

五个周期的动作计数必须与第 2 节逐项相等；RAS/ras2 的 coarse 工厂/动作设成调用即报错的 poison，保证没有隐藏 coarse 创建或求解。nonlinear α_opt 测试使用另一 fixture，寻找确定的非加性反例并要求普通 GMRES 配置被明确拒绝或改用独立 flexible profile。

### T1：真实 PCASM 的 setup/factor 和共享语义

小稀疏矩阵、固定子域，MPI ranks=1/2/4 各核查：原生 RAS 与新 ras Shell 的动作一致；ras2 与独立 `2B-BJB` 一致；shared 与 separate 同阶的 PC 动作相等，subdomain IS 相同，而对象/事件数符合声明。mixed-fill+reuse、单 sweep+post 参数、local-only+coarse 参数均应早期拒绝。

按 fresh setup→重复 apply→同 J 再 solve→相同稀疏图但新值 J2→图变化，逐段读取实际 factor 事件。shared 每次只维护一套更新的因子；separate 更新两套；重复 apply 不应偷偷 numeric refactor。symbolic 是否复用按后端实测，不能为所有 LU 包写死同一数量。验证 eager block setup 后首个 apply 不再承担未完成的 local factor。

1D 另测 fine J 改变但 dt/RC 不变时 coarse factor 保留；dt 或 RC tangent 改变后重新建层/分解。3D 验证 Ac 数值等于独立 `E^T P E`，新 P 数值确实传入；矩阵存储复用不允许留下旧 Ac。测试要区分 setup 请求与真正进入 setup 的次数。

### T2：同一 J/RHS 的求解与基础回归

先用 tiny nonsymmetric 系统求解，再用一个新的 ns-exo 小型冻结系统。所有周期使用相同初始猜测、right side、restart、rtol/atol/max-it、local 子域与物理状态，分别独立运行；至少对照全向量解和 QoI。保留现 `BenchLinearEnd` 的 `||b-Jx||≤(1+1e-6) max(atol,rtol||b||)` 与正常 reason，不能用较小估计残差替代。

新选项默认关闭时要复现原 additive/full-multiplicative 动作；`BENCH_MESH` 不能意外建立新 PC。完成代码变更后重做相关 E0/E2 以及 serial/parallel PC action，随后才进入正式 E7。1D/3D 两类粗算子都要覆盖，不能只测一种后宣称通用。

## 8. 可执行的最小 E7 矩阵与解释顺序

第一阶段固定一个小型 fine 系统、一个 coarse 输入和 P、ILU(1)、固定 ω=1、无 residual/diagnostic，运行五周期，各三次有效独立计时。优先使用新的同 PLC/同域输入；若暂用已有 y30 不同表面粗输入，只能作固定映射下的 cycle pilot，保留投影统计，不称同域粗空间验证或边约束消融。

第二阶段只对完整乘性增加四个配置：同阶 ILU(1) separate、同阶 ILU(3) reuse、同阶 ILU(3) separate、pre(1)/post(3) separate。ILU(1) reuse 已在第一阶段，合计九种唯一配置；不做五周期×全部 fill 的无效全组合。首先比较同阶 shared/separate 的动作和成本，再讨论填充阶。固定 coarse 时才可把 cycle 差异解释为组合机制。

最后从新 ns-exo 轨迹固定 startup、收缩、舒张各一 J/RHS，并选一小段连续系统，测 cold setup、每次更新、累计 online time 和内存。默认物理 1D 与 Galerkin coarse 的长期 factor 复用，先在最有解释力的两周期上比较。所有失败、重试计入累计成本，只有达标 solve 才用于收敛速度比较。

先画误差/真残差对累计 local apply、coarse apply 和实测时间的曲线，再画不重叠的 setup/factor/solve 堆叠。若完整乘性胜过 RAS、却不胜过 RAS×2，则首要解释是第二个 local sweep 的贡献；若 pre+coarse 已达到同样削减而 post 无收益，则可以节省第二个 sweep；若迭代减少而完整时间增加，则报告粗校正的适用规模和复用次数，而不是只展示迭代优势。跨状态和粗空间的因果结论仍需后续实验，本文没有声称已经实现或验证 3+ 层多水平方法。

## 9. 本次源码核查的外部证据身份

除上表项目提交外，实际 SZ PETSc 只读文件 SHA256：

| 文件（均相对上述 software/petsc） | SHA256 |
| --- | --- |
| `src/ksp/ksp/interface/itfunc.c` | `3212f74aad6ec0241e3298ca368aa831d0eb1719da81edf41904b2268818d834` |
| `src/ksp/pc/interface/precon.c` | `372439e11191e9d46703997205f88ec774772ccf6ceec4d0f0bc762099c51b91` |
| `src/ksp/pc/impls/asm/asm.c` | `301f3ba7ef6fc713d175721d36e2d380384d41d1771abc832eb08e194b4b446b` |
| `src/ksp/pc/impls/factor/factimpl.c` | `54a2a730038a8cecbb338e72956739fbae2eebbfa59d231f82441e990c166114` |
| `src/ksp/pc/impls/factor/ilu/ilu.c` | `d0ed5d78eed3623a382fead3eec3df64c7eaab6207d89dd4c01db955f36a0bdf` |
| `src/mat/interface/dlregismat.c` | `b29c0c30a68300a24d4e2b4eee3e203977ae449c7b3c62d1b3d0ab5232b54303` |

官方在线手册用于解释方法合同，读取于 2026-11-19，显示 release 3.26.1；不能据此把 SZ 的已安装库改称 3.26.1。实现/计时细节以以上实际源码和具体 run 的库指纹为准。
