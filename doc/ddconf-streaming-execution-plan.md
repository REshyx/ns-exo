# 大文件流式准入与 P128/P256 新运行

日期：2026-11-20。起点 `361d3b4`。本轮由三个独立分支并行实现 raw Exodus oracle/
外归并、同次转换 prewrite/分布式 reader、公共入口 schema2/统一正确性检查。
旧 2181350 的 1740 秒构造超时及所有旧失败不覆盖；旧 toy JSON probe 不提高上限。

## 验收和执行顺序

| 阶段 | 必须得到的证据 | 尚不能声称 |
| --- | --- | --- |
| 小例 | 原 Exodus 独立 oracle、转换时 prewrite、cache 的 1/2/4-rank stream；外排序逐字节穷尽一致；BC/DOF/J/RHS/真残差及负对照通过 | 大文件准入、加速 |
| 大输入准备 | 原 37,563,960-tet 输入 SHA 不变；只构建一次 source DM，生成完整 HDF5 与 prewrite；独立 raw oracle；可复用的有界外排基准 | PDE 成功 |
| P128 reader | 实际 P128/host/transport/分区配置，owned 实体及全部关联/label 完整；与两个源基准逐字节一致；全新 schema2 admission | FEM 构造或求解已通过 |
| P128 mesh | 同文件/同 BC 源的完整 app mesh phase，实测 cells/free DOF、labels、阶段时间与内存 | 线性或非线性收敛 |
| P256 reader/mesh | 只增加 P256 reader 与新比较/新 admission，复用既有 source/prewrite；不得修改 P128 使用中的文件 | 已得到扩展效率 |
| 正式 linear | P128/P256 的共同最终 admission/输入/源码/二进制、相同物理与算法设置、独立真残差；RAS/centerline/hand 依次验收，失败保留 | 完整非线性时间推进 |
| 正式 transient | 对达标方法完成预声明的短时间推进，SNES/KSP/TS 原门槛与所请求 steps/endtime 全部满足 | 整个心动周期已验证 |

正式 linear 两个 P 使用同一最终不可变 manifest/admission；早期 mesh-only 记录保留各自
实际输入身份，不和正式计时盲目合并。首先用 controlled；若算法不达标，显式另开
robust 配置 cohort，不能覆盖失败或事后放宽 rtol/atol。达标计时尽量各三次，失败不作
零耗时或 speedup 分母。强扩展先报告两个实际 P/node 点，不外推到 1024/2048。

## 流式证明合同

当前锁定全精度 E104/I128/L120 little-endian 记录：实体、实际 cell-face/opposite 关联、
全部 labels 的 defaults/values/members。只规范 signed zero，不舍入坐标；根进程不聚集
整网格 JSON。SHA 用于文件身份；等价性由分桶外排序后的完整记录逐字节比较决定。
raw oracle 只对由 tets 派生的重复 edges/faces 做明确去重，原顶点/单元重复不能吞掉。
face incidence=1/2、边界唯一覆盖、正体积、面组面积/外法向与局部完整 cone 一并检查。

schema2 `streaming-exhaustive-v1` 绑定 source/cache SHA、raw oracle、prewrite、所有实际
reader receipts、穷尽比较与 producer/依赖身份。公共 solver 的 P 必须已在相同文件的
实际 reader proof 集合中；新增 P 写新 admission，绝不冒充旧 toy 固定 1/2/4 合同。

## 资源与路径

SZ `/home/share` 为可写 DTFS，实查全文件系统可用约 300 TiB；这不是个人 quota。
`quota -s` 未能返回个人额度。登录节点 `/tmp` 仅约 45 GiB，`/work_ssd` 不可写，不能作
大 scratch。所有大输出用独立 campaign 目录，硬 byte cap、statvfs 和错误退出保留。

完整记录单套估算至少约 82 GB；raw/prewrite/readers 的 unsorted/sorted/临时和失败保留
可达数百 GiB。暂按独立 scratch 1 TiB 硬预算规划，最终按实际 registry 和工具 plan 审查。
已成功的 canonical 源基准复用，P256 不重新构建原 DM、不重做源扫描。

