# ns-exo 全身算例 · 逐级扩分与 per-rank 网格 cache 复现指南

> 适用机群：szcs（深超二期），队列 `q_grapes`（独占整节点）
> 算例：`wholebodyFine_cm.e`，49,346,093 四面体 / 10,834,774 顶点 / 27,607,588 自由度
> 代码基线：`baf46b3` + `_recover/szcs-cache-read-20261204.patch`，或集成分支 `integrate/szcs-20261207` 的 `0aef6cc`
> 所有时间/数值均为 2026-12-04～12-06 在 szcs 上的实测；整理于 2026-12-07

---

## 0. 一句话与全景

把网格**按 rank 数预先切好、存成 per-rank 二进制 cache**，之后每换一个规模只做一次"读小规模 cache → 并行 ParMETIS 重分区 → 写大规模 cache"，运行时只读 cache。**不要在目标规模上直接读 Exodus 建网格**（BC 的节点场仍会读一次 Exodus，几十秒量级）。

```
wholebodyFine_cm.e (2.04 GB, Exodus)
        │  ① 一次性：1 rank 串行解析 → 规范布局 HDF5（7.3 GB）
        ▼
topology.h5 (distribution_name=None)
        │  ② 1024 rank 并行读 + ParMETIS → 写 cache
        ▼
cache-fine-1024        (1,024 文件 / 1.2 GB / 47,164 cells/rank)   ~1 h
        │  ③ -mesh_cache_read_ranks 1024
        ▼
cache-fine-8192        (8,192 文件 / 1.3 GB / 6,023 cells/rank)    6 min
        │  ④ -mesh_cache_read_ranks 8192
        ├──────────────► cache-fine-16384-pm (16,384 文件 / 1.6 GB)  7 min
        └──────────────► cache-fine-32768    (32,768 文件 / 2.1 GB) 22 min
                                   │
                                   ▼
                     正式算例：-mesh_cache_read cache-fine-XXXX
                     （网格不再解析 Exodus、不再分区；BC 仍读一次 Exodus）
```

③④ 就是"逐级扩分"：**前 N 个 rank 读旧 cache 的分片，其余 rank 读空网格；随后一次 `DMPlexDistribute` + ParMETIS 把图重切到新 rank 数**。

### 复现最短路径

```bash
R=/home/share/nsls_chenrl/ns-exo-port-20261119

# 0) 确认基座（否则见 §2.2 重建）
ls $R/campaigns/wholebody-fine/cache-fine-1024 | wc -l          # 1024

# 1) 准备 §3.3 的扩分模板，改 5 个变量后提交：
#    8192  ：NEW_RANKS=8192  OLD=cache-fine-1024 / 1024  NEW=cache-fine-8192     64 节点
#    16384 ：NEW_RANKS=16384 OLD=cache-fine-8192 / 8192  NEW=cache-fine-16384-pm 128 节点

# 2) 校验（§4）
python3 verify_cache.py $R/campaigns/wholebody-fine/cache-fine-16384-pm

# 3) 正式算例（§5）：-mesh_cache_read .../cache-fine-16384-pm
```

下面 §1～§5 是每一步的完整命令、预期日志和参考数值。

### 为什么不能一步到位

- Exodus 只能 rank 0 串行解析，整张图落在 rank 0。
- PETSc 的 ParMETIS 分区器在 `src/dm/partitioner/impls/parmetis/partparmetis.c` 里判断 `vtxdist`：**所有顶点都在一个 rank 时改调串行 `METIS_PartGraphKway`**，只有分布图才走 `ParMETIS_V3_PartKway`。
- 实测：32,768 rank 直接读 Exodus 时 rank0 `Q1M=0.96`、其余节点 `0.01`；parmetis / multistage / two-stage 三种做法都卡在 `CreateMesh`，最长一次跑了 **1 h 51 min**，缓存仍然 **0 个文件**。
- 现场还有 one-to-all：rank 0 要构造 32,768 份发送缓冲，内存从 ~90 GB 涨到 142 GB。
- 所以必须先让图"已经分布在足够多的 rank 上"，再并行分区——这就是 cache 扩展。

### `-petscpartitioner_type multistage` 为什么没用

PETSc 自 2020 年提交 `a0058e54`（"partitioner must be set from options explicitly"）起，`DMPlexDistribute()` **不再自动调用 `PetscPartitionerSetFromOptions()`**。应用没显式调用时，命令行上的 `-petscpartitioner_type multistage` 从未进入 DM 的 partitioner 对象；y30 上 16 rank 的 `fine_layout` 哈希与 parmetis 完全相同（`15997f3b047e7db8`），32k 行为也完全不变。
本仓库的补丁顺带修好了这一点（在 `DMSetFromOptions` 之前调用 `SetFromOptions`），但全身没有走 multistage 路线，而是用下面的 cache 扩展。

