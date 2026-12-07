# B61 serial conversion：只读阶段与证据核查

本记录针对不可变 B61（b61c3d3）`build/cache-evp-002/mesh_cache`，不是 SDK 修改方案或 PDE 性能结论。核查的 `mesh_cache.cxx` SHA 为 e138f462be0de107bf7bf973183fbe195db5fdab366dae9d06cb74ccf80fd9a7，indexed header SHA 为 4a558fb4e737f9ccbef0804666806f0211b3ae5b43936d32c49eae12b0acdcee；与 B61 build receipt 相同。PETSc 来源为 SZ pinned `software/petsc`，运行库身份由现有 build/launch 证据约束。

## v9 实际转换已完成，后续准入仍独立

job2183395 在 cn12078 的转换子阶段已完成：driver、wrapper generation、controller conversion-execution 均 passed，两个 exit_code 均0；随后 parent 进入 sort-prewrite。**该结果只表示转换生成完成**，不表示独立 raw/prewrite 比较、实际 P128/P256 reader、主 mesh/freeDOF 或 PDE 成功。完整小证据索引与38份原生/小log/stat观测见 `experiments/ddconf/evidence/20261120/b61-v9-conversion-audit.json`。

| 不重叠口径 | 实际秒数 |
|---|---:|
| CPP Load | 691.639715 |
| CPP Stream，包含其预检/metadata | 2004.035119 |
| CPP HDF5 write，包括viewer open/close | 1238.162927 |
| 上述 CPP timed work 总计 | 3933.837761 |
| wrapper，包括source前后/cache hash等 | 3969.538804 |
| controller conversion stage | 3970.730532 |

Load 内 DMPlexInterpolate 为593.123557s，cell-list/初始label19.705975s。Stream 内 E/I/builtin L loop1676.707472s、其余L/close257.197904s；其余70.129743s是owner/registry/preflight/buffers/manifest等合并差值，不是单独量到的preflight timer。这些子项不能再加到父项。

实际 E=168,359,060、I=150,255,840、L=381,752,560，写出82,552,396,960B，37563960个owned tet的full-J detJ全正，最小6.693395892932424e-10。两种builtin均逐点实际校验并复用物理key，共336,718,120=2E条。driver load/complete HWM均20,726,431,744B（19.303GiB；complete采于DM销毁前）。native历史 memMax123918包含先前oracle和page cache，不能改称此CPP的RSS峰值。38个离散native样本也不能补成连续峰值。

发布的 HDF5为5,650,099,066B，SHA256 `5c05a4cb88362596ccba67b52e931b70e97ecb1f723f977599d433bc1099212b`；原source975,748,264B前后SHA均 `585d00735179fd10571905bbf3bc0200b178e17a33c5521bfb4f1c92fb1094fe`。原始完整小receipt与观测zip留在本机 `work/performance-evidence/b61-v9-conversion-small-evidence.zip`，未下载mesh payload、未再hash大流。

实际MPI仅1rank/core0，分配为1node、1replica保留16cores/262144MiB exclusive；没有16线程加速。传输配置实际捕获为 `tcp,sm,self`。HDF5阶段低CPU、文件size/mtime持续更新，不能把无新日志判作hang；stat差值不是实际I/O字节计数，本文不归因于特定FS/HDF5内部瓶颈。没有成功的旧native37M完成时间可作speedup基线。

## 阶段边界与静默区间

