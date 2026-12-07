# RC 图预分配：下一数值 cohort 的最小资格路线

本稿只读核查，不改变活 APP4c、正式 SDK、现29行计划、容差或作业。候选 `-wk_rc_preallocate_graph` 默认关闭；仅有源码/构建成功或 generic matrix driver 通过，均不能当成真实 Wk/FEM 生产资格。

## 当前会明确拒绝新候选的地方

| 代码位置（现行源码） | 必须保留的边界 / 新包需要的精确增量 |
| --- | --- |
| `mesh_capacity_gate.py:21–40,149–180,360–376` | COHORT、build/bin、QUAL_SHA、consumer原生job2185813与六TS身份均固定旧4c/f623。只改request或QUAL_SHA不足以准入新源。新包应登记实际候选 source/num/bin/build 和独立新资格 gate种类/原生指纹；旧冻结包继续拒绝新源。 |
| `final_solver_gate.py:44–83,94–100,114–158` | request固定controlled，extra仅[]或ts3；profile与expected cohort/final plan相互绑定。新flag不能塞进旧formal的extra或借旧source字段通过。 |
| `run.py` 的 STRUCTURAL/profile_argv/solver_argv | 隔离集成源已加入结构flag保护与controlled_rc_graph_off/on固定profile合同；尚未发布新APP或授予生产资格。旧冻结APP入口不变。新生产pair用这对固定名，拒绝尾参未记录override，不沿旧ef3的extra(flag)接线。 |
| `cache_case.py` 与 `mesh_capacity_gate.protected_manifest:424–433` | 缓存映射保留原base所有profiles/methods/physics。新正式profile必须先进入新APP的base manifest，再生成新common manifest；不能改旧common输出。 |
| `large_final_audit_plan.py:88–119,264–307` | 当前声明/profile严格为controlled。新profile需要独立显式规则、新声明快照、新plan；对应transient只能用新source/profile/同P方法实际严格linear，不能借旧4c成功。 |
| `large_run_audit.py:29–38,208–240,470–475` | 新num需独立审源码后精确登记；未知源不冒称startup/TS协议已核。此flag当前也会进入physics_options；不能随手排除所有-wk_。只有已证明仅allocation的这一精确flag可新增独立construction-policy标签，原值仍全记录。 |
| `stabilized_consumer_validation.py:33–58`、`small_transient_validation.py:42–58` | 前者固定f623，后者要求已审num；不能把旧7MPI或旧六TS receipt改source字段当新运行。新生产pair是另一scope/kind，资格consumer函数也须显式适配该新scope。 |
| SDK004 observer的source-intent/输入闭包 | SDK4不要求4c这个固定commit，但外层合同与request必须换成实际新APP/source/build/bin，并保持逐源、同job、CPU/七库/主CPU覆盖等规则；不能复用旧allocation的probe。 |

建议新APP、新外部consumer SDK、新正式SDK使用封闭的已审定候选tuple，不新增“用户填任意cohort即可准入”的通道。build必须强制fresh，不能沿用923/fb1：新FEM/header即产生新num和binary。NEONa0c、PETSc48以及CPU939f只有在实际仍同字节时才可保持；这不免除每个真实solver同allocation SDK4资格。

## 可以复用什么

共同几何输入不受矩阵分配策略影响。若实际source Exodus、cache H5、DM/storage、全部BC/labels和PETSc依赖均保持，已闭合的[128,256] streaming-exhaustive几何证书可原字节复用，按新APP映射文件并核hash/闭包；无需重做37M raw oracle/转换/两P reader。generation receipt仍不能替代admission。复制路径变化应经cache_case生成新的manifest/provenance，不改旧证书内容或把几何证明称新PDE证明。

旧4c实际mesh容量可作为资源下界的历史依据，不能直接满足新source的现行容量COHORT gate。phase=mesh也不创建RC矩阵，因此即使新同P容量通过，仍未证明preallocated图/PC分解内存足够。

## 最小分层新实验

1. **新生产P4 on/off pair**：同一实际新source/build/bin、C6同bytes y30 cache与BC、RAS/原controlled，只有WK开关不同；可两边都开stage诊断cap1。两真实公共linear各保存11份exports，穷尽stored CSR结构（包括显式0位置）及全部值、物理J/RHS、四个own/cross原目标真残差、合法KSP、原件/库/cleanup。新的after_rc_graph_preallocation记录按新source语义检查，不能重用旧07的固定13条checker。
2. **建议加一个fresh旧4c baseline**，同一小输入/P4/原controlled且不开其不支持的诊断选项。候选off/on相同不能排除两边一起引入的改变；新off对fresh旧baseline的完整物理J/RHS与own/cross比较能补这一层。旧历史输出仅参考，不代替fresh。若预算只允许两run，则结论严格限制为新候选on/off等价，不称与旧4c数学相同。
3. **新source三步小TS**：图替换/typed history与多次Jacobian生命周期是本候选风险，单冻结系统不足。至少对实际启用路径执行RAS/hand/CL，优先沿现六组合Exodus/cache×3方法完整重跑，继续全部KSP/SNES、3 accepted/0 rejected/.003及原容差。源码已审的P0 metric/tau公式不变证据可以引用，但旧TS不能改头当新TS。
4. **新同P容量与首个linear**：在128/256各自新APP上fresh mesh gate，保留旧容量为历史。之后每P先RAS frozen完整J/真R，再需要的CL/hand；每个native先新的SDK4 strict probe/ROOT唯一observer。模型/profile/图策略分别分组，首次装配与重复建层成本不能与旧source盲pool。
5. **对应transient与重复**：仅新P/方法严格linear真正通过后启动其三步；失败/超时保留。早期容量证书与最终共同几何证书分层，不扩大旧29行或覆写原失败。

阶段1的有限草稿预算可沿已闭合小pair：1node4rank、core1、2048MiB/rank、exclusive、TCP/NEON；solver300s×2、public420s×2、比较180s、controller1200s、native1800s。若增加fresh旧baseline，建议另外ROOT审定controller1800/native2400，三public仍各420；这不是自动扩时或已证明足够。真实prepare必须等待实际候选build tuple和ROOT资格审查，当前不提交任何MPI/native。
