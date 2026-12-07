# 注册 RC 图策略的生产 P4 对照

`wk_rc_production_pair.py` 使用纯 stdlib，为新的显式 solver notification 候选准备一对实际 Wk/FEM 冻结线性运行。当前 source、FEM build 与 ROOT generic admission 登记均为 `None`，**不能准备运行**。旧 ef3 源及其暂停的 harness 保留在 d14a68a/70d3c18；旧 generic2188562和独立诊断2188693均失败，不能满足新门槛。任何旧远端 APP/SDK/原件都不修改。

新发布必须显式登记一个已审 clean source、五个 FEM/header 指纹、真实 numerical/bin/build/PETSc tuple，以及 ROOT 对实际 generic1/2/4 与原生闭包独立核验后生成 admission 的固定 bytes/SHA。不给调用者任意 source/cohort/`passed` JSON 的准入通道。generic binary 独立于 FEM binary，前置按它自己的 source/build、实际两 header、PETSc48和NEON profile闭合；生产 pair 再绑定实际 FEM tuple。

ROOT admission 的 kind 为 `ns_exo_rc_registered_generic_admission`，记录实际 ranks `[1,2,4]`、native通过、candidate_headers两完整指纹、driver_build/source_index/original_native_terminal/root_independent_audit。它明确 `pde_qualified=false`、`performance_qualified=false`。prepare/check 都重新核固定 admission 内容和关键原件，不能由“诊断采集完整”替代。

两边实际使用同一新 FEM source/build/bin、同字节 C6 y30 cache/BC、E3/validation/RAS/linear、P4/单线程、multiplicative。off选 `controlled_rc_graph_off`，on选 `controlled_rc_graph`，只有被记录的图策略不同。共同保留 dt=.001、nu=.03、ILU1和全部原 KSP/SNES容差/迭代上限，均导出11份物理系统文件并开启诊断cap1。公共入口拒绝 extra 覆盖图策略；旧 `controlled + extra(flag)` 接线不用到新APP。

新增准备参数 `--generic-gate` 必须是精确登记的实际前置。其余 manifest/case/C6/profile/loader-review/执行引擎仍逐内容绑定。引擎只调用两个实际公共入口与独立 checker，不提交/查询/取消 native，不调用observer；ROOT核固定单次 submit argv 后唯一提交，无自动重试。

| 有限资源 | 数值 |
| --- | --- |
| allocation | 1node、4rank、core1、2048MiB/rank、exclusive、`!cn12062` |
| transport | `tcp,sm,self`，固定NEON；不授正式性能资格 |
| prepare | 600s |
| 每solver / public | 300s / 420s |
| comparison / controller / native | 180s / 1200s / 1800s |

on 必须真实新增 stored entries；无操作不满足本正向覆盖。日志须包含实际 solver_notification、pattern_change 的 preflight/commit，以及 after_graph/after_RC 矩阵统计。此冷 frozen RAS 在 KSPSetOperators 前装配独立 J，不能清理未关联的旧 PC；其记录也不证明 warm/TS缓存刷新。checker 按源顺序核13条off/17条on边界，拒绝缺行、重复、未知handler、假commit、未知scope、NaN和不合法计数。MatInfo和进程历史 HWM各按原口径，不跨header replacement用malloc差值解释性能。

数值检查穷尽全部 stored CSR 行列键，包括显式0，比较所有物理J值/RHS，并独立算四次own/cross原目标真实残差。11文件、约束与公共原件/输入/源码/库/cleanup全部要通过。finalize还要求同job真实 SUCCEEDED0/0和原引擎/原checker成功。即使通过，仍只是小RAS首回调门槛；新source六组真实小三步、同P容量与正式运行另验，不推断旧4c数学全等、P128/P256、TS或提速。

51项实际Windows有界控制覆盖完整stored图反例、新通知边界、固定generic前置与终态闭包。全部为明确的开发fixture，0MPI/0native/query。首次控制运行有一条“foreign source”fixture因与合成baseline都用全0而未构成反例，原结果保留；改为不同合成source后51项通过，不涉及实际资格数据。额外旧4c fresh baseline须另审实际执行和预算；新on/off相同本身不证明两边共同未改变旧算法。