---

## 1. 前置条件

### 1.1 路径与环境

```bash
R=/home/share/nsls_chenrl/ns-exo-port-20261119
P=$R/ns-exo
C=$R/campaigns/cache32768-20261204
S=$R/campaigns/scale16k-20261205
source $R/jobs/szcs-env.sh          # 必须；否则 launch.sh 找不到 HMPI/UCX
```

| 项 | 值 |
|---|---|
| 调度 | `dsub` / `djob` / `dkill` / `dnode`，`q_grapes` 默认独占（`-x` 只接受 `job`） |
| 每节点 | 608 逻辑核 / 578,560 MB；本项目固定 **128 rank/节点**，3000 MB/rank（≈384 GB/节点） |
| MPI | HMPI（OpenMPI 4.1.6rc4）+ UCX 1.15 |
| 二进制 | `$P/ns_fem`（PETSc 3.25.3，`arch-arm64-gcc-kml-opt`） |
| 提交入口 | 必须走 `experiments/ddconf/platforms/submit.py`；直接 `dsub ... ./ns_fem` 会拉起 N 个独立单 rank 进程 |

### 1.2 代码：必须带 cache 扩展补丁

`-mesh_cache_read_ranks` / `-mesh_two_stage` 不在主线。两种取法：

**A. 集成分支（推荐，若 szcs 的仓库里已有该分支）**

```bash
cd $P
git branch -a | grep integrate/szcs-20261207
git checkout integrate/szcs-20261207
git log --oneline -1                 # 期望 0aef6cc 或其后
```

若分支不在 szcs：从本机的 `_recover/ns-exo-integrate-20261207.bundle` fetch（thin bundle，前提是仓库已有 `7a3a196`），或直接走 B。

**B. 打补丁（基线 `baf46b3`，补丁见本机 `_recover/szcs-cache-read-20261204.patch`）**

```bash
git worktree add --detach /tmp/nsx baf46b3
cd /tmp/nsx
git apply /path/to/_recover/szcs-cache-read-20261204.patch
sha256sum src/fem/mesh_cache.cxx src/fem/ns_exo_overlap_test.cxx
# 期望 9a57b592c205… / 1c754325fef5…
```

补丁内容（2 文件，+99/−4）：

| 文件 | 改动 |
|---|---|
| `src/fem/mesh_cache.cxx` | 新增 `-mesh_cache_read_ranks N`：前 N 个 rank 读原分片，其余 rank 读空网格；头校验改为 `hdr[4]==N` |
| `src/fem/ns_exo_overlap_test.cxx` | 新增 `DistributeMeshExplicit()`；cache 读完后若 `N < commSize` 自动重分区；另加 `-mesh_two_stage` / `-mesh_final_partitioner` |

编译与自检：

```bash
cd $P
make -j16 ns_fem
$P/ns_fem -help 2>&1 | grep -E "mesh_cache_read_ranks|mesh_two_stage|mesh_final_partitioner"
cat build/ddconf-build.json | head -20
```

### 1.3 关键概念：cache 与 rank 数绑死

每个 `rank_XXXXX.bin` 的头部 6 个 int 是 `dim, ncell, nvert, nface, size, owned`，其中 **`size` 是写它时的 rank 数**。默认读的时候要求 `size == commSize`：

```
cache was written with 8192 ranks, was launched with 16384
```

要扩分就必须显式给 `-mesh_cache_read_ranks <旧 rank 数>`：它既跳过这条校验，又触发读后的并行重分区。

---

## 2. 阶段 A：1024 基座 cache

### 2.1 直接复用（多数情况）

```bash
ls $R/campaigns/wholebody-fine/cache-fine-1024 | wc -l      # 1024
du -sh $R/campaigns/wholebody-fine/cache-fine-1024          # 1.2 GB
```

它同时是 1024 rank 正式算例的输入（读取约 7.7 s）。

### 2.2 需要重建时：从规范 HDF5 建，不要从 Exodus 建

历史教训：

- 1024 rank 直接读 2.04 GB Exodus：两次尝试，一次 5.5 h 被超时杀掉，一次给了 11 h 窗口、跑到 5 h 13 m 仍卡在 `CreateMesh`，缓存 0 文件。
- 用"1 rank / 8 rank 写的 `.h5`"：读的时候内嵌分布不对，512 rank 读了 70 分钟无输出。
- 正解：`mesh_cache.py generate` 产出的**规范布局**（`distribution_name: None`）`topology.h5`。读时每个 rank 直接切走自己那一份，图从一开始就是分布的，ParMETIS 真并行。

**(a) 生成 topology.h5（一次性，1 rank 串行）**

