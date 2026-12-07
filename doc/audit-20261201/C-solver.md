# C-solver 审计：3D 离散 + 外层求解器（Liu, Qi, Cai, SISC 46(1):S1–S23, 2024）

范围：论文 (2.1)–(2.6)、Algorithm 3.1、§4.1 参数、Table 12；代码 `ns_exo_overlap_test.cxx`、`bc_config.cxx`、`bc_data.cxx`（`centerline_pc.cxx` 仅在与 ASM/组合方式相关处引用，1D 粗空间本身不在范围内）。
记号：A_i = 出口 i 的面积 = |Γ_O^i|。

## 逐项对照

| 项 | 论文 | 代码（文件:行号） | 判定 | 影响估计 |
|---|---|---|---|---|
| 1. 控制方程 (2.1) | ρ(u_t+u·∇u)−νΔu+∇p=f，∇·u=0，ρ=1，ν=0.035 | 残差为 u_t+u·∇u−νΔu+∇p，ρ 已被整体除掉、全码无 ρ 输入（ns:1104-1125）；`-nu` 默认 1.0（ns:1573）、`-re` 默认 100（ns:1574,1688-1691） | 部分符合 | ρ=1 与论文一致；ν 默认值不是 0.035，必须显式 `-nu 0.035`，否则 Re 差约 28 倍 |
| 2. 出口阻力 BC (2.4)/(2.5) | p=R_i·Q_i，弱形式含 −⟨ν∇u·n,v⟩ + R_i(∫u·n)(∫v·n) | 实现为自然拖曳 f0 = p·n（ns:1331-1346），p 来自 0D 模型；Jacobian 用 rank-1 tangent 块（ns:738-745, 766-776）；默认 `-outlet_bc traction`（ns:1568） | 部分符合 | 数学上等价；但默认不是阻力出口，论文工况必须显式 `-outlet_bc rc/rcr` |
| 3. 阻力公式 R_i (§4.1) | R_i = R_total·(Σ_j A_j / A_i)^1.5 | **代码无此公式**。Rp,Rd,C,L 四个数全部由 CSV 读入（bc_config.cxx:101 表头 `outlet_index,side_set,face_set_id,Rp,Rd,C,L`，118-131 解析；ns:953-968）；出口面积只用于重心/法向（ns:1042-1046），不参与 R；`-outlet_bc rc` 还会把 Rp 强制置 0（ns:970-974） | 未实现 | 高：12 分支算例若给统一 R_i，各出口流量分配与压力全错；必须在外部按面积比算好 R_i 后填 CSV 的 Rd 列 |
| 4. 出口 Jacobian | Algorithm 3.1："analytically constructed Jacobian" | 纯电阻(RC)默认 `wkConsistentJacobian=false`，只有 RCR/RCRL+P1 才自动开启（ns:666-671,1704）；故 rc 时 ∂P/∂Q 不进 Jacobian | 不符合（默认） | 中高：论文的 RC 工况退化为拟 Newton，Newton 迭代数偏高，Table 12 的 Newton 列不可复现（需 `-outlet_wk_consistent_jacobian`） |
| 5. 稳定化结构 (2.6) | SUPG+PSPG 共用 γ1，另加 grad-div γ2 | 三项齐全：SUPG ns:1397-1407、PSPG ns:1409-1418、grad-div ns:1419-1430；γ1=τ_m ns:1281-1298、γ2=τ_c ns:1300-1309；总开关 `-stabilization` 默认 on（ns:1578,1710），banner 自述 "SUPG/PSPG/Grad-div"（ns:3936） | 符合（结构） | **不是"仅 streamline+continuity"**：代码是完整三项，与 (2.6) 同构 |
| 6. γ1/γ2 的公式 | γ1=(4/Δt²+u^TGu+36(ν/ρ)²G:G)^(−1/2)，γ2=(8γ1·trG)^(−1)，G_ij=Σ_k ∂x̂_k/∂x_i·∂x̂_k/∂x_j（协变度量张量） | 公式形式一致（ns:1294-1297, 1308），但 **G 的构造不同**：G_ij=Σ_a(∂N_a/∂x_i)(∂N_a/∂x_j)，即 Σ∇N⊗∇N（ns:1158 注释、1183 累加） | 不符合（G 的定义） | 中：参考单元上代码 G=I+11^T 而论文 G=I ⇒ u^TGu 偏大 1–4 倍、trG 偏大 2 倍、G:G 偏大 6 倍 ⇒ τ_m 偏小最多约 2.4 倍、γ2（grad-div）偏小约 2 倍；随单元形状变化，量级 O(1) |
| 7. 稳定化残差 | 含 ρ∂u/∂t + u·∇u + ∇p | R = u_t + u·∇u + ∇p，瞬态项取 TS 的 u_t（ns:1371-1379）；Δt 取自 DS constants[2]（ns:1385, 5172-5175） | 符合 | 一致；但 dt 在 setup 时冻结，TS 用 STEPOVER 截断末步时该步 τ 用旧 Δt |
| 8. Newton | 非精确 Newton + Armijo(ε=1e-4)；rtol_Newton=1e-4、atol_Newton=1e-6；max_it 未给 | SNES 全走 PETSc 默认（ns:4423-4430 SNESSetFromOptions；ns:5163 TSSetFromOptions），**全码无任何 SNESSetTolerances / -snes_* 设置** ⇒ newtonls + bt 线搜索(α=1e-4)、rtol=atol=stol=1e-8、max_it=50 | 部分符合 | 线搜索与 ε 默认值恰好一致；但 rtol 严 4 个量级、atol 严 2 个量级，另加论文没有的 stol=1e-8 ⇒ Newton 迭代数远大于论文的 ~2（Table 3–13 的 Newton 列全部不可复现） |
| 9. GMRES | GMRES(30)、右预条件、rtol=1e-4、atol=1e-6 | 无 KSPSetType / KSPSetTolerances / KSPSetRestart；走 PETSc 默认 KSPGMRES(30) + PC_RIGHT，rtol=1e-5、atol=1e-50、max_it=10000 | 部分符合 | restart 与右预条件**巧合一致**；rtol 严 10 倍（1e-5 vs 1e-4），atol 严 44 个量级（1e-50 实际永不生效，论文 1e-6 会在 ‖F‖ 很小时提前截断）⇒ GMRES 迭代数系统性偏高（Table 12 的 30/46/48 不可直接对照） |
| 10. ASM 类型 | restricted additive：(R_i^0)^T A_i^{-1} R_i | 代码不创建 ASM，靠 `-pc_type asm`；仅 pilot 路径断言 `PC_ASM_RESTRICT`（centerline_pc:1591），benchmark 要求 PCASM 且 DM 几何子域（centerline_pc:1765-1767） | 需命令行确认 | 代码无默认；np = MPI 进程数（每进程 1 个子域），分区器不改变 np |
| 11. 重叠 δ=1 | δ=1（一层单元，Fig.4） | 由网格 ghost 层实现：`-mesh_fine_overlap` / `-dm_distribute_overlap`，默认 −1→0（ns:1595-1596, 1758-1760, 3778-3781）；不用 `-pc_asm_overlap` | 不符合（默认） | 默认 δ=0 ⇒ 单层 GMRES 迭代数明显高于论文 Table 10 的 δ=1 行，两层优势被夸大 |
| 12. 子域 ILU(1) | ILU 一层填充 | 主 ASM 无 PCFactorSetLevels；只有 `-bench_post_ilu_levels` 的后平滑设层数（centerline_pc:1378），并断言两侧都是 PCILU（1370-1385） | 需命令行确认 | 需 `-sub_pc_factor_levels 1`；默认 ILU(0) 时 Table 9 的 0/1/2 三列（差 1.7 倍）无法复现 |
| 13. sub_pc_factor_shift | 未提 | 全码 0 处出现 `factor_shift` ⇒ PETSc 默认 none | 未实现/默认 | 鞍点子域矩阵 ILU 可能出现零主元；与论文无可比信息，属潜在崩溃点 |
| 14. 分区器 | METIS 或 ParMETIS | 默认不设 `-petscpartitioner_type`，用 PETSc DMPlex 默认分区器（ns:3791-3795）；仅 `-mesh_coarsen_serial_first` 强制 simple（ns:3785）；`-mesh_coarse_repart parmetis` / `-mesh_repart_both` 才用 ParMETIS（ns:1733,3214-3231） | 不符合（默认） | 子域形状/质量变差 ⇒ 单层与两层 GMRES 计数；np 仍由进程数决定，分区器只影响子域形状 |
| 15. 时间积分 | BDF2，Δt=0.005，首步隐式 Euler | TSBDF + order 2（ns:5161-5162）；Δt 默认 **0.01**（ns:1575），`-dt` 是唯一口径（ns:1693, 5166-5176）；首步自动降阶（ns:5278 注释） | 符合（结构）/Δt 默认不符 | 需显式 `-dt 0.005`；Table 12 需 0.005/0.01/0.02 三次运行 |
| 16. 最大步数/终止 | 一个心动周期 | 无默认 `-ts_max_time` / max_steps（仅 restart 时重设，ns:5275-5276）；PETSc 默认 max_steps=5000；`TS_EXACTFINALTIME_STEPOVER`（ns:5160） | 未实现（需命令行） | dt=0.005 时默认跑 25 s ≈ 31 个周期，与论文"单周期统计"口径不同，平均迭代数会被稀释 |
| 17. 入口波形 | Fig.6 脉动周期波形 + 抛物线剖面，Dirichlet u_I；1D 入口取面平均 (3.9) | Exodus 节点速度场采样（bc_data:610-625）× 常数 `-inlet_scale`（ns:1576,1694）× 分段线性时间表（bc_data:473-498）；表外**夹持**、不外推、不周期（bc_data:482-489） | 部分符合 | 超过一个表周期后入口速度被冻结为末值 ⇒ 多周期算例物理错误；表与步长不对齐时边界数据 O(Δt²)（与 BDF2 同阶，可接受）；无按目标流量归一化 |
| 18. 论文未提的额外默认 | — | `-inlet_scale` 额外乘子（ns:1576）；Pv/Pd0 外加压力（ns:1570-1572,1016）；Rp/Rd/C/L 四参数 0D 模型与 Pd 状态量（ns:888-909,1063-1064）；`-centerline_gamma` 缩放 1D 算子（centerline_pc:19,1124-1126）；`-bench_coarse_weight` 默认 1.0（纯加性，与 (3.20) 一致，但可被改成非 1）；`-centerline_residual` 残差最小化 α（默认 off） | 额外 | 默认值与论文一致；一旦被脚本改动则静默偏离 (3.20)。τ 的 dt 冻结亦属此类 |
| 19. 单元对 | P1–P1 | `PetscFECreateDefault` 的 `vel_`/`pres_` 前缀（ns:4001,4005）；开稳定化时强制 P1 速度（ns:1218 PetscCheck degree==1） | 符合 | 开稳定化即锁死 P1，与论文一致 |

