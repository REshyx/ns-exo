# schema2：流式穷尽缓存准入

`schema_version=2`、`verification_policy=streaming-exhaustive-v1` 是新的准入合同，保留既有 schema1 小例合同和默认 Exodus 路径。此分支不改 FEM 数学、分区或现有 BC/冻结系统导出。

schema2 必须同时绑定独立 raw NetCDF/Exodus oracle、**同次加载写缓存前**的 prewrite stream、本文件各实际 P-reader stream，以及有界外归并后的完整记录逐字节比较和几何检查。generation receipt 只证明转换，不能单独作为 admission；hash 用于标识文件，不能代替穷尽比较。

公开入口会检查：

- 固定 DM 名 `ns_exo_topology`、PETSc HDF5 storage `3.0.0`、无 named distribution；source/cache 字节大小和 SHA 与本次双输入匹配。
- 原五项成功 checks 加上 raw oracle 独立性、穷尽记录比较、几何成功；各小 receipt 的 kind/schema/phase/format/input-before/input-after 和成功状态确实对应其角色。
- `expected_reader_ranks` 与实际 `reader_ranks` 是同一显式、有序、去重的正整数清单；每个 reader 对应完整实际 rank manifest 身份。公共 solver 请求 P 时必须有该文件的实际 P-reader proof，不能将 4-rank 结论外推到 128。
- TET4 记录合同为 E=104、I=128、L=120 bytes；`E=V+edges+faces+T`、`I=4T=2faces-boundary_faces`。所有 sorted proofs 的计数、bucket 配置和几何门槛必须一致，保留 label registry 身份。
- 小 proof JSON 进入独立只读 provenance closure：执行前校验文件身份，执行后重查。允许它们位于原转换 campaign 中，metadata 明确保存绝对路径/角色/SHA；实际 mesh/BC 输入仍受原项目路径约束。不会在每次 PDE 启动时重新扫描全部巨大记录 payload。

流式记录的 contract 固定为 `ddconf-mesh-stream-v1`；key 使用完整 IEEE float64、有限值和规范化的 ±0，不做几何舍入。raw oracle、prewrite 和 reader 的 payload 由外归并 verifier 实际逐字节比较。入口另核 comparison 为 `exhaustive-bytewise`、scope 为 `exhaustive_binary_records_and_geometry`，并检查原始/source-stream 与 sorted-proof 的绑定，防止错误填写一个 generation 文件冒充其他证明。

P256 扩展采用已有 raw oracle、prewrite、generation 和 P128 基准，加一个新的 P256 reader/归并/比较，再生成**新 admission 文件**；不得覆盖原 admission，也不得重新转换以掩盖不一致。reader proof 的实际 transport、hosts、partition/overlap 配置保留在指纹绑定的原始 group/execution/launch 证据中；这不表示 reader 和 solver 使用了同一种分区。

几何/存储准入与 PDE 检查是两层。小例仍需 BC 默认/双输入审计相同、实际 free DOF、按物理 DOF 重排的冻结 J/RHS、原 target 的 own/cross 真残差；不能因构造成功而报告 PDE 成功，也不能以近似 GMRES step 的紧逐值比较替代真残差。

本机 controller fixtures 已覆盖动态 reader 清单、P-specific 拒绝、追加 reader 的新 artifact、缺 oracle/reader、错误比较角色、计数/几何矛盾及 stale proof 拒绝。

2026-11-20 小例联合验证已通过，见 [tracked summary](../experiments/ddconf/evidence/20261120/stream-cache-small-backend-summary.json)。SZ job `2182987` 在单节点、显式 `sm,self` 下完成 11 次真实 child launch：独立 raw oracle、保留 native 基准、同一 indexed binary 的 builtin key reuse false/true、实际 1/2/4-rank HDF5 stream 全部 E/I/L 逐字节相等；五类破坏性输入均以具体 native 数据错误码拒绝。y30 的 8,477 个单元均为正 Jacobian，实际 free DOF 为 4,432；完整入口字段覆盖和默认/双输入 BC 一致。按物理 DOF 重排的冻结 J 最大差 `1.3322676295501878e-15`，RHS 差为 0，四项 own/cross 真残差均小于原 target `3.412873201821374e-5`。

`backend_gate.py` 只从这些已完成证据派生 `ns_exo_mesh_stream_backend_gate`。旧 B004 未声明 backend 字段，gate 明确绑定已审 native-only 源码 commit、driver/build SHA 和真实命令，不由缺失字段猜测；indexed 的实际 backend/reuse 字段、同源 generation/prewrite/readers、BC 与 J/RHS 均单独核验。旧 controller 整体失败状态保持：`2182883` 是 NULL-J 仪表调用错误，`2182926` 是动态哈希耗时误入 producer 身份比较，`2182963` 是坏面已被正确拒绝但预期错误码分类过窄。三次失败各自独立归档，未改成通过。

此 gate 只证明小例 backend 与冻结物理系统正确，尚不能据此准入 37M、宣称加速、多节点扩展或报告 P128/P256 求解与三步积分完成。大文件仍须自身 raw/prewrite/实际 P-reader 的 schema2 准入。