```bash
# 输入 2.04 GB Exodus，输出目录里得到 topology.h5（7.3 GB）+ generation.json；约 20–40 min
# 注意：① generate 要求 --ranks 1；② 子进程默认 180 s 超时必须放大；
#       ③ --driver 指向 C++ 产出器（共享盘，不能放 /tmp），--output 是目录不是文件
python3 $P/experiments/ddconf/mesh_cache.py generate \
  --driver  $R/bench/tools/mesh_cache \
  --source  $P/geometry/wholebody/wholebodyFine_cm.e \
  --output  $P/geometry/wholebody/wholebody_h5 \
  --platform szcs --ranks 1 --timeout 5400
```

`--driver` 是当时放在共享盘 `$R/bench/tools/mesh_cache` 的 C++ 产出器；换成你自己的构建产物即可，但**不能放 `/tmp`**（计算节点本地盘，作业里看不到）。

产物 `topology.h5` 的 DM 名固定为 `ns_exo_topology`、`distribution_name=None`（v3.0.0）。这正是"读的时候每个 rank 直接切走自己那份"的前提。

**(b) 1024 rank 建 cache（8 节点 × 128，约 1 h）**

```bash
cat > $C/wrap-cache1024.sh <<'SH'
#!/usr/bin/env bash
set -euo pipefail
R=/home/share/nsls_chenrl/ns-exo-port-20261119
P=$R/ns-exo
RUN=$R/campaigns/wholebody-fine/run-cache1024
export DDCONF_RUN_DIR=$RUN
mkdir -p "$RUN"
source $R/jobs/szcs-env.sh
cd $P
exec bash $P/experiments/ddconf/platforms/launch.sh szcs 1024 $P/ns_fem \
  -skip_petscrc -physics ns -nu 0.035 -outlet_bc rc -outlet_wk_pv 0 -outlet_wk_consistent_jacobian \
  -bc_config $P/cases/boundary/wholebody-cycle/boundary.json \
  -mesh $P/geometry/wholebody/wholebody_h5/topology.h5 \
  -dm_plex_name ns_exo_topology \
  -bc_source_mesh $P/geometry/wholebody/wholebodyFine_cm.e \
  -bench_phase mesh \
  -mesh_cache_write $R/campaigns/wholebody-fine/cache-fine-1024 \
  > $RUN/solve.log 2>&1
SH
chmod +x $C/wrap-cache1024.sh

python3 $P/experiments/ddconf/platforms/submit.py --platform szcs \
  --ranks 1024 --nodes 8 --ranks-per-node 128 \
  --memory-mb-per-rank 2600 --timeout-seconds 14400 --queue q_grapes \
  --name wb_cache1024 --project $P --submission-dir $C/sub-cache1024 \
  -- bash $C/wrap-cache1024.sh
```

实测：`.h5` 装载 2,778 s（46 min）+ 写缓存几分钟，合计约 1 h。物理/BC 选项对"只建 cache"不敏感，沿用正式算例前缀即可；关键是 `-mesh`/`-dm_plex_name`/`-bc_source_mesh`/`-bench_phase mesh`/`-mesh_cache_write` 这五项。

> 备选（未在全身验证）：从 Exodus 起步时用 `-mesh_two_stage -mesh_final_partitioner parmetis`，先在 `simple` 下把网格摊开，再并行重分区。y30 验证通过，但全身仍要付一次 ~90 GB 的 one-to-all。

### 2.3 产物校验

见 §4。

---

## 3. 阶段 B：逐级扩分（核心）

### 3.1 机制

```c
/* mesh_cache.cxx */
cachedRanks = size;                                   /* 默认等于启动 rank 数 */
PetscOptionsGetInt(NULL,NULL,"-mesh_cache_read_ranks",&cachedRanks,&flg);
if (rank < cachedRanks) ReadRankFile(..., rank, ...); /* 前 N 个 rank 读自己的分片 */
else                     /* 其余 rank 读空网格（0 单元） */;

/* ns_exo_overlap_test.cxx, CreateMesh() */
if (cacheRanksSet && cachedRanks > 0 && cachedRanks < commSize) {
  PetscPrintf(comm, "  redistribute cache: %d -> %d ranks with ParMETIS\n", ...);
  DistributeMeshExplicit(dm, ovlp, PETSCPARTITIONERPARMETIS);
}
```

要点：

- 重分区**固定用 ParMETIS**（`typeOverride`），不受 `-petscpartitioner_type` 影响。
- `DistributeMeshExplicit()` 自己调 `PetscPartitionerSetFromOptions()`，并在 `DMPlexDistribute` 后打印 `distribute: partitioner=parmetis overlap=0`。
- 图分布在旧的 N 个 rank 上 → ParMETIS 走 `ParMETIS_V3_PartKway` 并行分支；新多出来的 rank 以空输入参与。
- cache 里**不带 overlap**（`overlap=0`）；细网格 overlap 由正式算例的 `-mesh_fine_overlap 1` 在 `CreateMesh` 后生成。

