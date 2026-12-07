# 5kw 全身细网格 + 手工粗网格：第 2 步停滞的根因与正式求解

> 承接 `doc/ddconf-mesh-cache.md`。缓存把"每次 5 小时网格相"变成"每次 30 秒"之后，剩下的唯一
> 拦路虎是：全身细网格（49,346,093 单元 / 27,607,588 自由度）+ 用户手工粗网格（1,860,253 单元 /
> 669,504 自由度）作 hand 三维粗空间时，**第 1 步能过、第 2 步必挂**。
> 本文给出根因、证据、可复用配方，以及一次 54 步的正式求解实测。所有数字都在 szcs 上实测。

## 0. 一句话结论

**第 2 步挂掉不是网格、不是 hand 粗空间、也不是预条件不够，而是 BDF2 的启动步。**
换成 BDF1（`-ts_bdf_order 1`），同一算例、同一 PC、同一机器上：

- 第 2 步第一个线性解的右端残差 **1357.8 → 103.8（13 倍）**；
- 该线性解从 **600–1500 次 KSP 停滞**变成 **14 次 KSP 收敛**；
- 正式作业跑到 **54 步（t=0.54 s）/ 112 个 Newton / 1,399 次 KSP**，无一步被拒绝。

## 1. 失败证据（两次 BDF2 运行，死法完全一致）

| run | rank / 节点 | 时间格式 | 第 1 步 | 第 2 步 |
|---|---|---|---|---|
| `stage1-p256-hand` | 256 / 2 | BDF2 | ✓ 15 次 KSP/解 | 首解 rhs=**4537**，600 次 KSP 只降到 141 |
| `stage2-ramp-p512-hand` | 512 / 4 | BDF2 + 15 步爬升 | ✓ 8–12 次 KSP/解 | 首解 rhs=**1357.8**，**1070 次** KSP 停在 341（相对残差 0.038） |

两次都不是发散，是 **GMRES 停滞**：残差先降两个量级，然后卡在平台上不动。换 ILU 层数（1/3）、
换 rank 数（256/512）、加减爬升入口，都只让第 1 步更顺，第 2 步照挂。

### 1.1 粗网格对照说明"跳变"本身是正常的

粗网格（`ramp-coarse-20`，669,504 自由度，纯 ASM/ILU(3)）第 2 步的 rhs 同样跳到 **5466**，
但 60–270 次 KSP 就能收敛——系统小 41 倍。**跳变是格式造成的；细网格只是大到让同一个跳变压不住。**

## 2. 根因：BDF2 在 t=Δt→2Δt 的启动公式

`-ts_type bdf -ts_bdf_order 2` 第一步自动用退欧拉，第二步起用 BDF2：

```
u'(t_{n+1}) ≈ (3u_{n+1} - 4u_n + u_{n-1}) / (2Δt)
```

初值 `u_0` 是静止场（不满足离散方程），BDF2 却给它 1/3 权重，于是第 2 步的 `F(u_1, t_2)` 被
初值历史放大——实测 rhs 1357.8，而 BDF1 在同一时刻只有 **103.8**。大 13 倍的残差落到
ASM+ILU(3)+hand 上，就是"还要再降两个量级"，于是停滞。这也解释了为什么"缩小时步"没用：
Δt 变小只是把冲激摊到更多步，启动项依然存在（Δt=0.005 / 0.001 也只多走一两步）。

## 3. 配方（已验证）

```bash
# 256 rank / 4 节点（64 rank/节点），5500 MB/rank
--case wholebody-ramp --method hand --phase transient --ranks 256 \
  -- -dt 0.01 -ts_bdf_order 1 -sub_pc_factor_levels 3 \
     -snes_max_it 40 -ksp_max_it 250 -ts_max_step_rejections 2 \
     -mesh_cache_read $ROOT/campaigns/wholebody-fine/cache-fine-256 \
     -inlet_scale 1.506
```

| 项 | 值 | 为什么 |
|---|---|---|
| `-ts_bdf_order 1` | **必须** | 唯一确定能过第 2 步的开关（见 §2） |
| 网格缓存 | `cache-fine-256` | 网格相 16,481.6 s → **24.7 s**；缓存与 rank 数绑定，必须 256 rank |
| 节点形状 | 256 rank / **4 节点** × 64 | 每 rank 108k 自由度，实测峰值 4.56 GB/rank；2 节点 × 128 rank 的 448 GB/节点上限太贴 |
| `-sub_pc_factor_levels 3` | ILU(3) | ILU(1) 在同算例第 2 步同样 600 次不收敛 |
| `-inlet_scale 1.506` | 见 §4.3 | 实测给 5.60 L/min（目标 5 L/min 应取 ≈1.35） |
| `-ts_max_step_rejections 2` | 保险 | 单步失败时允许缩步长重试（本次未触发） |