| 可见事件 | 实际包含的工作 | 内部进度与解读 |
|---|---|---|
| controller `conversion-command.json`，尚无 `process.log` | Python `generate()` 先完整 hash source；`driver_identity()` 验证 utility source、依赖、crypto；配置 fresh rank/scratch 目录 | `conversion.log` 外层通常到 Python 返回才有最终 JSON。先看 conversion-command 是否已落盘和真实 `process.log`，不能盯空外层日志误判。 |
| `MESH_CACHE_STAGE load_begin` → indexed `open` | 进入 indexed Exodus，读 header/维度/数量并检查 32-bit TET4 合同 | 没有逐系统调用进度。 |
| indexed `open/read_connectivity` → `build_cell_list_begin` | 全 TET4 connectivity 按 chunk 读取，合法范围/重复点校验，`DMPlexInvertCell` | 每个 connectivity chunk 后检查是否已过 30s；不是强制每 30s 一行。显式连接数组上限不含 PETSc DM。 |
| `build_cell_list_begin` → `interpolate_begin` | 公共 `DMPlexBuildFromCellList` 建初始 DAG，释放临时连接数组，设置真实 celltype/Cell Sets label strata | 此间无循环 heartbeat。 |
| `interpolate_begin` → `interpolate_end` | PETSc `DMPlexInterpolate` 3D 两轮：枚举 raw faces、面/边 hash 去重、facesId、分配新 section/cones、填 orientation、Symmetrize/Stratify；新旧 DM 在部分阶段共存 | 完整调用内部无本工具 heartbeat。CPU 累计增长、RSS/HWM 增长且磁盘不变可符合正常 CPU/内存工作；不能只按日志年龄判停滞。 |
| `interpolate_end` → `coordinates_end` | chunk 读取 xyz、有限性检查、构建坐标 section/Vec，释放临时 xyz | 坐标循环无 heartbeat。 |
| `coordinates_end` → `local_side_lookup`/`local_side_lookup_end` | NodeSets、每个 SideSet 完整 node-list/owning-element 数组读取；每个 source side 仅查其 owning tet 的四个实际 cone faces，取三顶点严格比对，写 Face Sets 与命名 label | NodeSets/单 SideSet 数组读取无内部 heartbeat；局部 side 查找只在每 65536 side 且超过 30s 时打印。没有全局 FullJoin。 |
| `load_end` → `stream_size_preflight_begin` | 全插值/name/distribution/维度验收，SF ownership 视图，收集真实 label/default/output registry，并做实际 registry 字节一致比较 | 此为 reader 元数据准备，尚未全量 E/I/L 输出。 |
| `stream_size_preflight_begin` → 多个 `MESH_CACHE_PREFLIGHT` → `stream_size_preflight_end` | 全 owned E/tet 数量；所有 label value/stratum 大小 cap 和真实 membership 计数；可选 reuse 再逐 owned point 验两种 builtin 的实际值和 explicit membership；精确全局输出字节限额 | 全 E/2E 校验无内部 heartbeat。百万点 stratum 在 IS materialization 之前打印名字/大小。不能将最后一行 label 名直接认作正在 emit 该 label。 |
| `entities_begin` → `entities` → `labels_begin` | 逐实体物理坐标 key、全部实际 cone 简单形关联校验、owned tet full-J 正 detJ；写 E/I，并在 reuse 模式写 2E 个真实 builtin L | E 计数每 65536 条且过 progress_seconds 时输出。reuse 的 E 阶段已经包含 builtin L，不能只比该阶段与旧实现的 E 时间来推整体收益。 |
| `labels_begin` → `MESH_CACHE_LABEL_STAGE`/`labels` → `closed` | 其余全部 label strata 的真实点集合、重新取 physical key、写 L；三个 stream close/flush，实际计数与 preflight 严格相等 | 非builtin L 每 65536 条且过 interval 时输出。每文件独立 8MiB 缓冲，stat 大小可能以块跳变；3 个 file buffer 合计 24MiB。 |
| `stream_end` → `hdf5_write_begin` | 设置全部 label output、独占保留 unpublished 文件，HDF5 viewer open、指定 PETSc format/storage3.0.0 | viewer open 先于 write_begin，因此这个短区间可能涉及文件系统创建。 |
| `hdf5_write_begin` → `hdf5_write_end` | 一次 `DMView`：全点编号、坐标及其 section/副本、按 stratum 重编号 topology/cones/orientations、label IS 写入；`PetscViewerDestroy` flush/close 后才打印 end | 没有本工具内部拓扑/label heartbeat。可能先 CPU 分配/重排而文件大小不变，也可能 I/O 等待。不能通过打开尚在写入的 HDF5 强行验证内容。 |
| `hdf5_write_end`/`MESH_CACHE passed=1` → `generation.json` | launcher 收尾 evidence，wrapper 再 hash 原 source、核全部 rank/registry/stream metadata、原子 publish HDF5，再完整 hash cache | stream payload 不在 wrapper 重 hash；独立 sorter 负责重读/重hash/全字节比较。wrapper source/cache hash 期间可有 CPU/I/O 活动且没有 C++ 进度。generation 存在且 passed 仍不等于独立全字节准入完成。 |

## pinned 源码定位