### 3.2 先在小网格上 smoke test（y30，16 → 32）

```bash
# 16 rank 建（cache 放共享盘；历史上用的 /tmp 只在同一节点有效）
launch.sh szcs 16 $P/ns_fem ... -mesh $P/geometry/y30/fine.e \
  -mesh_cache_write $C/cache-y30-16 -bench_phase setup

# 32 rank 扩
launch.sh szcs 32 $P/ns_fem ... -mesh $P/geometry/y30/fine.e \
  -mesh_cache_read $C/cache-y30-16 -mesh_cache_read_ranks 16 \
  -mesh_cache_write $C/cache-y30-32 -bench_phase setup
```

期望日志：

```
mesh cache: read 518 cells, 170 vertices (138 owned), 244 cached faces per rank
redistribute cache: 16 -> 32 ranks with ParMETIS
distribute: partitioner=parmetis overlap=0
```

`ls $C/cache-y30-32 | wc -l` = 32。这一步 1 分钟，用来确认补丁生效，再上全身。
（`...` 处沿用 §5 的公共选项；y30 的 BC 是 `$P/cases/boundary/y30/boundary.json`。历史那次用 `/tmp/cache-y30-*` 也成功了，但两个作业若落到不同节点就读不到，复现时请用共享盘。）

### 3.3 通用扩分 wrapper

文件名 `wrap-expand8k.sh` / `wrap-expand16k.sh` / `wrap-expand32k.sh`，只改顶部 5 个变量：

```bash
#!/usr/bin/env bash
set -euo pipefail
R=/home/share/nsls_chenrl/ns-exo-port-20261119
P=$R/ns-exo
C=$R/campaigns/cache32768-20261204

NEW_RANKS=16384
OLD_CACHE=$R/campaigns/wholebody-fine/cache-fine-8192
OLD_RANKS=8192
NEW_CACHE=$R/campaigns/wholebody-fine/cache-fine-16384-pm
SUFFIX=16k

RUN=$C/run-expand$SUFFIX
export DDCONF_RUN_DIR=$RUN
mkdir -p "$RUN"
source $R/jobs/szcs-env.sh

# 只建网格、不求解：rc 传输足够；正式求解 ≥8192 时不要设 UCX_TLS（见 §7）
export UCX_TLS=rc,sm,self UCX_IB_GID_INDEX=1 UCX_NET_DEVICES=roceroh0:1 \
       UCX_MAX_RNDV_RAILS=1 OMPI_MCA_coll_hcoll_enable=0

cd $P
exec bash $P/experiments/ddconf/platforms/launch.sh szcs $NEW_RANKS $P/ns_fem \
  -skip_petscrc -physics ns -nu 0.03 -outlet_bc rc -outlet_wk_pv 0 -outlet_wk_consistent_jacobian \
  -bc_config $P/cases/boundary/wholebody-cycle/boundary.json \
  -dm_plex_hash_location -mesh_fine_overlap 1 -mesh_coarse_overlap 1 \
  -vel_petscspace_degree 1 -pres_petscspace_degree 1 -stabilization \
  -mesh $P/geometry/wholebody/wholebodyFine_cm.e \
  -mesh_cache_read      $OLD_CACHE \
  -mesh_cache_read_ranks $OLD_RANKS \
  -mesh_cache_write     $NEW_CACHE \
  -bench_phase mesh \
  > $RUN/solve.log 2>&1
```

> 历史脚本用的是 `-bench_phase setup`；`mesh` 更省（跳过 stencil/粗层），写 cache 发生在更早的 `CreateMesh()` 内，两者都能出 cache。
> `-mesh` 在 cache 模式下不会被用到（保留只为沿用当时验证过的命令形态）。

提交（**`--ranks`/`--nodes` 必须与 wrapper 里的 `NEW_RANKS` 一致**；提交 shell 里也定义同一组变量）：

```bash
NEW_RANKS=16384
SUFFIX=16k
NODES=$((NEW_RANKS / 128))
NEW_CACHE=$R/campaigns/wholebody-fine/cache-fine-16384-pm

rm -rf $C/run-expand$SUFFIX $C/sub-$SUFFIX $NEW_CACHE
python3 $P/experiments/ddconf/platforms/submit.py --platform szcs \
  --ranks $NEW_RANKS --nodes $NODES --ranks-per-node 128 \
  --memory-mb-per-rank 3000 --timeout-seconds 7200 --queue q_grapes \
  --name wb_cache$SUFFIX --project $P --submission-dir $C/sub-$SUFFIX \
  -- bash $C/wrap-expand$SUFFIX.sh
```