准备任务拟 1 node/1 scheduler replica，`--cores-per-rank 16` 保留 16 typed cores、
`--memory-mb-per-rank 262144` 共 256 GiB、21600 秒总上限；MPI 转换仅一 rank，
当前外排序为单 worker，16 核 reservation 不等于 16 路排序加速。P128 起始为 1 node×128 ranks，
P256 为 2 nodes×128 ranks，每 rank 3072 MiB；普通可调度上限仍为 450000 MiB/node。
这些是执行前待复核的 reservation，不是已测内存上界。大输入 BC 复制仍约
489,615,520 bytes/rank，不能从预算中删除。

大 reader/solver 统一显式 `UCX_TLS=tcp,sm,self`，保留实际逐 rank capture；小验证单节点
可用已验证的 `sm,self`。CPU/内存/输出上限、超时和中断不改写成收敛失败，缺失字段
保持 unknown/null。正式 PDE 必须有本轮实际数值验收，构造通过从不等于 PDE 成功。

## 当前执行记录

| 新作业/版本 | 结果与解释 | 证据 |
| --- | --- | --- |
| 小联合 2182883，A001/B003 | raw oracle 全量通过；转换的严格正体积检查失败，未生成 HDF5/admission，也未运行 PDE。PETSc tetra API 在 `J=NULL` 时将 detJ 置零；修复是提供 J[9]，保留 detJ>0 门槛。原失败不重写。 | `experiments/ddconf/evidence/20261120/stream-cache-attempt-2182883.json` |
| B004 `b7a99e1` | 修正上述调用，并增实际 API 正向/反向/退化/非有限单元及完整 y30 单元计数回归；2182926/2182987 实际验证通过。 | `verify/cache-geometry-api.cxx` |
| A002 `40c7475` | SideSet 引用按 cell ID 有界外排，与原一次顺序 connectivity 读取合并；零逐面随机 connectivity 读取。14 项实际 NetCDF 及后续联合穷尽记录验证通过。 | `experiments/ddconf/mesh-stream.md` |
| 小联合 2182926，A002/B004 | 实际 geometry API、raw/native-prewrite、cache 1/2/4 reader 及全部外排/穷尽比较通过；admit 因错误比较每次不同的 library hash wall_seconds 失败。尚无该作业的 BC/J/RHS/PDE 通过结论；失败完整保留。 | 原始 `stream-y30-p4-pilot-002/validation.json`，新摘要另记 |
| A003 `fbf03e2` | 稳定身份比较保留 source/binary/build/真实库 path+size+SHA；耗时仍保留为 provenance，不作为身份。只变耗时通过，10 类真实身份变化拒绝。新派生 native admission 和公共映射实际检查通过，不回写旧失败。 | `verify/check-ddconf-stream-identity.py`；canonical ignored `runs/ddconf/mesh-inputs/native-y30-2182926-derived-001` |
| 2182963 | producer/reader/三方穷尽和 schema2 准入通过，但第二负对照的具体错误分类漏列，整体失败。仅补 `boundary_coverage` 为合法坏面诊断，正向门槛不变。 | `experiments/ddconf/evidence/20261120/stream-cache-attempt-2182963.json` |
| 2182987 | 全小例通过，11 launch；8477 tet/4432 DOF；物理重排 J 最大差 1.33e-15、RHS 差 0，4 个 own/cross 残差均满足原 target。固定 A003/B007、indexed/reuse=true 的 backend gate 已通过。 | `experiments/ddconf/evidence/20261120/stream-cache-small-backend-summary.json` |
| 2183009 / v7 | 单 replica16核/256GiB/独占和实际资源 guard 通过；在 oracle 前因源码合法 symlink 被预算 scanner 拒收而失败。不是网格或 PDE 失败。v7 不热改，修 scanner 后新冻结 v8。 | `experiments/ddconf/evidence/20261120/stream-prepare-2183009-resource-failure-audit.json` |
| 2183332 / C5 | A37/B61 的快速格式校验与显式 EVP SHA256 重新完成全小 gate：11 launch、1/2/4 reader、5 类负对照、BC/4432 DOF/物理 J/RHS/原真残差全部通过。独立 old/new 格式差分 26048 条记录也通过；哈希仅用于身份，完整记录比较不变。 | `experiments/ddconf/evidence/20261120/stream-cache-evp-small-backend-summary.json`；`fast-validator-independent-review.json` |
| 2183085 / v8 | 完成全部 37,563,960 正体积原始 tet 的顺序扫描，进入 420,387,550 候选 E 记录分区；在完整 oracle/缓存验收之前人工取消，由通过新小 gate 的 v9 替换。native FAILED/systemExitCode=10003 是该次取消结果，不能写为超时、内存不足、数值失败或构造成功。全部中间文件保留。 | `experiments/ddconf/evidence/20261120/stream-large-v9-start.json` 与独立 supersession 原始记录 |
| 2183395 / v9 | 固定源码 `551559f`、A37/B61 和 C5 gate；fresh ns_fem build、60 个 Git blob 绑定源码链接与实际 16 核/256GiB guard 通过，开始新原始 oracle。此行只记录启动快照；完整 source/cache、P128/P256 reader/mesh/linear/transient 逐项另验。 | `experiments/ddconf/evidence/20261120/stream-large-v9-start.json` |
| 2183444 / 2183445 | 同一 C5 小 Y30 cache 的实际 P128=1×128 与 P256=2×128 均完整通过 load/emit/sort/全字节 compare/admit；实际 `tcp,sm,self` 与逐 rank 独立绑核通过。未测 BC/FEM/PDE，耗时只作启动诊断。 | `experiments/ddconf/evidence/20261120/small-cache-layout-p128-p256-audit.json` |
| metadata-only joint | 复用上述两份真实 reader sorted，在新目录完成 expected/actual=[128,256] 的全字节比较与新 admission；隔离同 bytes 副本经公共入口选择两 P 通过、未证明 P512 拒绝。没有新增 MPI 或 PDE。 | `experiments/ddconf/evidence/20261120/small-cache-union-metadata-public-entry-audit.json` |
| 2183685 / small TS | APP 精确 source551、数值558、binarydf6，P4/tcp,sm,self，原 controlled 六组真实三步完整通过全部 SNES/KSP/TS 门槛；原/缓存布局及末范数差异保留，不作完整场相等。 | `experiments/ddconf/evidence/20261120/small-transient-controlled-summary.json` |
| 2183395 / v9 raw 完成 | 原始 oracle 完整通过，parent3885.246s；实测 V7,183,990/E46,615,570/F76,995,540/T37,563,960/B3,735,240，canonical82,552,396,960B、体积10.158914367482149；源前后SHA不变、710个私有临时项成功清理且不含canonical。接着开始B61的实际PETSc构造。仍无缓存/P-specific/PDE/实际DOF通过结论。 | `experiments/ddconf/evidence/20261120/stream-prepare-v9-2183395-raw-oracle.json` |
| 2183395 / 完整 prepare | raw、同次 prewrite/HDF5、全部外排与 baseline 穷尽比较通过，原生成功；R=82,552,396,960 B，prepare11052.090s。此后几何基准可复用，P-specific reader 与主程序另验。 | `experiments/ddconf/evidence/20261120/stream-prepare-v9-2183395-prepared.json` |
| 2185618 / P128 reader003 | MPI reader763.544s独立通过；后续旧validator在原4500s sort阶段超时，nativeFAILED。完整384输入shard/R已读不等于canonical/geometry/compare/admit完成；214个86,517,817,432B partial保留。 | `experiments/ddconf/evidence/20261120/stream-reader-p128-2185618-validation-timeout.json` |
| 2186080 / 独立 serial resume | 使用通过C6/2185842完整小资格的895 validator、64KiB writer，复用已闭合P128 raw stream，0新MPI；sort/两pair compare/admission/module/bootstrap/native全部闭合才可采纳。与旧job同DTFS重叠1073s，不能声称孤立buffer加速。当前运行状态逐次另记。 | `experiments/ddconf/mesh_stream_resume.py`；`doc/ddconf-execution-log.md` |

21600 秒为准备阶段的时间预算调整：实测 y30 B004 stream 1.433 秒（E/I 0.811、L/close
0.606 秒）；按记录数外推，大例 stream 本身就可能约 5.5–6 ks，原提案总 7200 秒偏紧。
小例吞吐不能证明大例时间，所有阶段仍记录真实时间、进度、峰值和剩余总 deadline；
该调整不改变任何 PDE 收敛门槛。新增内置 label key 复用须先通过完整小例穷尽与数值验证。

另开可选 indexed Exodus backend 研究：保留公开 PETSc 建图/插值和原始 BC 文件，
按已知所属 tetrahedron 的四个 faces 解析 SideSets。它必须显式记录 backend、通过
raw/native/indexed 全记录比较及小例 BC/J/RHS/真残差后才可用于大文件，不能静默回退。
原生首次插值仍可能昂贵；缓存只避免以后每个 P 再次重建 source DM，不能先验宣称首次导入加速。