- `mesh_cache_exodus_indexed.hxx`：Stage 36；connectivity 108–142；cell-list/interpolate 143–162；coords 163–179；NodeSets/SideSets 180–239；四面局部 lookup 218–235。
- `mesh_cache.cxx`：Load 39；PhysicalKey/ConeKeys 228/254；Stream 343；预先 cap/strata/coverage 393–438；E/I/builtin L 456–489；其他 L 492–523；stream manifest 529–539；load/write/driver report 614–663。
- `mesh_cache.py`：invoke 121；collect_stream 183；generate 261–304。`generate` 的 wall time 明确包含 source rehash 与 cache hash。
- PETSc `src/dm/impls/plex/plexinterpolate.c`：Faces_Internal 491；faceTable/faceId 501–625；section/cones/orientation 627–766；Symmetrize/Stratify 767–768；DMPlexInterpolate 1529，两轮调用 1607–1629，labels/coords copy 1633–1634。
- PETSc `src/dm/label/dmlabel.c`：MakeValid 89–120 从 hash-set 收点、排序、转 IS；GetStratumIS 1560–1572 可触发 MakeValid；GetValue 1048–1078/StratumHasPoint 946–975 使用真实 hash-set 或 IS membership。
- PETSc `src/dm/impls/plex/hdf5/plexhdf5.c`：DMView 1538–1592，先 coordinates 1546；topology 979–1078/833–912；coordinates 1262–1314；labels 1448–1534。storage3.0.0 按 strata 写真实 topology；depth 在 HDF5 label writer 中跳过，由 topology reader 重建，最终是否等价仍由全 E/I/L 比较证明。
- PETSc `src/sys/fileio/mprint.c`：PetscVFPrintfDefault 349–354 对 PETSc 输出 fprintf 后 flush。应用无事件的静默区不能归咎于它没 flush；launcher、共享 FS 的可见性延迟仍需与 native 时间交叉核对。

## 内存范围

C5 job2183332 的 B61 EVP/reuse=true 实测小 Y30：load0.107785s，interpolate_begin→end0.070359s，完整stream0.538495s（entities+builtin L0.439243s，其余L及close到0.506009s），HDF5 write1.258635s；load/complete HWM112,128,000/115,912,704B。8477tet、E41195/I33908/L96739，实体阶段实际写82390=2E个 builtin L。这是同binary的小样本观测，不能把它按 tet 倍数外推为37M的完成时间或内存承诺。

indexed 的 1GiB `workCap` 只约束显式工作数组，不约束 PETSc DM/hash/sections，也不是进程峰值 cap。以输入已知 T=37,563,960、N=7,183,990 计算，connectivity 本体 601,023,360B，默认 65536-cell chunk 另 1,048,576B；坐标本体 172,415,760B，chunk 三轴 double 另 1,572,864B。SideSet 显式数组上界为该 set 的 `24*count`B 加少量 ids。不能用这些数组相加代替实际总体 RSS/HWM。

PETSc 插值另有 faceTable、facesId、新旧 DM、cone/section/label 存储；HDF5 再有 point renumbering、各 stratum cones/orientations 副本及坐标副本。label 单个 stratum 的 512MiB cap 也不是全部 label 总内存。原生 scheduler memReal/memMax 可能同时含进程 RSS 与 page cache：一次实际 `djob -ll -J` 样本为 memReal=17620、rss=288、cache=17332、swap=0，三者不能混写成进程 RSS。

HWM 为历史最大值，不是当前 RSS。stream rank manifest 的 `rank_hwm_bytes` 在 stream 结束、HDF5 写之前采集；reader 没有写 HDF5 阶段。driver report `load_hwm_bytes` 在 Load 后，`complete_hwm_bytes` 在 HDF5/stream 完成而 DM 销毁之前。主求解程序是另一个产品，现有 `BENCH memory` 只输出 MPI stage 的 min/max/sum rank HWM，不能冒充逐 rank 最终日志或每节点 snapshot。

## 允许的实时只读来源