## 4. 实测：54 步正式求解（`wb-prod-bdf1-60`，作业 2245879）

### 4.1 时间线

| 阶段 | 耗时 |
|---|---|
| 网格相（读缓存） | 24.7 s |
| 粗网格加载 | 129.4 s |
| overlap + 装配 | 689.0 s |
| **ready** | **909.6 s（15 min）** |
| 第 1 步（5 Newton / 6 线性解） | 2,448 s |
| 第 2 步（3 Newton / 3 线性解） | 1,037 s |
| 第 3 步起 | 675–735 s/步（2 Newton、22–28 KSP） |
| **总计** | **54 步 / t=0.54 s / 求解 39,377 s（10.94 h）** |

作业按 12 h 墙钟提交（14:52 起跑），跑到第 54 步时已 11.4 h；第 55–60 步放不下，
在墙钟到点前手动停止（步数记 54，日志完整）。

### 4.2 每步结果（节选，完整表见 `campaigns/wholebody-fine/wb-prod-bdf1-60-steps.csv`）

| step | t [s] | 墙钟 [s] | Newton | KSP | ΣQ [cm³/s] | Pmax [dyn/cm²] | Pmin |
|---|---|---|---|---|---|---|---|
| 1 | 0.01 | 2448 | 5 | 70 | 23.32 | 1,852 | 0.1 |
| 2 | 0.02 | 1037 | 3 | 40 | 27.98 | 3,463 | 0.3 |
| 3 | 0.03 | 678 | 2 | 25 | 33.58 | 4,825 | 0.8 |
| 10 | 0.10 | 715 | 2 | 25 | 78.35 | 11,513 | 26 |
| 15 | 0.15 | 708 | 2 | 27 | 93.27 | 15,406 | 117 |
| 20 | 0.20 | 681 | 2 | 26 | 93.27 | 17,360 | 343 |
| 30 | 0.30 | 679 | 2 | 25 | 93.27 | 20,897 | 1,454 |
| 40 | 0.40 | 679 | 2 | 24 | 93.27 | 25,610 | 3,573 |
| 50 | 0.50 | 675 | 2 | 23 | 93.27 | 30,479 | 6,506 |
| 54 | 0.54 | 673 | 2 | 22 | 93.27 | 32,415 | 7,835 |

![54 步出口响应](figures/wholebody-5kw-hand-54step.png)

### 4.3 物理读数

| 量 | 值 | 说明 |
|---|---|---|
| 出口总流量 ΣQ | **93.27 cm³/s = 5.60 L/min** | 爬升结束（t=0.15）后严格恒定；715 个出口全为正流、无回流 |
| 出口压力 | Pmax 1,852 → **32,415 dyn/cm²（24.3 mmHg）**；Pmin → 7,835 | 全为正；顺应性仍在充，Pmax 每步 +~500 dyn/cm² |
| 重力/驱动 | — | 入口 5.60 L/min 下压力尚未到生理稳态（~90 mmHg），说明 WK 充盈时间常数在 1–2 s 量级 |

**入口校准修正**：`inlet_scale 1.506` 实测给出 **5.60 L/min**，比目标 5 L/min 高 12%
（上一轮 1.506 是从第 1 步瞬态外推的，偏高）。要精确 5 L/min 应取 **1.35**
（1.506 × 5.0/5.60）。本次运行按 1.506 完成，报告流量时以 5.60 L/min 为准。

## 5. 复现性：两次独立作业逐位一致

3 步验证（`wb-b-bdf1`，cn12120 一组节点）与 54 步生产（`wb-prod-bdf1-60`，cn12039 一组节点）
是两次独立提交，前 11 个线性解的右端残差与迭代次数逐位相同（差异只在最后 3 位，来自并行归约顺序）：

| solve | 1 | 2 | 3 | 4 | 5 | 6（第 2 步首解） |
|---|---|---|---|---|---|---|
| 3 步验证 | 4.4850758739056635（15） | 3.0116336456937836（15） | 1.6116272876990407（16） | 0.8352224701708662（13） | 0.0034474090437777（11） | **103.82685596760042（14）** |
| 54 步生产 | 4.4850758739056635（15） | 3.0116336456934203（15） | 1.6116272876991704（16） | 0.8352224701710507（13） | 0.0034474090437764（11） | **103.82685596760042（14）** |

出口聚合也一致：t=0.03 时两次都是 ΣQ=33.578 cm³/s。

## 6. 坑（这轮踩到的）

