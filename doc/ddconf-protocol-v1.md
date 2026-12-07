# ns-exo 实验口径 v1（冻结）

> 目的：让"第一幕到第四幕的数字可以放在同一张表里"。
> 状态：**v1，2026-11-25 冻结**。改动本文件必须同时给出受影响的历史数字清单。
> 实现载体：`experiments/ddconf/manifest.json` → `profiles`。

---

## 1. 一条规则

**所有对外报的数字，必须能指到 `(profile, composition, coarse_weight, partitioner, gamma, binary sha256)` 这六元组。**
六元组不同的两组数，不许放进同一张表、不许算比值。

---

## 2. 默认口径：`--profile controlled`

这就是主干一直在用的那一套，只是过去没写成文字：

| 项 | 值 | 为什么 |
|---|---|---|
| 物理 | `-physics ns -nu 0.03` | 与论文/既往一致（注意：Liu 病例用 0.035，见 §5） |
| 时间 | `-dt 0.001 -ts_type bdf -ts_bdf_order 2 -ts_adapt_type none` | 主口径；全身那套另立 |
| 空间 | P1–P1 + `-stabilization` | — |
| 出口 | `-outlet_bc rc -outlet_wk_consistent_jacobian -outlet_wk_pv 0` | 去掉切向分量会崩（实测） |
| 入口 | 由 case 的 `inlet_1.dat` 给，`-inlet_scale` 单独记录 | 法向场不是单位法向，流量必须实测 |
| 分区 | `-petscpartitioner_type parmetis` | **见 §3，这是一个声明轴** |
| 重叠 | `-mesh_fine_overlap 1 -mesh_coarse_overlap 1` | — |
| 非线性 | `newtonls`，rtol 1e-4 / atol 1e-6 / stol 0 / max_it 20 | — |
| 线性 | `gmres` 右预条件，restart 30，rtol 1e-4 / atol 1e-6 / max_it 600 | restart 100 在这台机器上慢 8 倍 |
| 子域 | `asm restrict` + `ilu(1)` + `shift nonzero` | — |
| 命名 | `--profile controlled` | 出现在每条 evidence 的 `profile` 字段 |

`--profile controlled_scotch` = 上面整套、只把分区器换成 PT-Scotch（新增，见 §3）。

---

## 3. 四个声明轴（只能在轴上取值，不许临时改）

| 轴 | 取值 | 谁决定 | 记录位置 |
|---|---|---|---|
| 组合 | `additive` / `multiplicative` | `--composition`（默认 multiplicative） | evidence `composition` |
| 粗校正权重 | 实数，默认 1 | `--coarse-weight` | evidence `coarse_weight` |
| 分区器 | `parmetis` / `ptscotch` | `--profile controlled` / `controlled_scotch` | evidence `profile` |
| 1D 稳定项 | 实数，默认 1.0（`CL_GAMMA`） | `-- -centerline_gamma X` | 完整 argv |

> **分区器为什么升格成轴**：Liu 几何上单层 RAS 从 1,531（ParMETIS）降到 952（PT-Scotch），
> 1.56× 的差距只由这一项造成。把 ParMETIS 上的数拿来和 PT-Scotch 上的数比，等于换了题。

> **派生 profile 怎么守**：`controlled_*` 只允许在声明位置偏离 `controlled`，由
> `verify/check-profile-derivation.py` 断言（改 profile 后必须跑一次）。新增派生必须在该脚本的
> `DERIVATIONS` 里登记，否则检查失败。

> **γ 为什么没做成 profile**：它是 solver option，`run.py` 的 profile 机制不覆盖；
> 每次用非默认值时必须写进 argv，并在表格标题里注明 `γ=…`。

---

## 4. 记录与判定

1. **`--role formal` 要求 `git status --porcelain` 为空**（含未跟踪文件）。
   树脏时只能用 `--role validation`，其结果不得进正式表。
2. 每次 run 的 evidence 里必须有：`source.commit`、`source.clean`、`binary_sha256`、
   `profile`、`composition`、`coarse_weight`、完整 argv。
3. **真残差**：只认显式重算的 `true_relative`，不认 KSP 估计残差。
4. **时间**：要报时间必须 `--exclusive` + 每配置 ≥2 次；否则只报迭代数。
5. 失败、超时、发散**原样留档**，不重跑覆盖；`runs/` 已有目录不再写第二遍。

---

## 5. 例外（必须显式声明，不得默默使用）

| 例外 | 用于 | 与 v1 的差异 |
|---|---|---|
| Liu 原几何 | 第一幕 | `ν=0.035`、`Δt=0.005`、40 步、`-petscpartitioner_type ptscotch`、出口 `R_i=1500(A_tot/A_i)^1.5`（指数 1.5，不是线性） |
| 全身 5kw | 第四幕 | `-dt 0.01`、`-ts_bdf_order 1`（BDF2 启动步必挂）、`-sub_pc_factor_levels 3`、`-mesh_cache_read`、256 rank |
| 瞬态 | 所有幕 | `-ts_max_steps > 1`；`controlled` 默认只跑 1 步 |
| 时间测量 | 所有幕 | 追加 `--exclusive` 与重复样本 |

