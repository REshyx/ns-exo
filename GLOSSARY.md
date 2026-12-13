# GLOSSARY.md — ns-exo 术语表

> 用途：同一个词在不同会话里被理解成不同意思，是本项目最大的隐性成本。
> 规则：任何出现在 `doc/`、提交信息、报告里的专有名词，先在这里查；查不到就补这一行，再写别的。
> 词条格式：**术语** — 含义 · 在哪儿出现 · 易混点（如果有）。

## 1. 两层 Schwarz 的部件

| 术语 | 含义 | 出现在 |
|---|---|---|
| **粗层（coarse）** | 补正空间，维度远小于细网格；由 `centerline_pc.cxx` 的 `CenterlinePC` 实现，通过转移算子 `E` 与细网格耦合 | `src/fem/centerline_pc.cxx` |
| **细层（fine）** | FEM 未知量本身，规模 2.6M–27.6M 自由度 | 同上 |
| **`E` / `R`** | 转移算子与限制算子。`2e06bc8` 之后 `R = E^T`（压力限制改为扩展的转置） | `centerline_pc.cxx` |
| **组合方式（combination）** | 两级怎么拼：**乘性**（inner ASM → 粗层 → post ASM）或 **加性**。本项目的"第一杠杆（20–25×）"就是它 | `doc/ddconf-act2-fine1.md` |
| **`ω`（omega）** | 粗校正的阻尼系数，乘性组合下扫 0.1–1.0 | 同上 §4 |
| **`γ`（gamma）** | 粗层加权；`ω` 调好后基本失效 | 同上 |
| **`uncorrected_fine_rows`** | `E` 里整行没有非零的细自由度数量 —— 这些行**拿不到任何粗校正** | `BENCH transfer` 行 |

## 2. wrap（粗网格重分割）

| 术语 | 含义 | 出现在 |
|---|---|---|
| **wrap** | 把粗网格按细网格分区重切：每个细界面点定位到包含它的粗单元，再对每个粗单元统计并集/多数票决定 owner。开关 `-mesh_coarse_repart wrap` | `ns_exo_overlap_test.cxx` `WrapDistributeCoarse()` |
| **`\|W\|`** | wrap 投票产生的粗单元集合规模 | `wrap: \|W\|=53610 reassigned=26645 owned 647/2213` |
| **`reassigned`** | `\|W\|` 里有多少个粗单元的 owner 与重切前不同 | 同上 |
| **`owned a/b`** | 每个 rank owned 的粗单元数，`a`=min、`b`=max（负载均衡的直接指标） | 同上 |
| **`majority owners`** | wrap 阶段之一：对每个粗单元的界面点做多数票定 owner。**默认路径在 rank 0 串行做**，这是 1949.7 s 的来源 | `wrap-phase: majority owners` |
| **`-wrap_grid_locator`** | 用项目自己的质心网格定位器替代 `DMLocatePoints`（opt-in，结果与默认路径有细微差异） | `30848da` / `95a70a5` |
| **`-wrap_parallel_locate`** | 在所有 rank 上并行定位，**默认关闭**。8192 上 1949.7 s → 68.3 s | `15c7b65` |
| **`-wrap_dump_owner`** | 导出 owner 数组用于比对，调试用 | 同上 |

## 3. 粗层分解与子通信域

| 术语 | 含义 | 出现在 |
|---|---|---|
| **`coarse_factor`** | 首次粗层分解的墙钟（`BENCH coarse_factor`）。8192 上 1183 s，其中 1113.6 s 是 `MatLUFactorSym` | `BENCH coarse_factor` |
| **`-coarse_subcomm N`** | 把粗矩阵 gather 到前 N 个 rank，在子通信域上做 MUMPS，**默认关闭**（0 = 全通信域） | `6c07903` |
| **`-mesh_coarse_refine N`** | 对已 wrap 的粗 DM 做 N 次均匀加密。**已否决**（4 个规模全跑过，8192 首次分解 102 分钟未完成），补丁未入库；负结论见 `doc/ddconf-execution-log.md` 的 2026-12-10/11 条 | 不在 `src/` |
| **子通信域（subcomm）** | 取全通信域前 N 个 rank 组成的 `MPI_Comm`；粗向量用 `VecScatter` 在两个布局间搬运 | `centerline_pc.cxx` `ClCoarseSubcommSetUp()` |

## 4. 网格缓存与分区指纹

| 术语 | 含义 | 出现在 |
|---|---|---|
| **`fine_layout`** | 细网格分区的指纹。**写入相位与测量相位本来就不相同**（如 `6a9b82a8` vs `036101f0`），见 `doc/ddconf-mesh-cache.md` §2.4。跨行比较必须先确认是全表同布局 | `BENCH mesh` / campaign 报告 |
| **`cache-fine-<N>`** | 预先按 N rank 生成并校验过的每 rank 网格缓存目录 | `campaigns/*/cache-fine-*` |
| **`-mesh_cache_write` / `-mesh_cache_read`** | 缓存写/读；后者要求 rank 数与布局匹配 | 同上 |

## 5. 规模与口径

| 术语 | 含义 | 出现在 |
|---|---|---|
| **P96 / P128** | 每节点 96 rank / 128 rank 的布局。**P96 与 P128 不可直接比较**（同 rank 数下节点数不同，通信域形状不同） | 报告"口径"表 |
| **`R(N)`** | 同一 rank 数 N 下，T6 与 szcs 的步时之比。1.92 / 2.03 / 2.13（N=256/512/1024） | `experiments/ddconf/evidence/20261210/rcr-scalability.json` |
| **真残差（`true_relative`）** | 真正的相对残差。**只认它，不认 KSP 估计残差** | `doc/ddconf-protocol-v1.md` |
| **幕一/二/三/四** | 论文叙事的四个实验幕。幕二 = fine1 上三方法对照 | `doc/ddconf-act2-fine1.md` |

## 6. 流程与决策词汇

| 术语 | 含义 | 备注 |
|---|---|---|
| **权威（authoritative）** | 唯一能写 `main` 的仓库 = 本机。**不是"唯一的物理副本"** | `AGENTS.md` §0 |
| **`<host>/main`** | 该机器上 `main` 的**只读观察锚点**（`refs/remotes/<host>/main`），由 `git fetch` 维护，不是分支 | 本轮新增 |
| **单向门 / 双向门** | 不可逆 / 可逆操作。合并到 main 并同步四台 = 双向门（可 revert）；`rebase` 改写 main 历史 = 单向门（禁止）；删一个无 tag 的唯一持有分支 = 单向门 | 借自 pstack / mattpocock `pr` |
| **取代（superseded）** | **内容被采纳、提交被丢弃**。`14da155` 被"取代"= main 里的代码由 diff 文本重建，git 里没有祖先关系 | 本轮教训；不要再单独使用这个词，要写清"内容进了 / 提交没进" |
| **可达（reachable）** | 从某个 ref 沿父链能走到。`gc` 只认可达性，不认命名空间 | `git log --all` 的依据 |