## Top problems（按数值影响排序）

1. **Newton/GMRES 停止准则完全没有设置**（ns:4423-4430、ns:5163；全码无 `-snes_*`/`-ksp_*` 默认值）。实际用 PETSc 的 Newton rtol/atol/stol=1e-8、GMRES rtol=1e-5、atol=1e-50，论文是 1e-4/1e-6（两者）。论文所有迭代表（Table 3–13）的核心指标就是 Newton≈2、GMRES 30–113，这组默认值下 Newton 迭代数会显著变大 ⇒ **Table 12（30/46/48 与 2/2/3）无法复现**。修复：`-snes_rtol 1e-4 -snes_atol 1e-6 -snes_stol 0 -ksp_rtol 1e-4 -ksp_atol 1e-6`。
2. **R_i 的面积比公式缺失，且 `rc` 分支把 Rp 置零**（bc_config.cxx:101,118-131；ns:1042 只算面积不用；ns:970-974）。R_i 只能由外部预算后填进 CSV 的 Rd 列；若按"每个出口同一个 R_total"填，12 分支算例的流量分配与压力场直接错，Table 6/7 的 113/62.5 迭代数也失去意义。
3. **纯电阻出口的 Jacobian 缺 ∂P/∂Q**（ns:666-671：只对 RCR/RCRL 自动开）。论文明确用"解析 Jacobian"，此处退化为拟 Newton，Newton 迭代数与收敛鲁棒性都偏离，且与问题 1 叠加。
4. **γ1/γ2 里的 G 不是论文的协变度量张量**（ns:1158,1183：Σ∇N⊗∇N；论文是 Σ_k ∂x̂_k/∂x_i·∂x̂_k/∂x_j）。参考单元上相差 I+11^T vs I ⇒ τ_m 偏小最多 √6≈2.4 倍、γ2 偏小 2 倍。属 O(1) 常数偏差（稳定化是相容项，不改变收敛阶），但会改变 P1–P1 的压力误差常数与 Womersley 算例的绝对误差。
5. **ASM 的三个关键参数全部无默认**：δ 由网格 ghost 层给出且默认 0（ns:1595,1758-1760,3778-3781）、子域 ILU 层数默认 0（centerline_pc:1370-1385）、默认分区器不是 METIS/ParMETIS（ns:3791-3795）。论文的 δ=1、ILU(1)、METIS/ParMETIS 必须整组由命令行注入，否则"单层 vs 两层"的对比（Table 4–7、9、10）不成立。
