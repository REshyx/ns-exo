# 可选点级 transfer 诊断

这是独立诊断源码，默认关闭，不登记为现有正式 cohort，不修改任何已发布 APP/SDK。初版选用单流 48 B/owner，比早期 40 B 点流加 32 B 零行流多保留每点 query count，避免两个文件的外 join。旧 source-only 设计保留为历史方案。

开启参数：`-mesh_transfer_point_export_dir /absolute/fresh/directory`。仅支持本次 TET4/P1 velocity3/pressure1 路径。默认每 rank 16 MiB、全局 64 MiB 硬 cap，在建输出前检查；37M 输入不能误用默认额度。两个可显式调整但有限的参数为 `-mesh_transfer_point_export_max_rank_bytes`、`-mesh_transfer_point_export_max_total_bytes`，均为 1..1 GiB。现阶段只安排小例，未授权大导出。路径和祖先不得含链接，目录/文件拒覆盖，partial 失败保留。

每 rank 输出一个 `rank-%06d.bin` 和一个小 JSON。定长 little-endian 48 B：原始 XYZ 三 double、最终 displacement double、source rank int32、实际 remote query count uint32、free/actual-zero/all-coarse-constrained/zero-valid-weight/unexplained 五个四位 mask、flags、两 reserved0 字节。flags 位 0..3 为 initial-moved、queried、repaired、final-projected；derived projected 的门槛沿原代码 1e-12。source rank/row numbering 不作跨 P 键。原始坐标仅规范 ±0，拒非有限值。

远程诊断数组只在开关开启时分配，分别在原 moved、candidate-target 和 accepted-response 分支观察，不改变筛选、权值、选支撑顺序或数值插入。装配后取得真实 `MatFindZeroRows(E)` IS，再按现有 fine section 与原支撑解释每个自由零行。fine essential 分量没有 E 行；无法解释的零行明确失败，不归为域外。未创建第二个 E、未汇总点到 rank0；增加的 IS 扫描和输出成本必须另报。

`transfer_point_compare.py collect` 有界读取/分块外排序，完整 XYZ key 拒重复，核每 rank/全局计数、原 BENCH 和小规模独立 CSR。原 Exodus 坐标用既有 libnetcdf C API 独立读取；不依赖 Python netCDF4。CSR 坐标 Vec 来自 DMProjectFunction，其小量舍入采用既有 round12 pilot join 并限制误差 ≤1e-12；原始坐标流和跨 P key 仍比较完整双精度字节，不作该舍入。exact-zero 也不使用容差。

`compare` 完整逐 key 合并，free component 集合不同即拒绝，projected/zero/repaired/位移差异如实报告；comparison completed 不等于 E 值完全相同、几何 outside 证明或 PDE 通过。输入 group/stream/原始日志完整 SHA 保留，输出 fresh，最多 32 路归并，默认 raw 总 cap 64 MiB。

小验证计划：既有 y30 fine/coarse-off，以及新 unit-box fine7/coarse3 的 constrained/coarse-unconstrained 两诊断，各 P1/P2/P4、off/on 同一二进制。比较完整小 E/field IS/所有原模式 Vec 字节和原 exit/reproduction checks；y30 本来不保证 affine reproduction，保留原检查失败，不能将其误当新增诊断失败或数值精度资格。on 的点/分量/zero/count 必须与原 BENCH 和独立小 CSR 一致。所有 source/build/ELF/library/CPU/真实 Slurm 分配及每步期限、stdout/stderr、清理、原始成本保留。

新增 JSON 的 `diagnostic_wall_seconds` 包括 exact-zero 扫描、逐点处理/写流和计数归约，排除末尾小 JSON；CPU 是同进程 rusage delta，HWM 是进程 since-start Linux KiB×1024，不是该阶段增量。payload/wall 是整个诊断窗口的处理率，不能称纯磁盘带宽。

## Dawn 已执行的小验证

