# RC 图预分配候选：默认关闭，尚未计算验证

候选从 `07eed9b4246d00353e0c6fb3f8f70560212c8f70` 的有界 Jacobian 阶段观测分支出发，新增 `-wk_rc_preallocate_graph true`。默认 `false`，不部署到 APP4c、SDK、既有作业或既有性能 cohort。当前代码准备不代表编译、MPI、数学等价、PC 等价或加速已经通过。

问题假说有两层。既有大例的 `MatAssemblyBegin` / `BuildTwoSidedF` 嵌套事件包含等待，不能称作纯通信时间，不能与 generic FE 事件简单相减归因到 RC。独立小例已经实际看到 FE 后累计 mallocs 为 0、RC 后为 567，说明该小例发生了结构扩容；这没有证明 37M 大例的主要成本来自同一原因。此候选只提供一个可证伪的预分配干预。

## 精确支持范围

仅支持已 assembled、真实 `MATSEQAIJ` / `MATMPIAIJ`、实标量、正方形、附有 DMPlex 的受控矩阵。其它类型明确报错，没有 fallback。任何非 NULL 私有 PetscObject options 数据库，以及针对目标矩阵的显式 `-mat_*` / `-<prefix>mat_*` 选项都拒绝。这个限制是必要的：当前 PETSc `MatGetOption` 不是任意选项的通用读回接口，`MatHeaderMerge` 也不保留整个 Mat 元数据。调用者不得把外部程序自行修改的非默认 AIJ 内部选项冒充受控默认。

受控对象来自当前 `DMCreateMatrix_Plex`，其公开源设置 sizes/type/options、L2G、预分配、variable blocks 和 DM；本应用在原 RC 路径仅再执行原有 `MAT_NEW_NONZERO_ALLOCATION_ERR=false`。CPU AIJ 默认 row-oriented=true、ignore-zero=false、keep-pattern=false。候选保留这些默认，不宣称通用 Mat 兼容。

## 每个 callback 的操作

`wk_rc_graph::Ensure` 位于原 generic FEM 已返回、原 RC 数值插入之前。先核各 rank outlet 数与 active tangent mask 一致；每个 active outlet 的行必须是现有 `WkStencil` 的 owned global DOF，列保留所有全局 free DOF，包括远端列，负索引不以猜测代替约束处理。`WkBuildStencils` 原路径从 global vector 非零权重构造这些列表；候选不改列表或数值权重。

1. 每次检查实际 `MatGetRow` 的列，不以矩阵指针或首轮缓存判定图仍存在。wanted 列排序、去重；仅现有图缺少的列进入 `MATPREALLOCATOR`。重叠 outlet 的同一 `(row,column)` 再由 preallocator 去重。
2. 全局确有缺失才组装 preallocator，`MatPreallocatorPreallocate(fill=true)` 生成仅含缺失边的显式零 AIJ，随即销毁 preallocator。把原 fixed block sizes 赋给这个新鲜零对象，随后 `MatAXPY(zero,1,J,DIFFERENT_NONZERO_PATTERN)` 做并集。不能直接对原 J 走 pinned MatHeaderMerge：该路径只调用 type destroy，会覆盖原 J 的通用 nullspace 引用/variable-block 数组。
3. 对新 union 调用公开 `MatHeaderReplace(J,&union)`，由完整 MatDestroy 释放旧 J 通用元数据。事先用强引用保护 DM、row/column L2G、三类 nullspace，复制 variable blocks、VecType/name/prefix 字符串，然后恢复/检查这些公开元数据、known symmetry flags、no-off-process 状态及受控默认。HeaderReplace 不保留任意自定义 composed objects/query functions；支持范围严格限于当前审定 DMCreateMatrix 调用契约。ownership、block sizes 和 stored-entry 数必须吻合；重新逐行检查 RC 的全部列确实存在。
4. 原 `WkAddOutletJacobian` 数值循环、outlet/row/column 插入顺序、ADD_VALUES 和原 assembly 保持。关闭开关时不调用上述图扫描、矩阵操作或额外 reductions。

因此 same Mat 再调用、重新创建 Mat、同一 Mat 被其它操作删图，以及 tangent 从 0 变成非 0，都要重新通过实际图检查。这里的“重新检查”不是任意删图后旧 PC 缓存仍安全的证明；当前应用支持路径是 MatZeroEntries 保图和单调新增，外部删图复用仍须独立带持久 PC 的反例验证。原有结构不会为了 inactive outlet 删除。`BENCH rc_graph_preallocation` 明确记录新增的唯一条目、是否 union、每 rank elapsed min/max。union 会替换内部稀疏存储，mallocs 累计计数的生命周期因而变化，日志明确标记 `new_storage_after_header_replacement`，禁止把替换前后的计数直接相减。

Object state / nonzero state 不恢复旧值。用 composition key `__ns_exo_wk_rc_graph_history_v1` 挂载公开 ISGENERAL 的 13 个整数：version=1，ObjectId、last nonzero state、max nonzero state 各用四个 16-bit chunk 编码。先核 class/type/local+global size/schema/owner 才读数据；不用未知 PetscContainer 的 opaque pointer。IS indices 先复制、Restore，再作拒绝判断。这个历史仅作安全 guard，不代替 MatGetRow。

下次 entry state 与 last 不同则返回 `PETSC_ERR_SUP / RC_GRAPH_EXTERNAL_PATTERN_CHANGE`，不把外部删图/改图冒充当前审定的 MatZeroEntries 保图路径。missing>0 的 fresh union nonzero state 必须严格大于 before 和历史 max，否则在替换前返回 `RC_GRAPH_STATE_NOT_NEWER`。未知/错误类型/shape/schema/owner 的同名 composition 返回 `RC_GRAPH_HISTORY_INVALID`。该协议仅支持从第一次调用起由本 helper 管理的单调图；外部 HeaderReplace 移除历史、任意调用者已有 PC 历史均不在契约内，不声称通用保证。将来的小门槛必须实际观察状态与持久 PC 重复 setup；真实删图目前是明确拒绝的负例，不能只靠一次矩阵数值相等宣称缓存行为正确。

