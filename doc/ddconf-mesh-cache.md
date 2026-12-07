# 网格缓存（per-rank 二进制缓存）：把 5 小时网格相变成一次性

本文记录 2026-11-24 在 szcs 上完成的网格缓存方案：实现、实测结果、坑、使用方式。
所有数字都是当日在 szcs 上跑出来的；标注"预期/外推"的除外。

- 分支 `codex/ddconf-integration`，提交 `23f3041`（缓存实现）、`152ba1b`（采样窗口修复）、`7a17c78`（定向修复）、`489defe`/`3b6e7b2`（收尾）
- 代码：`src/fem/mesh_cache.cxx` / `.hxx`（唯一实现）、`tools/cache_probe.cxx`（验收工具）、`src/fem/ns_exo_overlap_test.cxx`（两行转发）、`Makefile`（`build/fem/mesh_cache.o`、`cache_probe` 目标）
- 产物：`$ROOT/campaigns/wholebody-fine/cache-fine-256`（256 文件 / 1.2 GB），`$ROOT/campaigns/mc-coarse/cache-128`、`cache-256`、`$ROOT/campaigns/mc-medium/cache-128`
- 相关文档：`doc/ddconf-cache-cost-notes.md` 是**另一条路线**（HDF5 转换）的成本口径，读回 292 s 比 `.e` 的 236 s 更慢，已放弃；本文是每 rank 一个二进制文件、直接重建 DMPlex 的路线

## 0. 一句话结论

**网格相从"每次重付"变成"一次性"**：全身 4,934 万单元网格，同一 rank 数（256），网格相从
**16,481.6 s（4.58 h）降到 27.4 s（602×）**，而且 `fine_cells` / `fine_dofs` / 边界标签逐类计数 /
`BcDataVerifyMeshCoords` 四项与直读**逐字相同**。缓存一次性生成（4.58 h），256 文件 / 1.2 GB，之后每次求解只付 27 s。

小算例上同样的结论：全身粗网格（186 万单元）181.6 s → 0.49 s（372×，128 rank）；
患者 medium + 手工粗网格 59.6 s → 0.71 s（84×）。

## 1. 怎么用

```bash
# 一次性：生成缓存
--case wholebody --method ras --phase mesh -- -dt 0.01 -mesh_cache_write <cache-dir>

# 之后每次求解：读缓存（rank 数必须与写缓存时一致）
--case wholebody --method hand --phase transient -- ... -mesh_cache_read <cache-dir>
```

- `-mesh_cache_write/read` 必须放在 `run.py` 的 `--` 之后（STRUCTURAL 只放行 `--` 之后的非结构性选项）；
- 缓存只覆盖**细网格**；`-mesh_coarse`（手工粗网格）照旧单独加载，两者互不影响；
- BC 数据仍从 `-bc_source_mesh`（默认 `-mesh`）读，只读侧集/节点场，不重建网格。

## 2. 实测结果

### 2.1 端到端网格相

| 算例 | rank | 直读 `.e` | 读缓存 | 加速 |
|---|---|---|---|---|
| y30（8,477 单元） | 4 | 0.147 s | 0.018 s | 8× |
| y30 + 手工粗网格（`coarse-off`） | 4 | 0.117 s | 0.026 s | 4.5× |
| 患者 medium（1,668,027 单元）+ 手工粗网格（156,679 单元） | 128（1 节点） | 59.6 s | 0.71 s | 84× |
| 全身粗网格（1,860,253 单元 / 669,504 自由度） | 128（1 节点） | **181.6 s** | **0.49 s** | **372×** |
| 全身粗网格，同上 | 256（2 节点） | 178.4 s | 0.58 s | 308× |
| **全身细网格（49,346,093 单元 / 27,607,588 自由度）** | **256（2 节点）** | **16,481.6 s** | **27.4 s** | **602×** |

各次对照的 `BENCH mesh` 完全一致：

