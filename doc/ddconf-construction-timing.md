# 构造阶段计时：仪表合同

本改动只在 `bench_phase != off` 时增加 `BENCH construction_stage` 和沿用既有格式的进程 RSS high-water 快照。数学、BC 处理、文件、分区/overlap 算法与调用顺序不变；没有新增结构选项，没有改 PETSc 库。新的数值源码/二进制身份属于仪表 cohort，不与旧源码时间盲目合并。

## 阶段定义

每个记录直接包住以下已有调用边界，不从 ready 或其他大窗口相减推测未测阶段。

| `stage` | 实际范围 | 不应解释为 |
| --- | --- | --- |
| `bc_exodus_read_broadcast_index_combined` | `BcDataReadExodus`：root Exodus 读取、分配/清理、comm duplication、广播以及每 rank 的 `BcDataBuildGrid` | 纯文件 IO、纯 MPI_Bcast 或纯 BC 求值时间 |
| `bc_time_tables_combined` | `BcDataLoadTimeTables`，含时间表加载/广播；包含紧邻的 inletScale 赋值 | Exodus 几何读取时间 |
| `fine_load_build_partition_combined` | CreateMesh 的 `DMCreate/DMSetType`，分发与文件选项设置，`DMSetFromOptions/DMSetUp/DMGetCoordinatesLocalSetUp` | 纯 fine 文件读取或纯 initial ParMETIS 时间 |
| `coarse_generate_load_combined` | 可选 `CoarsenMeshParMMG` / `LoadCoarseMeshFile`；无 coarse 时是一次空的可选代码段 | 必然已经生成 coarse；没有粗层时的非零值只是调用/计时开销 |
| `fine_overlap_request` / `coarse_overlap_request` | 每个并行 hierarchy level 的 `ApplyOverlapToLevel`，含必要的 DM 替换/销毁 | 必然发生了分发；请求可能因目标 overlap 已满足或非正值而 no-op |
| `hierarchy_partition_overlap_combined` | 现有 wrap/recut/overlap 分支的整体；含子级 overlap 记录 | 可与其 overlap 子记录再次求和的独立成本 |
| `mesh_diagnostics_bc_verify_combined` | hierarchy quality、VTK 标记、halo/face-set 输出、可选 views/VTK、`BcDataVerifyMeshCoords` | fine loading 或 FE 组装 |
| `discretization_boundaries_combined` | `SetupDiscretization`，含 FE/DS/边界设置及其 coarse hierarchy 工作 | 独立 PDE 残差/Jacobian assembly 或线性求解 |

当前项目入口是 `CreateMesh`；本次检查的集成源码没有 `CreateMeshAtOverlap` 函数。未重写 reader 来获得更细的 IO/分区分解。

## 为什么 fine load 必须标 combined

只读核查实际 SZ PETSc 安装树 `software/petsc`：

- `src/dm/impls/plex/plexcreate.c` 中 options 文件分支在 4907 调 `DMPlexCreateFromFile`，同一 options 路径在 5471 调 `DMPlexDistribute`。
- `plexexodusii.c` 的 `DMPlexCreateExodusFromFile`（122–137）由 root 打开文件，再调 `DMPlexCreateExodus`。
- `exodusii/plexexodusii2.c` 的 reader 不仅做 `ex_get_coord`（1841），也做 DAG/labels/插值等构造，包含 `DMPlexInterpolate`（1793）。

应用层 `DMSetFromOptions` 的一个窗口已包含这些工作。本次不改库内事件、分区路径或 reader，因此独立纯 IO/初始分区时间为 **not measured**。显式后处理 overlap 的直接调用可以另测；它不等于首次网格分发。

## 时间和内存口径

`wall_s = max_rank_wall_s`，是各 rank 自己的结束时间减开始时间，再取最大值；另报 min。没有增加计时用 Barrier，不能称作全局同步 makespan。停止时间在本条记录的 RSS 采集、归约和输出之前取得。

记录中的 `parent` 标明嵌套，`level` 标明 hierarchy 层。`memory_stage` 指向配套 `BENCH memory stage=construction_...`，level 记录带 `_L0/_L1/...`。它是本阶段结束之后采集的**进程生命周期累计 resident high-water**，不是该阶段的独立峰值，也不是瞬时 RSS。各 rank HWM 之和不是同时刻节点峰值，并可能重复计算共享页；不能通过两个 HWM 相减求该阶段内存。

原 `BENCH mesh_time` 的字段和时间戳边界、`ready` 的总 setup 范围、`frozen` 的完整 KSPSolve 范围均保留。观测本身增加 getrusage、归约和打印，可能进入这些既有宽窗口；hierarchy 父段也包含 child 记录的开销。新增的直接阶段计时用于明确调用边界，不承诺其总和等于 ready。比较旧/新源码时间必须保留 instrumentation identity，不能把相邻旧窗口差值重命名成纯 BC 或纯分区时间。

`run.py::records_from_text` 通用解析 `BENCH <kind> key=value`，会原样保存新 kind；旧运行无该字段仍按原验收。没有为计时增加隐式 solver/profile override。

## 验证范围

已仅使用独立干净开发 clone 的 fresh build，在真实 SZ allocation 运行一次 y30、RAS、mesh phase、4 ranks/1 node、显式 `UCX_TLS=sm,self` 的短 validation 作业；没有运行 MMS 或其他验证作业。

- 代码提交 `8ff63287b0e320aea1aac4d389c60a8d4b956c1c`；fresh build 通过，binary SHA256 `44572450414ca3e75df7a7059533fd30b3c914d342e2911f7b6c21e54b01234b`。
- 作业 `2181778`，单节点 `cn12067`，调度和公共入口均通过。8 条 construction stage 均存在、时间有限非负，配套 HWM 全部 available；实际逐 rank 传输环境均记录为 `sm,self`。
- 实测 `fine_cells=8477`、`fine_dofs=4432`、`fine_layout=211bf4a4a3dbf023` 与旧 y30 RAS 路径完全相同；4 份 fine/BC closure 输入 SHA 完全相同。旧源仅用作这些身份的参照，没有作时间合并。

这只验证构造仪表及已有网格/输入身份保持不变，不求解 PDE，也不构成性能改进结论。紧凑审计：[construction-timing-y30-p4-summary.json](../experiments/ddconf/evidence/20261119/construction-timing-y30-p4-summary.json)，保留 build/run/result/log/launch/options、旧参照及调度原始文件路径和哈希。远程原始根目录为 `/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-construction-dev-20261119`；该 clone 未替换正在使用的 v6。