history 只读公开 parent Mat 的 nonzero state。pinned `MatEliminateZeros_MPIAIJ`（`mpiaij.c:2690–2697`）先改 Seq 子块，裸调用不保证 parent 已发布新的 state；不能笼统承诺这种未通知 parent 的外部操作一定给出 `EXTERNAL_PATTERN_CHANGE`。独立生命周期反例使用真实 `MatEliminateZeros` 后显式 `MatAssemblyBegin/End`，再要求该固定 token；未更新 parent 的同 nnz 重建也可能由 `STATE_NOT_NEWER` 拒绝，但这不是任意外部改图安全性的通用证明。此澄清不改 ef3 候选或任何已有编译/作业记录。

后续独立 source-only 诊断只在 `STATE_NOT_NEWER` 的 globalBad 拒绝分支输出一行 `BENCH rc_graph_state_refusal`，包括各 rank 的 public before/replacement/historyMax min/max。原 guard、PETSc56 和接受路径不变；没有额外记录就无法追回旧 ef3 作业的这些实值。该诊断源码供独立 driver 包含，不把它登记为已编译 FEM 或 PDE 资格，旧 ef3/build/失败原件全部保留。

新日志在 Ensure 结束采集 Linux `getrusage(RUSAGE_SELF).ru_maxrss` 并汇总 rank min/max/sum 字节数；它是 since-process-start HWM，不能解释成 union 内存增量、当前 RSS 或分配字节数。非 Linux/采集失败会明确 available=0。

## pinned PETSc 源依据

源根 `/home/share/nsls_chenrl/ns-exo-port-20261119/software/petsc`，以下是已经只读核查的实际源，不是另一个安装版本：

| 文件 / 位置 | 事实 | SHA256 |
|---|---|---|
| `src/mat/impls/preallocator/matpreallocator.c:138–196` | scalar 图去重后 fill=true 明确插入结构零 | `a42d6b821ac97112f425f90993090148240f88d6390fdd875dab62ad49597d83` |
| `src/mat/impls/aij/mpi/mpiaij.c:2086–2115` | DIFFERENT 分支按两个 AIJ 图做预分配 | `4cddfc720ed09f579b9fd2c84ec1d01cff3ec31d65f0f6254a62afdc972a83e7` |
| `src/mat/utils/axpy.c:281–330` | 逐 owned row 插入 Y 和 aX，随后 assembly | `cc2267232f373d87dc9780e8dbe448f138c79e736e2a3e003879cf65d6b3ace8` |
| `src/mat/utils/gcreate.c:430–504` | 保留 object/query lists、name/prefix，object state 加 1；不是全字段保留 | `da5f1e5e596ab8979f958f8872c2ff027d8629d82e5716a963aaaf8cf75b5592` |
| `src/mat/utils/gcreate.c:534–560` | MatHeaderReplace 走完整 MatDestroy，文档明确 TS IJacobian 替换场景；必须重建受控元数据 | 同上 |
| `src/mat/impls/aij/seq/aij.c:4787–4800` | 受控 CPU AIJ 默认零条目策略与行方向 | `51dbecc5f5d2e41cc5ca63b4687f7a435dc62ace29cead23f36e3dee59cc267d` |

另已核 `src/dm/interface/dm.c:444–478`：DM 通过 object list compose；`src/dm/impls/plex/plex.c:3018–3159`：DM/L2G/variable blocks 创建路径；`src/mat/interface/matrix.c:6553–6590`：MatGetOption 只处理有限 case。不能拿未赋值的 option 输出当作原状态。

## 尚须执行的独立小门槛

先冻结候选并隔离编译，再由 ROOT 审批唯一小 allocation；此文档没有可执行的 submit，也不启动 MPI。

- 同一固定小 PDE、同一物理/BC/矩阵/GMRES/RAS+ILU1 选项，对比开关 false/true，保留原 J/RHS/step/原真残差目标；同时使用完整 stored CSR `(row,column,value)` 比较，显式零也保留，不能仅比较 nonzero 数量或 MatNorm。
- 必须保留原 PC/KSP 类型、setup/solve 行为与收敛，比较完整 KSPSolve 成本及观测到的累计 mallocs 生命周期，不能仅比较回调内迭代时间。禁止拿未收敛 RAS 做加速分母。
- 额外实际 RC 数值函数 probe：同 Mat 重复调用、MatZeroEntries 后复用、fresh Mat、tangent=0 后变非 0、多 outlet 重叠、远端列/真实约束映射。每一步都比较 stored CSR 和数值，不只测试一次 MatAXPY。
- metadata 反例/见证：非空 DM/L2G/nullspace/variable blocks、VecType、prefix/name、known symmetry/no-offproc；私有 options DB、特殊 target mat options、非 AIJ、非 owned row、非法 global column、各 rank active mask 不一致必须明确拒绝。
- 记录 ObjectId/ObjectState/nonzeroState，并至少两次 PC setup/solve，覆盖内部存储更换后的复用；不要求无意义的原 object-state 数值完全相同，但原 operator/PC 语义必须相同。

内存峰值可能同时包含旧 J、新 union J、缺失零图及 preallocator hash。此候选没有证明额外峰值能装入 3GiB/rank，也没有通过中等/大例。实际小门槛通过之后仍须独立评审规模、资源与新性能 cohort，绝不热改已有正式数据。