```
全身粗直读 : fine_cells=1860253 fine_dofs=669504
全身粗缓存 : fine_cells=1860253 fine_dofs=669504
medium+hand 直读 : fine_cells=1668027 fine_dofs=899569 coarse_cells=156679 coarse_dofs=71611
medium+hand 缓存 : fine_cells=1668027 fine_dofs=899569 coarse_cells=156679 coarse_dofs=71611
细网格 直读 : fine_cells=49346093 fine_dofs=27607588
细网格 缓存 : fine_cells=49346093 fine_dofs=27607588
```

细网格那组的完整对照（256 rank，同一份网格的两条路径）：

| 项 | 直读（同时写缓存） | 读缓存 |
|---|---|---|
| `fine_load_partition_s` | 16,481.6 s | **27.4 s** |
| `overlap_wrap_s` | 497.7 s | 18.1 s |
| `fine_cells / fine_dofs` | 49346093 / 27607588 | 49346093 / 27607588 |
| `level 0 faces wall/inlet/outlet/other` | 10537628/919/44114/0 | 10537628/919/44114/0 |
| 每类顶点数 | 5277145/528/29643 | 5277145/528/29643 |
| `BcDataVerifyMeshCoords` | 20 顶点 / 0 不符 | 20 顶点 / 0 不符 |
| 定向修复单元数 | 0 / 49,346,093 | — |
| 缓存面匹配 | — | 10,519,704 / 10,519,704 |

### 2.2 网格本身是否等价（不是"能读回来"，是"读回来的是同一个网格"）

- `tools/cache_probe.cxx`（独立验收工具，`make cache_probe`）：y30 在 **4/8/16/32/48/64 rank** 全部 `PASS`
  - 全局单元数、全局顶点数一致；
  - **每个局部单元的 4 个顶点坐标集合逐位一致**（单元顺序保持，0 个不匹配）；
  - **重建网格的非正 Jacobian 单元数必须为 0**（见 §3.3）；
  - `Face Sets` 直方图（每个 face set id 的面数）每个 rank 完全一致。
- 全身粗网格 128 rank：应用内标签逐类计数一致

  ```
  level 0 faces wall/inlet/outlet/other 1242015/434/15769/0  verts 619265/261/12622
  ```

  直读与缓存两次完全相同；缓存面 1,246,176 / 1,246,176 全部匹配；`BcDataVerifyMeshCoords: checked 20 vertices, mismatches 0`。
- 全身粗网格 256 rank 同样一致：`1250147/484/15769/0`、顶点 `625453/304/12622`，写与读逐字相同。

### 2.3 物理等价（y30，3 个时间步，4 rank）

不只网格相：缓存网格上跑真实物理，结果与直读**逐位一致**。

| | accepted | Newton | KSP | solution_norm | SNES 首步范数 |
|---|---|---|---|---|---|
| 直读 | 3 | 8 | 164 | 358.49144104420247 | 0.0635266 |
| 写缓存 | 3 | 8 | 164 | 358.49144104420247 | 0.0635266 |
| 读缓存 | 3 | 8 | 164 | 358.49144104420247 | 0.0635266 |

KSP 迭代数（23/21…）与每步残差也相同，说明重建出来的**离散系统是同一个**，不只是"看起来像"。

### 2.4 唯一允许的差异：`fine_layout`

`fine_layout` 的哈希里含**局部点号**和局部坐标向量顺序，重建后点号必然不同，所以：

```
直读: fine_layout=898d4191477d77b6     缓存: fine_layout=176d2bf833a929eb
```

**不要在缓存运行与直读运行之间比较 `fine_layout`。** 判断"同一次实验"用 `fine_cells / fine_dofs` +
标签逐类计数 + `cache_probe` 的单元坐标比对。自由度编号顺序不同，但离散系统是同一个。

## 3. 实现要点（踩过的坑，别重犯）

### 3.1 全局顶点号必须"按 rank 分块"