1. `djob -ll -J 2183395`：站点 scheduler agent 返回 compute node 的 PID、hwThreads、resource allocation、CPU user/system cumulative/recent、rss/cache/mem/swap、状态、native exit/trace。`-ll` 能取得这些字段，已经实测；不需要 ssh compute。
2. `djob --step -J 2183395`：MPI step 身份与状态，配合 conversion 的 rank-placement PID；保留没有 step 或字段缺失的情况，不伪补。
3. 共享 FS 有界 tail：`stream-proof/prepare-001/controller-progress.jsonl` 的阶段/剩余总时间/scratch/direct-child PID；`conversion-command.json`；`ns-exo/runs/ddconf/mesh-inputs/fine1-cache-v9/process.log`。outer `conversion.log` 和 inner process.log 区分。
4. 只 `stat` 当前 E.bin/I.bin/L.bin、unpublished/cache 与 small manifests，不读/重hash大流、不打开正在写的 HDF5；记录观测时间/mtime/bytes。
5. `.../launch/rank-placement/rank-000000.json` 记录 executable、host/PID、after_launcher_before_exec affinity/cgroup/transport。`runtime-affinity-*.json` 只是默认 2s 的 startup sampler，不能宣称覆盖插值/HDF5 全程。
6. submission.json、allocation-entry、resource-guard.json 给本次资源请求/实际入口池/静态 cgroup/leader MemAvailable。launch-evidence 与 driver final JSON 若尚未生成，明确 incomplete，不把启动记录当最终成功。

**禁止把 login 的 `/proc/PID` 或 `/sys/fs/cgroup` 当成 compute 同 PID 的证据。** 当前 controller 的 progress 只有 direct child PID 和 scratch，不保存实时进程 CPU/RSS；原生 `djob` 的 pids 也不能仅按数值猜哪个是 C++，应与 rank-placement/executable/host 对齐。native rusage 可能延迟刷新，必须标样本年龄；同一份未更新的计数不是第二个独立停滞样本。

若将来需要更细粒度，只能在新 cohort 的 allocation 内预先加入有界 observer，核 host、PID+startticks、descendant/job cgroup 后读 `/proc/{stat,status,io,cgroup}` 与对应 memory/cpuset；本次不向运行 job 注入进程，不改 pinned 工具，不 attach 调试器，不新增大作业。

## 判断规则

- 计数/输出增长是直接阶段进度；native CPU 累计增加是仍在工作，单独不保证算法完成。
- 插值或 preflight 静默区的 CPU 增长且磁盘不动可以正常；HWM 上升只证明曾用更多内存，不能单独定泄漏。
- CPU 较低但文件大小增长或 cache/system counters 变化可以为 I/O；没有 I/O byte/state 证据时不能断言 I/O 瓶颈。
- 多个新鲜样本均无日志/计数/文件/CPU 变化才升级为“疑似等待”，仍可能为文件系统或通信等待；必须保留原生状态/最后阶段和剩余预算，不能仅据静默直接称 hang。
- native failure/timeout/OOM/transport、strict geometry/count/cap 错误、independent exact-compare failure 分开；不通过自动重试、扩容、换 backend 或放宽数学门槛掩盖。

## Reader owner-copy 限额：源核与已有实际反证

原8MiB不是所有PointSF leaf数组的无条件大小上限。B61 Owners只在 `ilocal!=NULL && !std::is_sorted(...)` 时复制；NULL或sorted均借用原视图，owner_copy_bytes为0。pinned PETSc `sf.c:497–520` 的 SetGraph 对显式ilocal无条件排序并查重，连续则改为NULL。storage3 `plexhdf5.c:2608` 的 LOCAL-root concatenate 最终走 `sf.c:2612 SetGraph`，随后 Load/labels/coords 不替换该PointSF。因此此路径已有排序，不应把大chart直接当作必然副本。

原tiny P128/P256的384份rank manifest按已冻结stream.json逐份验hash，owner_copy_bytes全0，buffer全8MiB；top-cell分配也实际符合balance：P128为29×67+99×66，P256为29×34+227×33，总tet都8477。0copy本身不能区分NULL与显式sorted，原manifest没有raw ilocal/nleaf/chart，结论必须结合上述源码路径。compact为 `experiments/ddconf/evidence/20261120/b61-owner-copy-audit.json`，SHA eb18239e71347891424cffb8ffd238e7d1cc5fb56ded61794479604d9d568f39。

storage3以默认ISLoad布局读平衡顶层cells，再逐层仅分发上层cone所引用的唯一lower points；最终不保留不相关的IO-stratum分片。无named distribution/repartition/added overlap且全TET4时，以 C=ceil(T/P) 得到条件上界 chart≤15C，因cell-layer overlap为空而leaf≤14C；P128分别4,402,035/4,108,566，P256分别2,201,025/2,054,290。这是解析上界，不是实际large reader量，也不是实际复制量。任何全局孤立实体在该加载路径中的保留问题仍由完整reader E/I/L等价门槛决定，不能由本源核豁免。

Root据此保持原8MiB，不为未成立的unsorted-copy风险增加64MiB或新预检作业；若实际大reader报告该分支超限，再按新attempt的真实证据处理。
