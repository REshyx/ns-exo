# 本轮新实验的证据入口

全部求解数据来自本轮 ns-exo；旧 work* 不作结果来源。原始文件路径、源码、输入、
二进制、实际依赖和调度指纹保留在各 JSON。正式数据与 validation/probe 的范围分开。

| 范围 | 审计入口 | 可使用的结论 |
| --- | --- | --- |
| szcs 基础 | [foundation](foundation-formal-v3-audit.json)、[独立 E2](formal-e2-derived-audit.json) | 稳态 MMS、受约束小 PLC、非嵌套 P1/TET4 的限定验证；含失败辅助回归与新 right 重跑 |
| Dawn 基础与跨架构 | [Dawn](dawn-foundation-v4-audit.json)、[字段比较](cross-platform-e0-dof-comparison.json) | 四项通过；同数值源的 n=3/5 MMS 按物理坐标比较，最大差约 2.22e-15 |
| 新源码 MMS | [隔离结果](new-source-mms-isolation.json)、[运行期只读对照](large-v6-mms-runtime-readonly-audit.json) | 新 binary 单 rank 通过；四 rank n5 deadline 失败保留，原因未定 |
| 当前小例重复 | [独立审计](szcs-e3-v6-synthetic-np4-r3-sm-audit.json)、[逐次 CSV](szcs-e3-v6-synthetic-np4-r3-sm-runs.csv)、[分组 CSV](szcs-e3-v6-synthetic-np4-r3-sm-groups.csv) | post-wrap、已知实际 runtime，30/30 正式验收；小例未建立总时优势 |
| 患者首轮 pilot | [medium P16](medium-np16-audit.json)、[Fine1 P32](fine1-np32-audit.json) | 保留 v3 迭代、成本和全部失败，不能与新源码拼性能排名 |
| 新大输入 | [生成/准入](fine1-red-v4-summary.json)、[源场](fine1-source-field-audit.json)、[DOF 预测](large-v4-p1-dof-prediction.json) | 7,183,990 点/37,563,960 正 TET4 和入口验收；DOF 仍是输入推导 |
| 大构造失败 | [P128 超时](large-v6-p128-mesh-timeout-audit.json)、[reader 核查](large-v6-petsc-reader-readonly-audit.json) | 原 1740 秒构造上限，无实际 DOF/线性解；源、输入、binary 未变 |
| 平台故障 | [原 P128 停止](fine1-np128-transport-stop.json)、[通信门槛](../../platforms/evidence/20261119/) | 默认 UD 失败；单节点共享内存及双节点 TCP 的通信校验通过，不是 PDE 扩展性 |
| 构造仪表 | [validation](construction-timing-y30-p4-summary.json) | 八阶段记录可用，未改数学/分区算法，不是性能加速 |
| HDF5/BC 双输入 | [小例联合验证](mesh-cache-y30-validation-summary.json) | 1 rank 写、1/2/4 rank 读；几何/labels/BC/DOF/J/RHS/真残差通过，不准入 37M |
| 最终集成构建 | [Dawn + szcs](integrated-canonical-builds.json) | 两平台 fresh ns_fem build 通过，数值源集合一致；不替代各运行的数值验收 |

当前报告可用表和限制见 [正式结果](../../../../doc/ddconf-formal-results.md)。
未完成的患者新生成、同 sweep 机制、长期复用和大规模 PDE 不能从这些记录外推。