`DMPlexCreateFromCellListParallelPetsc(comm, dim, numCells, numVertices, NVertices, ...)` 的约定是
**每个 rank 拥有连续一段全局顶点号** `[Σ_{q<r} n_q, +n_r)`，`numVertices` 是本 rank 拥有数、
各 rank 之和必须严格等于 `NVertices`。

早前那一版原型用"按坐标排序去重、把顶点分给最小 rank"的读法，**不满足**这个约定：编号不是按 rank
分块的，API 会把顶点归错 rank，几何被打乱，而单元数照样正确——所以旧工具"看起来能用"只是没人检查过坐标。

正确做法（已实现）：

1. 写入端用 `DMPlexGetVertexNumbering(dm, &IS)`：这个编号**天然按 rank 分块**，本 rank 拥有的顶点是 `>= 0`，
   ghost 是 `-(owner+1)`；
2. 取回 owner 值 `g<0 ? -(g+1) : g`，得到**所有 rank 上一致**的全局号；同时数出 `nowned` 写进文件头；
3. 读取端用 `nowned` 前缀和算出自己的块 `[off_r, off_r+n_r)`，只上传块内的坐标（按全局号升序，即 API 要的
   本地顶点序），并校验块内顶点确实都在本地（不满足就报错，不会静默出错网格）。

### 3.2 `Face Sets` 标签要重建

API 只重建拓扑和坐标，不带标签；`DMAddBoundary` 依赖 `Face Sets`。做法：缓存里存每个带标签面的 3 个
全局顶点号 + 标签值；读取端对重建网格的**边界**面（support size 1）算 3 个顶点坐标的规范化（排序）三元组，
与缓存侧同法算出的键做**逐位**匹配（坐标是原字节拷贝，所以相等是精确的，没有浮点误差问题）。

### 3.3 单元顶点顺序：最容易静默出错的一条

**单元坐标集合对了不代表网格对了。** 第一版缓存按"锥遍历顺序"存单元顶点，集合完全正确、标签完全正确、
ASM 签名也一致，但 y30 上 3800/8477 个重建单元 Jacobian 为负（顶点顺序是 4 个顶点的一个奇置换 →
单元被翻转）→ 第一个线性系统奇异，KSP 残差停在 0.0235 不动，SNES 不发散也不收敛。

修法：

- 写入端用 `DMPlexGetTransitiveClosure(dm, cell, PETSC_TRUE, …)` 取顶点的**装配顺序**
  （`DMPlexComputeCellGeometryFEM` 用的就是这个顺序），不要用锥遍历顺序；
- 读取端建完网格后**逐单元检查 Jacobian 符号**（`DMPlexComputeCellGeometryAffineFEM` 的 `detJ`），
  有一个非正就报错退出——宁可失败也不要静默算错物理；
- `cache_probe` 的 PASS 判据里也加了"重建网格非正单元数必须为 0"。

### 3.4 文件格式（每 rank 一个文件，小端，本机 4B/8B）

```
header: PetscInt[6] = {dim, ncell, nvert, nface, nranks, nowned}
cells : PetscInt[ncell*4]   cell 的 4 个全局顶点号
gid   : PetscInt[nvert]     每个本地顶点的全局号（ghost 用 owner 的值）
coords: PetscReal[nvert*3]
tri   : PetscInt[nface*3]   带标签面的 3 个全局顶点号
fval  : PetscInt[nface]     标签值
```

`nowned == 0` 视为旧格式，直接拒绝（提示重新生成），避免把旧缓存读成错网格。

### 3.5 RoCE 亲和性校验（另修的一个独立问题）

症状：`DDCONF_LAUNCH_ERROR runtime affinity coverage/completion missing paths=[...]`，健康运行被判失败
（实测 128 rank 只观测到 99 个）。

原因：`rank_wrapper.py` 用**每个 rank 自己的时钟**算采样窗口 `time_ns // (duration·1e9)`，每台主机只有一个
窗口能拿到锁、只产出一个 `runtime-affinity-<host>-<window>.json`，而 `launch.py` 要求每个 rank 声明的窗口
文件都存在。

