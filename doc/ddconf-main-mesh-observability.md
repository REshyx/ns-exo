# 主程序 mesh 构造：551 冻结源的只读判别

此记录针对 v9 冻结 APP `551559f4c0081bad3c69f0ac9b3a7b8e1dd6aade`，不修改它、不投作业，不预先判断实际 P128/P256 的瓶颈。`src/fem/ns_exo_overlap_test.cxx` SHA 为 `9761085c96fca198570cab585da2eef75d57bf53fe558f8c2adf0962c84551a8`，`src/common/bc_data.cxx` 为 `b8688215180bee4ace9252ec865ca8f94df9b4b97e30a27bf38b06675d5e3348`；与实际 SZ 冻结文件逐字节 hash 相同。

主程序的 `phase=mesh` 与 B61 生成/reader 是不同路径。B61 conversion 已通过只证明 producer 阶段，详见 [转换观测](../experiments/ddconf/evidence/20261120/b61-v9-conversion-audit.json)。独立 raw/prewrite 比较、精确 P reader、主程序 mesh、PDE 的门槛仍须各自满足。

## 最后完整事件能定位到哪里

`BENCH construction_stage` 是现有调用**返回以后**的事件，不是入口 heartbeat。以下按实际执行顺序列出；缺少后一个事件只缩小范围，不等于已确定该范围内哪个函数慢。

| 最近完整事件或普通输出 | 仍未完成的下一个范围 | 能确认和不能确认的事 |
|---|---|---|
| 尚无 `Mesh inputs:` | public Python 前置输入/证明哈希、binary snapshot、launcher/MPI/PETSc 初始化、BC 配置与选项解析 | 区分 run.json/command/rank-placement 是否出现。不能把 public 前置工作算作 MPI mesh import。 |
| `Mesh inputs:` 或 `Boundary Exodus fields` | `BcDataReadExodus`：root 读原 Exodus 全节点字段、所有 rank 分配和广播、每 rank 建本地 grid | fields 这一行在 root 读完 coords/识别字段后、读取 nodal variables 前打印。不是 BC 读取完成。 |
| `construction_stage ... bc_exodus_read_broadcast_index_combined` | `BcDataLoadTimeTables` | BC 原始数组、四次大广播和每 rank grid 均已返回；该事件没有给读/广播/grid 的独立耗时。 |
| `... bc_time_tables_combined`，随后 `CreateMesh:` | `DMSetFromOptions` 的 file load/build/default distribution，随后 DMSetUp/CoordinatesLocalSetUp | 即使输入是 HDF5，这段也包括主程序的 ParMETIS 初分区。不能单凭 `CreateMesh:` 无后续就归因于 HDF5 I/O。 |
| `... fine_load_build_partition_combined` | 可选的 coarse generate/load | fine 的选项载入、默认分区和 coordinate-local setup 已返回；尚未加最后的 fine overlap=1，也未建 primary FE/section。 |
| `... coarse_generate_load_combined` | hierarchy wrap/recut/overlap | RAS/centerline 的该可选粗网格工作为空；hand 才加载独立 coarse mesh。不能据空工作提前判断后续 coarse PC 成本。 |
| `Apply level overlap` 或 `... fine_overlap_request` | 当前/后续 level overlap、DM replacement/relink 和相关设置 | overlap_request 是嵌套事件且调用可能因已有足够 overlap 而 no-op；需结合实际 halo/local-cell 输出。不能把它再加到 parent hierarchy cost。 |
| `... hierarchy_partition_overlap_combined` / `BENCH mesh_time` | hierarchy quality、owned/vtk 标签、halo 统计、Face Sets 分类、可选 view、BC coordinate 小样本 | 这是 `mesh_diagnostics_bc_verify_combined` 的前段。包含逐 cell/face 的诊断，不只是 BC 查点。benchmark 模式跳过旧 ReportLocateFineOnCoarse，尽管标题含 locate。 |
| `... mesh_diagnostics_bc_verify_combined` | SetupDiscretization：FE/DS、稳定化 metric 预计算、boundary/section、每 level closure index | 所有上述 mesh 诊断已返回；尚无 primary FE 的完整成功。 |
| `Boundary field sampling:` / `P1-P1 stabilization enabled` | FE/DS 后续设置、metric cache、MeshEstimateHCell、边界注册、coarse disc copy、closure index | 这些普通输出是内部位置线索，不是整个 FE 阶段完成事件。`Precomputed element metric tensors`、`Characteristic cell size`、`Face Sets:` 可继续缩小范围。 |
| `... discretization_boundaries_combined`，但无 `BENCH mesh` | mesh 模式下主要是 BenchMeshSignature 的 global vector/section、cell counts、coordinate/cone layout hash | linear/transient 模式还会先调用 WkBuildStencils；不能把两种 phase 的这一空档混称同一工作。 |
| `BENCH mesh ... fine_dofs=...` | 非mesh模式的 coarse PC/centerline create+transfer；随后 ready | 此处才有实际 global primary free DOF。`phase=mesh` 跳过 Wk stencil、coarse PC、centerline PC；它通过不代表那些后续成本已测量。 |
| `BENCH ready` / `BENCH memory stage=ready` | mesh 模式只剩完成内存/对象清理；linear/transient 才进入装配与求解 | ready 行不是进程成功。必须等 public result、launcher/dependency/输入前后身份及 native 终态。 |