> 若 `submit.py` 报找不到运行环境，追加 `--platform-env $R/jobs/szcs-env.sh`（12-07 的回归脚本就需要）。

盯作业：

```bash
djob -u nsls_chenrl
djob -l <jobid> | grep -E "state|startTime|endTime|jobExitCode|systemExitCode"
stat -c "%s %y" $C/run-expand$SUFFIX/solve.log
grep -E "mesh cache: read|redistribute cache|distribute: partitioner|BENCH ready" \
     $C/run-expand$SUFFIX/solve.log | tail -5
ls $NEW_CACHE | wc -l
```

### 3.4 三档实测参数

| 阶段 | NEW_RANKS | 节点 | 旧 cache / read_ranks | 新 cache | 端到端 | 其中 |
|---|---:|---:|---|---|---:|---|
| 1024 → 8192 | 8,192 | 64 | `cache-fine-1024` / 1024 | `cache-fine-8192` | **6 min** | `setup_s=154.3` |
| 8192 → 16384 | 16,384 | 128 | `cache-fine-8192` / 8192 | `cache-fine-16384-pm` | **7 min** | BC 22 s + 重分区 + 写完 |
| 8192 → 32768 | 32,768 | 256 | `cache-fine-8192` / 8192 | `cache-fine-32768` | **22 min** | `setup_s=873.6` |

- 16k 那份从提交到完成约 20 min，其中 **~10 min 花在调度器两次"启动 5 分钟判失败→重试"**（见 §7），真正执行 7 min。
- 中间档不是必须的：直接 `1024 → 32768` 也提交过（`-mesh_cache_read_ranks 1024`），但被调度器反复重启挡住，没有跑成；实际选 8192 是因为它已经在手，且图摊在 8192 个 rank 上，ParMETIS 更快、每 rank 读得更少。
- 也可以**不建**目标规模的 cache，每次运行都用 `-mesh_cache_read_ranks` 现切；但每次多付一次重分区（16k 约 7 min），所以固定规模还是建一次更划算。

### 3.5 可选捷径：32k cache 两两合并成 16k（89 s）

把 `cache-fine-32768` 的 rank `2m` 与 `2m+1` 合并成新 rank `m`：单元表拼接、顶点 gid 重映射、owned 区间重算。实测 **89 s**、平衡度 **1.047**、每 rank 3,011.8 单元。

- 优点：不占集群、极快。
- 代价：每个 rank 拥有两个相邻子块，**不是严格 16k 划分**（子域形状不同；中间界面变成 rank 内部面，halo 反而略小）。
- 当时的合并脚本未入库；若要复用需重写。要求"严格 ParMETIS 16k"时不要用这条路。
- `cache-fine-16384`（合并版）已于 12-05 18:32 按用户要求删除，现只保留 `cache-fine-16384-pm`。

---

## 4. 阶段 C：cache 校验

每次建完都跑一遍；它同时检查**总量、所有权块不变量、空 rank、平衡度**。

```python
#!/usr/bin/env python3
"""verify a per-rank mesh cache:  python3 verify_cache.py <cache_dir>"""
import os, sys, struct, array, statistics

d = sys.argv[1]
files = sorted(f for f in os.listdir(d) if f.startswith("rank_") and f.endswith(".bin"))
n = len(files)
assert n > 0, "no rank_*.bin under " + d
cells, owned, faces, gids = [], [], [], []
for m, f in enumerate(files):
    with open(os.path.join(d, f), "rb") as fh:
        dim, nc, nv, nf, size, ow = struct.unpack("<6i", fh.read(24))
        assert size == n, (f, size, n)          # 头里的 rank 数必须等于文件数
        fh.seek(24 + 16 * nc)                   # cells: nc * 4 个 int32
        g = array.array("i"); g.fromfile(fh, nv)  # global vertex ids
    cells.append(nc); owned.append(ow); faces.append(nf); gids.append(g)

offs = [0]
for m in range(n):
    offs.append(offs[-1] + owned[m])

bad = 0
for m in range(n):
    cnt = sum(1 for x in gids[m] if offs[m] <= x < offs[m + 1])
    if cnt != owned[m]:
        bad += 1

s = sorted(cells)
print("files=%d cells=%d owned=%d faces=%d" % (n, sum(cells), offs[-1], sum(faces)))
print("block_mismatch=%d empty=%d" % (bad, sum(1 for c in cells if c == 0)))
print("cells/rank min=%d p1=%d median=%.0f mean=%.1f p99=%d max=%d max/mean=%.3f"
      % (s[0], s[n // 100], statistics.median(cells), sum(cells) / n,
         s[n * 99 // 100], s[-1], s[-1] / (sum(cells) / n)))
```