修法（`152ba1b`）：`launch.py` 在启动前算一次窗口，作为 `DDCONF_RUNTIME_WINDOW` 转发给所有 rank 并记入
evidence；`rank_wrapper.py` 优先用它，只有脱离 launcher 单独运行时才回退到自己算。

验证：2 节点 RoCE（`UCX_TLS=rc,sm,self` + `UCX_IB_GID_INDEX=1` + `UCX_NET_DEVICES=roceroh0:1` +
`UCX_MAX_RNDV_RAILS=1`）`launch passed`、`runtime ranks 128/128`、`transport True`；细网格生成/验收两个作业
（2241957 / 2244404）也是 2 节点 RoCE。

顺带两个坑：

- `--exclusive` 在**部分占用**的节点上会 0–12 s 内失败且不写 `scheduler.log`（cn12127、cn12039 都中招）→
  要么去掉 `--exclusive`，要么 `-nl` 避开坏节点；
- 采样窗口上限是 `min(DDCONF_RUNTIME_AUDIT_SECONDS, 10)`；rank 启动错开较多时用
  `DDCONF_RUNTIME_AUDIT_SECONDS=10`，否则迟到的 rank 采不到。

## 4. 细网格缓存：已生成并验收

```
生成 job 2241957  wb-cache-fine   256 rank / 2 节点 / RoCE   2026-11-24 07:07 → 11:57 CST
验收 job 2244404  wb-cache-read   256 rank / 2 节点 / RoCE   2026-11-24 11:54 → 12:00 CST（passed）
case wholebody  mesh=wholebodyFine_cm.e（49,346,093 四面体 / 10,837,774 节点 / 27,607,588 自由度）
cache: campaigns/wholebody-fine/cache-fine-256   →  256 文件 / 1.2 GB
binary: 489defe（含 §3.3 定向修复）
```

| 项 | 结果 |
|---|---|
| 网格相（生成） | **16,481.6 s（4.58 h）**，rank-0 峰值内存 29.99 GB |
| 网格相（读回） | **27.4 s**（含 §3.3 的 Jacobian 体检；另有 BC 侧集 15.2 s） |
| `fine_cells / fine_dofs` | 两次都是 49346093 / 27607588 |
| 标签 / 顶点逐类计数 | 两次都是 10537628/919/44114/0、5277145/528/29643 |
| 缓存面匹配 | 10,519,704 / 10,519,704 |
| 定向修复单元 | 0 / 49,346,093 |
| 验收 run | `passed`（launch passed、256/256 rank 采样覆盖、binding 通过、source_unchanged） |

**一处需要如实说明的瑕疵**：生成作业（2241957，07:07:25 起）的 `result.json` 记为 `passed: false`，唯一原因是
`evidence_acceptance.source_unchanged: false`——作业启动后 1 分钟（07:08:43）仓库又落地了一个提交
（`3b6e7b2`，删掉旧原型），触发了 run.py 的"运行期间源码不得变化"门禁。它的**数值验收是 passed**
（`numerical_acceptance.passed: true`），缓存本身也被独立的验收作业（2244404，跑期内源码未变、`passed`）
逐项确认等价。要一份"生成+验收都 passed"的干净记录，只能重跑一次 4.58 h 的生成作业——不建议。

（第一次提交的 2241918 用的是定向修复前的二进制，会写出翻转顺序的缓存，已杀掉并清空目录重提。）

## 5. 注意事项

- **rank 数绑定**：缓存只在写入时的 rank 数下可读。用 4 rank 读 256 rank 的缓存会立刻报
  `PETSC ERROR: cache was written with 256 ranks, was launched with 4`（已实测），不会静默读错。