主调用位置：`ns_exo_overlap_test.cxx:4958–4988`（BC 与 CreateMesh/FE），`3540–3631`（mesh），`3754–3828`（discretization），`4894–4939`（BenchMeshSignature），`5015–5050`（Wk/coarse/centerline/ready/求解分流）。

## BC 全局副本仍存在

`bc_data.cxx:224–281` 只让 rank0 `ex_open/BcDataReadExodusLocal/ex_close`，通过 duplicated communicator 广播 error、N/dim，然后每个非root rank 分配完整数组，依次广播 coords、normal、speed、pressure。配置使用 constant pressure 或无 amplitude 时，数组仍全部分配。每 rank 都调用 `BcDataBuildGrid`（294–327），对全部 N source 节点计算 bbox/64-bin-per-axis 网格并插入 linked lists。

这部分持久分配的源代码量级为 `8*N*sizeof(PetscReal) + N*sizeof(PetscInt) + gridCells*sizeof(PetscInt)`。实际 N=7,183,990、double/int32 下，前两项为 488,511,320B/rank，加实际 grid-head 约 1MB，合计约 489.6MB/rank、128rank 节点约 62.67GB。它是分配公式，**不是实测 RSS 或全部内存预算**；rank0 读入时另有 xyz 与 nodal temporary vectors，Exodus、MPI、allocator、file cache、DMPlex/FE 均未包含。HDF5 topology cache 不移除这个成本。

`BcDataFindNearest`（330–376）每次查询访问相邻27个 grid bins 内候选节点，`BcDataSampleField` 可取 nearest 或 nearest-two。当前 grid 分辨率没有随 N 自动扩展；实际查询成本取决于空间分布与调用次数，本记录不先认定它是瓶颈。

**`BcDataVerifyMeshCoords`（426–464）只是 rank0 最多20个 local vertices 的诊断。** 它仅打印 mismatches，未据 mismatches 抛错，既不是全局坐标相等证明，也不是遍历全部顶点的大循环。不能把这一行替代独立全 E/I/L admission 或完整 BC 系统验证。

## HDF5 初始分片、ParMETIS 与 overlap

实际 PETSc 源根是 `/home/share/nsls_chenrl/ns-exo-port-20261119/software/petsc`。storage3 native load 先平衡顶层 cell 文件段，再递归仅补其 cone 引用的 lower points，见 `plexhdf5.c:2616–2681`；这个 direct-load 的配置/数学证明与 B61 reader 一致。

主 app 接着走默认分区：`plexcreate.c:6044` 初始化 `distDefault=true`；file load 后 `4907–4909` 的 Copy_Internal/Replace 保留原 DM 的 default（127–128）。`DMSetFromOptions_Plex:5456–5478` 读取 `-dm_distribute` 并调用 partitioner 的 SetFromOptions/Distribute。controlled 指定 `-petscpartitioner_type parmetis`，主程序 benchmark 将初始 overlap 强制为0；然后才在 `DistributeHierarchyOverlap` 中请求 fine overlap=1。因此不能以 B61 reader 的 `repartition_after_load=false/overlap0` 冒充主 app 的实际配置。