参考值（全部通过才算对）：

| cache | 文件数 | 大小 | cells | owned | faces | max/mean | min / median / max |
|---|---:|---:|---:|---:|---:|---:|---|
| `cache-fine-1024` | 1,024 | 1.2 GB | 49,346,093 | 10,834,774 | 10,519,704 | — | — |
| `cache-fine-8192` | 8,192 | 1.3 GB | 49,346,093 | 10,834,774 | 10,519,704 | — | — |
| `cache-fine-16384-pm` | 16,384 | 1.6 GB | 49,346,093 | 10,834,774 | 10,519,704 | **1.050** | 1,869 / 3,026 / 3,161 |
| `cache-fine-32768` | 32,768 | 2.1 GB | 49,346,093 | 10,834,774 | 10,519,704 | **1.049** | 1,144 / 1,510 / 1,580 |

`block_mismatch` 必须为 **0**，`empty` 必须为 **0**。

---

## 5. 阶段 D：正式算例

### 5.1 16k 的核心选项

完整 wrapper 见 szcs 上 `$S/wrap-16k.sh`（由 `$R/campaigns/scale32k-20261205/wrap-32k.sh` 改 4 处生成：RUN、`launch.sh szcs 16384`、`cache-fine-16384-pm`、`ckpt-16k`）。核心：

```bash
launch.sh szcs 16384 $P/ns_fem \
  -skip_petscrc -physics ns -nu 0.035 -outlet_bc rc \
  -outlet_wk_pv 0 -outlet_wk_consistent_jacobian \
  -bc_config $R/campaigns/a4-amp08-20261204/a4/boundary/boundary.json \
  -mesh $P/geometry/wholebody/wholebodyFine_cm.e \
  -mesh_cache_read $R/campaigns/wholebody-fine/cache-fine-16384-pm \
  -mesh_coarse $P/geometry/wholebody/wholebodyCoarse_cm.e -mesh_coarse_repart wrap \
  -dm_plex_hash_location -mesh_fine_overlap 1 -mesh_coarse_overlap 1 \
  -vel_petscspace_degree 1 -pres_petscspace_degree 1 -stabilization \
  -ts_type bdf -ts_bdf_order 1 -ts_adapt_type none -dt 0.01 -ts_max_steps 20 \
  -snes_max_newton_it 40 -ksp_gmres_restart 60 -ksp_max_it 600 \
  -pc_type asm -pc_asm_type restrict -pc_asm_dm_subdomains \
  -sub_pc_type ilu -sub_pc_factor_levels 3 \
  -checkpoint_dir $S/ckpt-16k -checkpoint_every 1 -checkpoint_keep 5 \
  -bench_phase transient
```

- **不要**给 `-mesh_cache_read_ranks`（16,384 个 rank 各读自己的分片）。
- cache 模式下 `-mesh` 不参与建网格，**只作为 BC 源**（`-bc_source_mesh` 缺省继承 `-mesh`）；BC 的节点场/侧集仍要读一次那份 2.04 GB 的 Exodus，约 20–30 s。
- BC 用 a4 系列那套（`inlet_scale 1.0768`）；准确路径/其余选项以 `$S/wrap-16k.sh` 为准。
- 16k 正式运行**不要**设置 `UCX_TLS=rc`：官方文档与实测都表明 ≥4096 rank 时 per-peer RC QP 会耗尽；不设 `UCX_TLS`（HMPI 自动选择）或显式 `ud,sm,self` / `rcud`。
- 提交参数：`--ranks 16384 --nodes 128 --ranks-per-node 128 --memory-mb-per-rank 3000 --timeout-seconds 14400 --queue q_grapes`。

### 5.2 预期时间线（16k，官方通信配置）

| 阶段 | 实测 |
|---|---|
| BC 读取 + 广播 | ~22 s |
| `mesh cache: read 3010 cells, 746 vertices (310 owned), 81 cached faces per rank` | 秒级 |
| 粗网格 wrap（`grid-located` + `majority owners`） | 合计 33 s（定位 ~20 s） |
| `hierarchy_partition_overlap_combined` | 1,049–1,112 s |
| `BENCH ready setup_s` | **1,230–1,375 s** |
| UCX 错误 | **0**（官方配置） |

对照：1024（16×64）setup 963 s、8192 setup 868 s。**16k 的 setup 没有随 rank 数爆炸，分区/装载已经不是瓶颈。**

### 5.3 16k 现在的真正卡点（与分区无关）

