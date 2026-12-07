# P256 手工粗网格三步积分：原 APP4c 正式结果

作业 **2188282** 在原 source4c / numerical f623 / binary923 上完成严格受审的 controlled 三步积分。原生 SUCCEEDED、exit0/jobExit0；冻结 SDK003 的一次 finalize、独立 public audit、ROOT 独立全运行审计均通过。没有启用新的 RC 图预分配候选，也没有更改原容差/算法/期限。

| 项目 | 实测 |
|---|---:|
| fine tetra / free DOF | 37,563,960 / 23,151,328 |
| hand coarse tetra / DOF | 156,679 / 71,611 |
| 布局 | 256 ranks，2 hosts，各128核，单线程 |
| TS | accepted3 / rejected0 / t=.003，CONVERGED_ITS |
| SNES | 4次正常 norm completion，Newton合计14 |
| fine KSP | 14次，每次原真残差门槛通过，总137迭代 |
| ready窗口 | 1506.798125570 s |
| 完整 TS 窗口 | 2869.562233678 s |
| complete max-rank process HWM | 2,137,128,960 B |
| complete sum-rank process HWM | 508,472,807,424 B |

原14条 BENCH linear 均从实际 RHS norm 与原 `rtol=1e-4 / atol=1e-6` 独立重算 target，不只采用原打印的 passed。SNES 的4条 reason、14 Newton与137外KSP迭代逐项闭合；BDF2 startup 包含额外求解，不能把四次 SNES completion 改称三个 nonlinear solve。末全局 solution norm 42100913.215283148 仅为有限性/诊断，不证明完整物理场相等或 PDE 精度。

本次原日志14个 IJacobian 窗口为 `1649.039, 39.235, 40.004, 37.516, 37.808, 39.419, 39.769, 38.711, 38.765, 39.313, 39.525, 38.297, 40.420, 39.168` s。它支持进一步研究首次与后续建层成本，但未独立区分 FEM、RC 插入、扩容或其它内部成本，不能把差值归因某一因素。coarse setup、linear monitor等均是嵌套窗口，不能再加到完整 TS 时间上；这些窗口不是实际 factor/apply 次数。

原 strict runtime 通过同 allocation CPU 覆盖、预声明 class、7库 witness、固定 NEON profile、native exclusive及前后闭包。原 `performance_qualified=true` 保留，仅说明这个原 run 具备受审的计时资格；没有可由此单点推出的 speedup/scaling。kernel cpuset unknown仍是unknown，其资格采用显式审定的 native-exclusive 替代政策，未伪造kernel mask观测。

hand transfer 的剩余投影计数/距离原样保存在 compact；未做全局粗域包含证明，不能把投影直接解释成收敛优劣。纯 RAS 每次 local apply 与 multiplicative 的两个 local apply 工作量不同，当前结果也不证明等工作量粗空间收益。

证据入口：[compact JSON](../experiments/ddconf/evidence/20261120/formal-p256-hand-ts3-result.json)、[14条原真残差 CSV](../experiments/ddconf/evidence/20261120/formal-p256-hand-ts3-result.csv)。原 finalize 39039 B / `cb0652dc1c6b49d004932cd52bbf8a3c1671d108a32f398afa9579429d9d3358`，位于原 APP `runs/ddconf/submissions/transient-p256-hand-001/independent-observation-001/transient-final-001.json`；原 terminal 4768 B / `31032f8c2abfa45679a8f2a73dd0852a3d94dbc137b7bd5d1836cc6d1506ff4b` 为同目录 `native-083.stdout`。ROOT独立接受记录 64975 B / `fa9f6df18948f6d3f50f0908caa7d7c7e88c57a1a60ba1527afef044195068ef` 在该run控制目录。

归档 `ddconf-formal-linear-evidence-20261120/hand256-ts3-2188282-003` 保留本 job 完整 C/P/S 原件与有界 runtime/source/Common 元数据：1819文件，37,193,513 B，逐 SHA 回读通过；index 1009952 B / `be9b3d4e50456eaaba779b5b4a2a0806966622f45cbc9be61daad409bcbdd921`；压缩包4172191 B / `fb50770318cffa33cb069ec7a5a1f9e394df66f142151b25fe94e1cb1ffc39bd`。小 proof 的历史几何祖先仍列原 immutable FP、沿用其独立归档，未重复拷贝大 mesh/matrix/library payload。Windows/WSL 两份 proof-resolution-index 留在本地 work 归档，compact不冒称重新验证大输入。

派生归档001因把实际 list 形状的 `ranks_per_host` 当dict而停于任何raw复制前；002因递归旧 metadata祖先超过自设6000文件边界而停于索引前。两个失败原件均保留在003归档和compact；它们不是新的数学运行，也未影响原 job/gate。003采用明确当前job边界完成。整个收尾0新native query、0 observer、0新MPI/提交；原SDK finalize只执行一次。