RAS/centerline 默认 `mesh_coarse_repart=none`，没有后续显式全层 ParMETIS recut；它们的 initial recut 在 DMSetFromOptions 内。hand 的 `wrap` 在 coarse load 后调用 WrapDistributeCoarse，再对 levels 加 overlap。`mesh_repart_both` 或 serial-first 是另外选项，不能在现有 controlled 失败后自动启用。

## FE/section 与实际记录的边界

SetupDiscretization 内除创建 P1 velocity/pressure FE 和 DS 外，还会在 fine/coarse 预计算每个 local cell 的稳定化 metric（1041–1079）、估算 h、注册 essential/natural BC、复制 coarse discretization，并为每 level 调 `DMPlexCreateClosureIndex`。已有计时合并这些工作，不应假设 FE 阶段只是创建两个小 FE 对象。global vector/section 的部分 lazy 工作还可延后至 BenchMeshSignature。

`BenchmarkConstructionStage`（2161–2175）是最大/最小 rank-local elapsed，起点没有 barrier，不能叫严格同步 makespan。其 `BenchmarkMemory` 是 process `getrusage.ru_maxrss` 的 min/max/sum，历史 HWM 非 current RSS，也非 per-node snapshot，shared pages 可重复计入。`BENCH mesh_time` 的三个值则是 rank0 local timestamp 差，并可包含嵌套日志开销；不要与 construction_stage 或 parent/child 再相加。

本次源核另外发现551残差/雅可比的 `StabLookupMetric` 以 volume 识别 G 并使用静态 lastVol；等体积不同 metric、跨DM缓存与线性查找问题已交数值 agent 修复。**formal PDE 等待审定的新数值 cohort；几何 prepare/reader 与无残差的主 mesh 可独立推进。** 已核 `dtds.c:692/2582` 合法分配 numConstants+3，2609–2631 三个附加槽是 fieldI/fieldJ/volume，因此不能把这一问题称作已确定越界。P0 auxiliary 方案由数值 agent 负责，本记录不热改551。

## 实际只读命令

下面只读 run 小日志与 metadata，不执行 solver 或读取 mesh payload。持续观测可另保存原文/时间，但不要把早期 rank-placement 的启动窗口说成覆盖全程。

```bash
RUN=/absolute/path/to/runs/ddconf/CAMPAIGN/RUN_ID
JOB=actual_own_job_id
/usr/bin/python3.9 - "$RUN" <<'PY'
from collections import deque
import json,sys
from pathlib import Path
r=Path(sys.argv[1]);p=r/'solve.log'
prefix=('Mesh inputs:', 'Boundary Exodus fields', 'CreateMesh:',
        'BENCH construction_stage', 'BENCH memory', 'BENCH mesh_time',
        'Apply level overlap', 'ParMETIS recut', 'Mesh hierarchy',
        'Overlap/ghost/locate', 'Face Sets by level', 'BcDataVerifyMeshCoords:',
        'Boundary field sampling:', 'P1-P1 stabilization',
        'Precomputed element metric', 'Characteristic cell size',
        'BENCH mesh ', 'BENCH ready')
recent=deque(maxlen=30)
if p.exists():
    with p.open(errors='replace') as f:
        for line in f:
            if line.startswith(prefix): recent.append(line.rstrip())
print('\n'.join(recent))
for name in ['run.json','result.json','launch-evidence.json']:
    p=r/name
    if not p.exists(): print(name,'not-yet-present');continue
    d=json.loads(p.read_text())
    print(name,json.dumps({k:d.get(k) for k in ['status','passed','scope','phase','request','execution']},ensure_ascii=False))
PY
djob -ll -J "$JOB"
djob --step -J "$JOB"
```

最后完整 construction_stage 缩小调用范围，不能区分该合并范围内的子函数。其对应 `BENCH memory construction_*` 会先于 construction_stage 打印；若只看到前者，主工作已返回但计时汇总/后续输出边界可能还未完成。要同时保留 native exit/reason、实际 hosts/PIDs/cpu mask/cgroup、CPU累计和RSS/cache，不从一次延迟刷新的 native 数字判断停滞。

禁止在 login 上读取同数值 `/proc/PID` 或本地 cgroup 冒充 compute 证据，也不 attach 调试器、注入新step或修改冻结代码。成功后可用已有 petsc.log 的 DMPlex/partition events 辅助分解；若实际失败停在合并阶段，先保留原始结果，再由新分支/新cohort补必要观测，不能在活 APP 热改或直接给未测量的性能结论。