1. **粗网格直接解（MUMPS）**：粗系统只有 3,773 节点 / ~7–11k 自由度，摊到 16,384 rank 不足 1 自由度/rank。16k 实测：分解 **3,800 s** 后刷 **1,170 万条** `MUMPS_BUF_SEND_1INT`，日志 844 MB。出路是"每个 rank 持完整小矩阵做冗余串行 LU"（`src/fem/centerline_pc.cxx`，约 40–60 行）。
2. **粗网格 wrap 的 244 GB 稠密数组**：`WrapMajorityOwners()` 里 `votes[ncells × size]` 在 16,384 时是 1,860,253 × 16,384 × 8 B ≈ 244 GB，wrap 做完立刻 SEGV。已由稀疏 votes（`abe24c3`）修掉，16k 上 vote 28–33 s。
3. **UCX RC QP**：128/64 进程每节点都失败，与进程密度无关；官方配置（不设 `UCX_TLS`）解决。

---

## 6. 成本一览（rank × 墙钟，粗算）

| 步骤 | 规模 | 墙钟 | 机时（粗算） |
|---|---:|---:|---:|
| topology.h5 生成（1 rank 串行） | 1 | 20–40 min | ~0.5 core·h |
| 1024 基座 cache | 1,024 | ~1 h | ~0.9 k core·h |
| 1024 → 8192 | 8,192 | 6 min | ~0.8 k core·h |
| 8192 → 16384 | 16,384 | 7 min（+ 调度重试） | ~1.9 k core·h |
| 8192 → 32768 | 32,768 | 22 min | ~12 k core·h |
| 32k → 16k 合并 | 本地 | 89 s | 0 |
| 16k 正式算例 setup | 16,384 | ~23 min | ~6.3 k core·h |

建议：**先在 y30 上验证机制，再按 8192 → 16384/32768 走**；每换一个 rank 数都要重建一份 cache，但之后所有作业都只读它（秒级）。

从零到"能跑 16k"的墙钟：基座 ~1 h（已存在则 0）+ 6 min（8192）+ 7 min（16k）≈ **15 min ～ 1 h 15 min**，不含排队和调度重试。

---

## 7. 故障排查

| 现象 | 原因 | 处理 |
|---|---|---|
| `cache was written with 8192 ranks, was launched with 16384` | 忘了 `-mesh_cache_read_ranks` | 加上，且必须等于旧 cache 的 rank 数 |
| `-mesh_cache_read_ranks N must be in [1,size]` | N 大于启动 rank 数 | 检查 `--ranks` 与 wrapper |
| 作业 `startTime` 每 ~5 min 刷新，无 `scheduler.log`，`jobExitCode=0`、`systemExitCode=12008` | 调度器 step 启动超时（1.6 万–3.3 万个 replica 在繁忙时段起不来），`job.sh` 从未执行 | 重新提交/换时段；不是代码问题。16k build 第 2 次启动才成功 |
| `CreateMesh` 长时间无输出，rank0 `Q1M≈1`、其余 `≈0` | 走了旧路：串行 Exodus + 单 rank 图 → 串行 METIS | 改走 cache 扩展 |
| 32k 建 cache 收尾 `jobExitCode=3`，日志 `DDCONF_LAUNCH_ERROR evidence record unreadable` | 收尾收集 rank 记录时个别文件读失败（16k 也报同类，`systemExitCode=10001`） | cache 已完整写出；校验通过即可忽略 |
| 16k wrap 后立刻 `PETSC ERROR: Caught signal 11 SEGV` | `votes[ncells × size]` 稠密数组爆内存（244 GB） | 用稀疏 votes（`abe24c3` / 集成分支） |
| 16k `TS step=0` 后 `failed to create RC QP` | per-peer RC QP 耗尽 | 不设 `UCX_TLS`，或用 `ud,sm,self` / `rcud` |
| 16k 粗解 `MUMPS_BUF_SEND_1INT` 刷屏 | 粗系统 <1 自由度/rank | 改冗余串行粗解（未完成） |
| `dkill` 卡在 `TERMINATE` 十几分钟 | 大作业 step 回收慢 | 等待；不要不带 jobid 地 `dkill --force` |
| 删 16k/32k cache 很慢 | 并行 FS 上几万个小文件 | `nohup bash -c "rm -rf ..." &` 后台删 |
| `.h5` 读 512/1024 rank 卡 70 分钟 | 文件里内嵌了小 rank 数分布 | 用 `mesh_cache.py generate` 的规范布局（`distribution_name: None`） |

---

## 8. 目录与脚本清单（szcs）