---

## 6. v1 的已知缺口（下一版处理）

1. `controlled` 里没有 `-centerline_gamma`，所以"v1 默认"实际是 γ=1.0；而第一幕证明 γ=0.1
   才是好值。→ 提议 `controlled_gamma01`，**在 P0-3 之前定**。
2. `-nu 0.03` 与 Liu 病例的 0.035 并存，两幕的雷诺数不可直接换算。
3. `-ts_max_steps 1` 让"瞬态"必须逐次覆盖，容易漏记。
4. 没有 `-mesh_coarse_repart` 之外的粗层传输口径（wrap 是默认，但没写进来）。

---

## 7. 一句话给写论文的人

**表格标题必须能回答：哪个 profile、哪种组合、多大权重、哪个分区器、γ 是多少、哪个二进制。**
答不上来的数字，先别写进表。

## 8. 作废数据清单

| 数据 | 来源 | 状态 |
|---|---|---|
| medium 四方案：RAS 565 / hand 198（加）201（加）42（乘） / 1D 106（加）9（乘） / ParMMG 600（加）67（乘） | Dawn `work7-coarse-benchmark`，作业 23125991 / 23126939 / 23129804 / 23129806 | **绝对数作废**，只留「加性失败、乘性可用」的定性结论 |
| 同上的真实相对残差 9.80e-5 / 9.75e-5 / 3.59 / 6.54e-5 | 同上 | 作废 |

原因：它和主干不是同一个程序（独立目录、`run.job` + `BENCH_*` 驱动、ParMMG 粗网格也不同：
299,432 单元 / 174,871 dof，主干是 128,149 / 71,616）。同一张中等网格、同一组 hand/1D 粗自由度下，
两套实现的 hand 是 **6 vs 42**、RAS 是 **发散 vs 565 收敛**——差异来自驱动，不是数值。

替代数据：`experiments/ddconf/evidence/20261119/medium-np16-audit.json`（主干，作业 2180832）。

### 8.1 退役的对照几何

| 几何 | 状态 | 理由 |
|---|---|---|
| `medium`（`clipAndRemesh_petsc_cm.e`，1.67M 单元） | **不再作为对照几何**，文件保留 | 是 `fine1` 的粗分辨率版，不提供新的解剖信息；每换一档都要重建缓存与分区，成本却带不来新结论 |
| `fine1-red1`（`clipAndRemeshFine1_red1_cm.e`，37.6M 单元 / 931 MB） | **不再作为对照几何**，文件保留 | 只是 `fine1` 的一次 red 加密，同解剖；同样需要独立缓存与分区 |

第二幕统一使用 **`fine1`**（4.70M 单元 / 2.65M 自由度），分区由 `cache-fine1-128` 冻结。
历史上基于 medium / red1 的数字保留在文档里，但不得再作为新的对照基线。

---

## 9. 瞬态与时间格式（2026-11-25）

1. **BDF2 可用，前提是初值自洽**：入口在 t=0 必须是零流量，或初值来自已发展的流场。
   从静止直接跳到有限流量（哪怕只是峰值的 20%）会在第 2 步停滞；自适应步长救不回来
   （实测 `-ts_adapt_type basic` 第 1 步就被拒 2 次）。BDF1 能吸收，但只有一阶。
   PETSc 自身会降阶并取半步启动（`tsbdf`：`k=1` → 半步 `t+Δt/2` → `k=min(2,order)`），
   这不是我们的代码。
2. **跨时间格式比较用"每次线性解"，不用总 KSP**：BDF2 的半步启动多一次线性解
   （5 步：BDF2 12 次 vs BDF1 10–11 次）。
3. **最优 ω 随方法变，也随几何变**：1D 在 fine1 上是 0.3–0.5、在 Branch 上是 1.0；
   hand 两边都是 1.0。v1.1 曾把 1D 定为 0.3，但 2026-11-25 第三幕在 Branch 上测到
   0.3 是 19、1.0 是 17（方向相反）。**新几何必须先做 ω ∈ {0.3, 1.0} 两点校准**，
   把所用值写进表头；不要直接搬另一个几何的最优。
4. 待办 `-inlet_ramp <seconds>`：`u = profile × inlet_scale × scale(t) × min(1, t/T)`，默认 0。
   目的是把软启动变成**求解器参数**（进 argv / evidence），而不是每个 case 手改四张入口表。
5. **绑核证据门禁**：128 rank 时 15 s 采样窗口收不全，会把已收敛的作业判成 failed
   （`DDCONF_LAUNCH_ERROR runtime affinity coverage`，exit 3）。wrapper 里加
   `export DDCONF_RECORD_VISIBILITY_SECONDS=60`（合法 0–120）即可绕过；根因仍待修。
6. **1D 图的分辨率是 case 身份的一部分**：同一几何、同一中心线，加密后就是另一个粗空间。
   加密必须用 `tools/centerline_refine.py`（保留原 point/terminal 索引），并在 case 的
   provenance 里写清目标自由度数；跨分辨率比较要报出各自的粗自由度。