实际源码为基线 `4c6568e` 加诊断提交 `8256b5b437e8d7264873ec7c9696a386649cb120`，独立 APP 位于 `/work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo-ddconf-transfer-point-20261120/attempt-002/ns-exo`。Dawn 实际 PETSc 文件 SHA 为 `664904d19e7732bbcf81ec0a10fc1ecc8c9ef7ca6fd4165b70e19be76a0e6f31`，不能与 SZ 的库或性能 cohort 混用。默认关闭的注册 APP 未改。

原 attempt001/job23294860 在原 launcher 的 fresh `DDCONF_RUN_DIR` 前置检查失败，0 MPI/0 点级输出，99 件原件保留。新 attempt002/job23294995 新建各 launch 目录并分层识别原输入的既有 exit2；Slurm 实际 `COMPLETED/0:0`，单节点 g09r1n12、4 个真实核、8 GiB、20 分钟上限、非独占。18 个 off/on MPI child、9 个 collector、6 个跨 P 比较均完成，控制器总墙时 62.4418 s。

| 输入与诊断 | P | owner 点 | free 行 | exact zero 行 | projected 点 | remote queries | repaired |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| unit-box coarse unconstrained | 1/2/4 | 512 | 1268 | 0 | 0 | 0 | 0 |
| unit-box constrained | 1/2/4 | 512 | 1268 | 69 | 0 | 0 | 0 |
| 既有 Y30 coarse-off | 1 | 2176 | 4432 | 0 | 1291 | 0 | 0 |
| 既有 Y30 coarse-off | 2 | 2176 | 4432 | 0 | 1291 | 231 | 0 |
| 既有 Y30 coarse-off | 4 | 2176 | 4432 | 0 | 1291 | 722 | 0 |

逐点总数/自由分量/实际零行与原 BENCH、原 Exodus 全精度点集合以及原小 E 的完整 CSR 对上；九个 off/on 对的 E、field IS 和全部原 Vec 导出逐字节相同。六个 P1→P2/P4 的完整坐标 key 合并里，free/zero/projected/repaired 集合和 displacement 字段均相同。这不等于完整 E 跨 P 相同。全部输入、数值源码与 binary 前后不变，18 个原 launcher 的实际 rank/单核绑定/传输环境/作业 cgroup 记录均保留。

Y30 的 `pressure_constant` 通过，但 `pressure_affine` 原检查在三个 P 都失败（max error `0.076931001931602572`，reference max `6.1720050060719336`）；原程序 exit2 和原 `launch-evidence.passed=false` 均没有改写。外层只在这组精确输入、完整原复现日志、原绑定/传输/清理均闭合时承认诊断完成，不登记数值精度或 PDE 通过。unit-box 原复现检查通过。此次 repaired 都为 0；正向 repaired 分支只有合成协议测试，尚无真实 compute 覆盖。

后处理工具 `transfer_point_projection.py` 用现有压力自由行、原 E 和 coarse coordinate Vec 独立重建 `E * XYZ`；不新建矩阵或调用 MPI。九组实际位移回放通过，Y30 最大距离误差 `8.886119947416683e-16`，box 最大 `3.188872858294072e-16`。它只佐证捕获的最终支撑位移，不独立识别 responder，不证明 global nearest、域外或 Hausdorff 距离。新增 12 项合成正反例在 Windows/WSL 通过。

每组点流仅 24576 B（box）或 104448 B（Y30）。各 P 的诊断墙时约 3.38–7.81 ms，精确值/CPU 增量/进程 since-start HWM 见紧凑证据；此共享节点单样本不是带宽或加速率资格。原始 `native-cpu.stdout` 中 `/proc/self/status` 属于采样 `cat` 子进程，不能当作 `ns_fem` RSS；`ns_fem` HWM 来自各 rank 的 C++ rusage 字段。

紧凑证据为 `experiments/ddconf/evidence/20261120/agent-platform-dawn-transfer-point-23294995.json`。第二次完整小原件归档 1167 件、9498147 B，index SHA `872eb2e0f77e2f871558d36d6098cb2c9f3d85e9cb5389813672227c95af3f0d`；第一失败独立保存，不被新作业覆盖。本节仅登记小诊断/协议证据，PDE 和性能资格均未授予。