| 内容 | 路径 |
|---|---|
| 细/粗网格 | `$P/geometry/wholebody/wholebodyFine_cm.e`、`wholebodyCoarse_cm.e` |
| 规范拓扑 | `$P/geometry/wholebody/wholebody_h5/topology.h5`（7.3 GB） |
| 1024 seed cache | `$R/campaigns/wholebody-fine/cache-fine-1024` |
| 8192 cache | `$R/campaigns/wholebody-fine/cache-fine-8192` |
| 16k 严格 cache | `$R/campaigns/wholebody-fine/cache-fine-16384-pm` |
| 32k cache | `$R/campaigns/wholebody-fine/cache-fine-32768` |
| 扩分 wrapper | `$C/wrap-expand8k.sh`、`wrap-expand16k.sh`、`wrap-expand32k.sh` |
| 扩分运行目录 | `$C/run-expand8k/`、`run-expand16k/`、`run-expand32k/` |
| 16k 正式算例 | `$R/campaigns/scale16k-20261205/wrap-16k.sh`、`run-16k/`、`ckpt-16k/` |
| 8192 正式算例 | `$R/campaigns/scale8k-20261205/wrap-8k.sh` |
| 32k 正式模板 | `$R/campaigns/scale32k-20261205/wrap-32k.sh` |
| 提交器 | `$P/experiments/ddconf/platforms/submit.py`、`launch.sh`、`launch.py` |
| 驱动 | `$P/experiments/ddconf/mesh_cache.py` |

---

## 9. 参考

- 补丁恢复与集成分支：[_recover/README.md](_recover/README.md)
- 全身算例数据（含 cache 表、16k setup 分解）：[wholebody-simulation-summary.md](wholebody-simulation-summary.md)
- 性能/通信汇总：[ns-exo-模拟与性能数据汇总.md](ns-exo-模拟与性能数据汇总.md)
- 12-04～12-06 实测过程（含 32k 三次失败、multistage 不生效、8192/16k/32k 扩分日志）：[_session_digests/20261207-ns-exo 超大规模并行测试规划 (3).md](<_session_digests/20261207-ns-exo 超大规模并行测试规划 (3).md>)

---

## 附录 A：补丁语义速查

| 选项 | 作用 |
|---|---|
| `-mesh_cache_read <dir>` | 读 per-rank cache 重建 DM（默认要求 `hdr[4]==commSize`） |
| `-mesh_cache_read_ranks N` | 声明 cache 是 N 个 rank 写的；前 N 个 rank 读，其余读空；若 N<commSize 自动并行重分区 |
| `-mesh_cache_write <dir>` | 把当前分布式网格写成 per-rank 二进制（每个 rank 一个文件） |
| `-mesh_two_stage` | 从文件加载时第一段用 `simple` 分区器（便宜），加载后再显式二次分发 |
| `-mesh_final_partitioner <type>` | 两段式的第二段分区器，默认 `parmetis` |
| `-dm_distribute_overlap <n>` | 显式分发时的 overlap；建 cache 用 0 |

日志锚点：

```
mesh cache: read <ncells> cells, <nverts> vertices (<owned> owned), <nfaces> cached faces per rank
mesh cache: rank <r> writes cells=... verts=... owned=...     # 每个 rank 一行
redistribute cache: 8192 -> 16384 ranks with ParMETIS
distribute: partitioner=parmetis overlap=0
BENCH ready setup_s=...
```

补丁指纹：

| 项 | 值 |
|---|---|
| patch SHA256 | `2af1b11af7af38440bb97407c7114dbd915ccba8d1b43f1a9c83b90f0a85dc31` |
| `mesh_cache.cxx` SHA256 | `9a57b592c20559703cac024df335f79b00a73406a9e88a5d7df1ddf9a719c32b` |
| `ns_exo_overlap_test.cxx` SHA256 | `1c754325fef5da76b7461f7ca7a3dacf0f02cc1be9a8c63f409f9d92f694d685` |

## 附录 B：当前代码状态（2026-12-07）

- 这份补丁从未进过 git。12-05 13:37 同步 szcs 时被 `git stash push -u` 收走，源码 reset 回 `db78e18`，因此**主线 checkout 里搜不到 `-mesh_cache_read_ranks`**。
- 12-07 用归档日志重放恢复，与 szcs stash 的 SHA256 逐字节相同；已提交 `recover/cache-read-20261204`（`467d5ce`，父 `baf46b3`）并合入 `integrate/szcs-20261207`（`0aef6cc`，另含 sparse votes `e5eebab`、centroid grid `30a92c3`）。
- 主线 `codex/ddconf-rc-integration` 仍停在 `7a3a196`；**1024 回归被 core-hour 配额拦住**，通过后才 fast-forward。T6 上已交叉验证：sparse votes 与基线逐项相同（`|W|=53610 reassigned=26645 multiVote=53610`，owned 647/2213）。
- 已有的 `cache-fine-16384-pm` / `cache-fine-32768` 是 12-04/12-05 用当时带补丁的二进制建好的，**可以直接用**；要重建才需要上面的代码。