1. **大的 GMRES restart 在这台机器上是灾难**：`-ksp_gmres_restart 100`（其余完全相同）单次迭代
   从 **5.6 s 涨到 46 s（8 倍）**，13 次迭代的解要 597 s（restart 30 时 85 s）。hcoll 关闭 + RoCE
   下集合通信延迟高，GMRES(100) 每次迭代 ~200 次 Allreduce 全被延迟吃掉。**restart 保持 30。**
2. **墙钟波动来自节点共享**：同样配置，3 步验证 485 s/步，54 步生产 675–735 s/步（+40%），
   节点 `UTIL` 10–66% 不等。排作业不能只按最好情况估总时长。
3. **`-bench_composition additive` 不能放在 `--` 之后**：run.py 判"改变实验结构"直接拒绝，
   要走 `--composition additive` 或 profile。
4. **运行期间不要 commit**：`evidence_acceptance.source_unchanged` 会把运行中改过源码/提交过的
   作业判成 failed（缓存生成作业 2241957 就吃过这个亏）。
5. **没有 checkpoint**：应用只有 `-sol_vec_view`（退出时写一次解向量），没有读回，也没有 TS 重启。
   作业被墙钟杀掉后，场数据全丢、只剩日志里的标量。

## 7. 还没做 / 后续

1. **二阶精度**：BDF1 是一阶格式，爬升段（0–0.14 s）数值耗散偏大。要二阶结果需要"平滑启动"：
   前 2 步用更小的 dt 再放大，或实现 checkpoint 后从已发展流场重启。
   （`-outlet_wk_consistent_jacobian 0` + BDF2 这条路已否掉：第 1 步就 `DIVERGED_NONLINEAR_SOLVE`，
   线性解 13 次收敛没问题，是 Newton 方向不下降。）
2. **checkpoint/restart**：约 50 行的 `-sol_vec_view`/`-sol_vec_load` 配套（VecView + VecLoad +
   入口 WK 状态），就能把"每次 12 h 从头来"变成"分段续跑"。
3. **到周期稳态**：按现在的成本，0.8 s 心动周期 ≈ 80 步 ≈ 15 h；跑到周期性稳态（~2 s）≈ 200 步
   ≈ 39 h。需要 checkpoint 或更长墙钟。
4. **多出口压力**：Pmax 在 0.54 s 仍只有 24 mmHg，需跑到 ~1.5–2 s 才接近生理压力；当前结果适合
   看"充盈瞬态 + 流量分配"，不适合直接做压力报告。

## 8. VTU 输出（必须在启动时打开）

```bash
  -vtk_monitor -vtk_monitor_ts_interval 5 \
  -vtk_monitor_dir  $ROOT/campaigns/wholebody-fine/vtk-fine-256 \
  -mesh_hierarchy_vtk_dir $ROOT/campaigns/wholebody-fine/vtk-mesh-256
```

- `vtk-fine-256/ts_XXXX.vtu`：每 N 步一个解场（含 4 分量解），49.3M 单元 / 10.8M 节点，
  **单文件约 1.9 GB**（base64 appended），256 个 `<Piece>`；
- `vtk-mesh-256/`：`level_0.vtu`（细网格 + detJ）、`level_1.vtu`（**手工粗网格** + detJ）、
  `part_level_0/1.vtu`（分区，cell 场 `Rank`）、`overlap_level_*`、`owner_level_*`、
  `bc_cell_level_*` / `bc_vert_level_*`（bcClass 1=wall 2=inlet 3=outlet）；
- 示例：`part_level_1.vtu` 74 MB / 1.86M 单元 / 256 piece；`part_level_0.vtu` 1.80 GB / 49.3M 单元。
- **注意**：VTU 只在启动时开才写；跑完（或被杀）之后再想要，只能重跑。

## 9. 复现命令

```bash
ROOT=/home/share/nsls_chenrl/ns-exo-port-20261119
P=$ROOT/ns-exo
cd $P
python3 experiments/ddconf/platforms/submit.py \
  --platform szcs --ranks 256 --nodes 4 --ranks-per-node 64 \
  --memory-mb-per-rank 5500 --timeout-seconds 43200 \
  --queue q_hpcapp --node-list '!cn12127' \
  --project $P --submission-dir $ROOT/campaigns/wholebody-fine/submissions/<run-id> \
  --name <job-name> \
  -- bash $ROOT/campaigns/wholebody-fine/submissions/wrap-prod.sh <run-id> \
     -ts_max_steps 54 -ts_max_step_rejections 2

# 进度 / 结果
grep "TS step=" runs/ddconf/wholebody-fine/<run-id>/solve.log | tail
grep "BENCH linear\|BENCH transient" runs/ddconf/wholebody-fine/<run-id>/solve.log | tail
```