- **旧格式会被拒绝**：文件头最后一项 `nowned==0` 视为旧格式（写方没记所有权），报错提示重新生成。
- **细网格的 `-mesh_cache_write` 在粗网格加载之前**，所以即使后半段（粗网格/BC）失败，缓存文件仍然可用。
- BC 数据读取（`BcDataReadExodus`）仍要读一遍 `.e` 的侧集/节点场；细网格上实测 **15.2 s**
  （`bc_exodus_read_broadcast_index_combined`），所以缓存读回的总耗时 = 27.4 s（网格）+ 15.2 s（BC），
  相对原来每次 4.68 h（网格+overlap）仍是两个数量级。
- `-mesh_cache_read` 路径下 `CreateMesh` 不读 `.e`，所以 `-dm_plex_*` 之类的网格选项在那个分支里不起作用
  （有意为之）。
- 缓存解决的是**网格相**，不解决**非线性难收敛**：之前记录的"第 2 步停滞"还在（细网格 + hand，即使爬升
  入口 + ILU(3)）。缓存的价值是把每次尝试的固定成本从 5.3 h 降到分钟级，让 `-dt`、ILU 层数、
  `-outlet_wk_consistent_jacobian` 这些候选调整可以快速试。

## 6. 下一步：5kw + 手工粗网格的生产运行

```bash
# 256 rank / 2 节点（128 rank/节点），cache 与 rank 数绑定
--case wholebody-ramp --method hand --phase transient \
  -- -dt 0.005 -ts_max_steps <n> -sub_pc_factor_levels 3 -mesh_cache_read <cache-fine-256>
```

依据（都是之前实测的结论，不是猜的）：

| 项 | 值 / 理由 |
|---|---|
| 内存 | 27.6M 自由度 × 25.1 KB ≈ 693 GB + hand PC（粗网格仅 71,611 自由度）≈ 730 GB → 2 节点 365 GB/节点，申请 2560–3072 MB/rank 都在 450 GB 上限内 |
| 入口 | 必须 `wholebody-ramp`（爬升）：一步给满流量会让第 2 步非线性爆炸 |
| 线性 | `-sub_pc_factor_levels 3`：ILU(1) 在粗网格上只到 1.4e-3、600 步不收敛，ILU(3) 能过；但 ILU(3) 的填充会额外吃内存，若 2 节点放不下就加到 3 节点（128 rank/节点，缓存 rank 数不变即可复用） |
| 时间步 | 先 `-dt 0.005`（0.01 在粗网格上 1 步就挂） |
| 每步成本 | 网格相省掉后，剩下每步约 10 min（P512 时代测的），先用 2–3 步确认能过再放长 |

## 7. 复现 / 验收命令

```bash
ROOT=/home/share/nsls_chenrl/ns-exo-port-20261119
P=$ROOT/ns-exo
source $ROOT/jobs/szcs-env.sh

# 1) 快速自检：写→读→逐单元坐标/定向/标签比对（登录节点，30 秒）
cd $P && make cache_probe
mpirun -np 4 ./cache_probe -in /tmp/y30.e -dir /tmp/mc-check     # 期望最后一行 probe: PASS

# 2) 应用级对照（每次只看 BENCH mesh 那两行）
python3 experiments/ddconf/run.py run --platform szcs --ranks 128 --role probe \
  --campaign <c> --run-id direct --experiment E3 --case wholebody-test --method ras --phase mesh
python3 experiments/ddconf/run.py run --platform szcs --ranks 128 --role probe \
  --campaign <c> --run-id cached --experiment E3 --case wholebody-test --method ras --phase mesh \
  -- -dt 0.01 -mesh_cache_read <cache-dir>
grep -h "BENCH mesh " runs/ddconf/<c>/{direct,cached}/solve.log      # fine_cells / fine_dofs 必须相同

# 3) 只看读回耗时（不做完整算例）
grep -h "BENCH mesh_time" runs/ddconf/<c>/cached/solve.log           # fine_load_partition_s
```

判据：`fine_cells` / `fine_dofs` / `level 0 faces …` / `BcDataVerifyMeshCoords … mismatches 0` 四项在
direct 与 cached 两次运行中必须逐字相同；`fine_layout` **不要求**相同（见 §2.4）。
