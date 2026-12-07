# 肿瘤内部斯坦纳点对三维粗空间收敛性的影响

状态：**探索性实验记录，不是验收结论**。`ddconf-experiment-checklist.md` 与
`ddconf-large-current-results.md` 均未据此更新。所有数字来自 szcs 的实际运行日志、
`result.json` 与冻结导出，失败项原样保留。

## 1. 问题

细网格上的 P1 速度场由节点值插值得到。肿瘤体内部若没有粗网格顶点，粗空间在该
区域就没有可承载速度的自由度——粗速度只能由肿瘤表面值插值出来，近似被钉在低值。
在粗网格肿瘤内部加斯坦纳点应当改善这一点，从而改善两级预条件的收敛性。

三个粗网格共用同一细网格、同一套边界、同一体积（5.599743 cm³），边界单元完全
相同，只有肿瘤内部的四面体剖分不同，构成干净的 A/B(/C) 对照：

| 变体 | 粗网格 | 节点 | 四面体 | 内部点 | 最差二面角 | <5° 单元 | <1° 单元 |
|---|---|---|---|---|---|---|---|
| `tumor` | `tumorCoarse_cm.e` | 1008 | 3095 | 0 | 0.3597° | 31 | 2 |
| `tumor-add1` | `tumorCoarseAdd1Point_cm.e` | 1009 | 2965 | 1（恰在肿瘤中心） | 0.9387° | 22 | 1 |
| `tumor-add17` | `tumorCoarseAdd17Point_cm.e` | 1025 | 3093 | 17（半径 0.5000 cm 球面） | 0.9387° | 18 | 1 |

肿瘤中心取 `(3.02360001, -0.34725702, -1.7350975)` cm，即 add1 那个点的坐标。

内部形状差异很明显：以肿瘤中心为球心，`tumor` 在 r<0.5 cm 内只有 11 个四面体，
最小二面角中位数 **8.16°**、长宽比最大 25.9；`tumor-add1` 在 r<0.75 cm 内有 193
个，中位二面角 **49.56°**；`tumor-add17` 在 r<0.75 cm 内有 165 个，中位 22.67°，
但在 r<0.30 cm 内有 14 个（中位 19.4°），是把支撑铺成一个壳层。

![肿瘤中心 0.75 cm 内全部粗四面体在 x-z 平面的投影。左：无内部点，核心被少数极扁单元（红，最小二面角<5°）跨越；中：一个点恰在肿瘤中心，形成以它为中心的扇形；右：17 个点铺在半径 0.5 cm 的球面上。青十字为肿瘤中心。](figures/ddconf-tumor-coarse-tets.png)

## 2. 输入与边界

细网格 `geometry/tumor/tumorFine_cm.e`：26,154 节点 / 129,003 四面体，体积
5.83056 cm³，包围盒 2.431223 × 3.256376 × 4.242828 cm，自由自由度 **74,820**。

Side set（三个粗网格与细网格一致）：`wall` id 5、`inlet` id 6、`side2` id 7。

| 集合 | 细网格 | 三个粗网格（完全相同） |
|---|---|---|
| wall | 19703 面 / 24.36266353 cm² | 1809 面 / 23.71126896 cm² |
| inlet | 131 面 / 0.15042527 cm² | 14 面 / 0.13581781 cm² |
| side2 | 128 面 / 0.10829331 cm² | 11 面 / 0.09844808 cm² |

`tools/exo_side_set_report.py` 独立复核：每个边界单元恰好被一个集合认领，无重复、
无遗漏、无内部面被误标。

出口用单支 rc（`-outlet_bc rc -outlet_wk_consistent_jacobian -outlet_wk_pv 0`），
参数由患者 56 个出口反解出的规律给出（在 `clipAndRemeshFine1_cm.e` 上精确验证）：
`Rp·A` 与 `C/A` 的离散度 0.21%，且 `Rd·C ≡ 1 s`、`Rp/Rd ≡ 0.25` 严格成立，于是
`Rp = 391.69111/A`、`Rd = 4Rp`、`C = 6.3826084e-4·A`。代入 A = 0.1082933103 得

    Rp = 3.616947e3, Rd = 1.446779e4, C = 6.911938e-5, L = 0

注意求解器对 `rc` 会把 Rp 归零（日志：`Warning: -outlet_bc rc zeros Rp=3616.95`），
实际起作用的是 Rd + C，平均压降按 `Q·Rd` 算。

### 2.1 实际流量必须实测，不能按面积推算

`BoundaryRadialValueNormal` **不是单位法向**：它在入口上的积分只有 0.01075 cm²，
而几何入口面积是 0.15043 cm²，相差 **14.0 倍**。因此"入口给 10 cm/s"并不意味着
90 mL/min。以 scale = −10 的已验收运行为标定：

| 量 | 实测值 |
|---|---|
| 出口流量 Q | 0.107479 mL/s = **6.45 mL/min** |
| 单位放大倍数对应流量 | 0.0107479 mL/s |
| 第一步出口压力 | 7.736 mmHg |

三个变体的 Q、dQdt、P 逐位相同（0.107479 / −21.496 / 7.73622），说明对照没有被
入口差异污染。本文所有流量都写成实测值，`cases/boundary/tumor-qN/inlet_1.dat`
的表头也记录了对应的 Q。

## 3. 结果

### 3.1 基准流量 6.45 mL/min（campaign `tumor-v4`，P32）

冻结线性系统（t = 0.0005、shift = 2000、`-bench_phase linear`）：

| 变体 | 粗单元 | 粗自由度 | 插值零行 | Krylov | 终止原因 | 真残差（相对） |
|---|---|---|---|---|---|---|
| `tumor` | 3095 | 1281 | 9114 | 8 | RTOL | 1.825e-5 |
| `tumor-add1` | 2965 | 1285 | 834 | 7 | RTOL | 1.892e-5 |
| `tumor-add17` | 3093 | 1349 | **447** | **6** | ATOL | **1.482e-5** |
| `ras`（无粗校正） | – | – | – | 600 | DIVERGED_ITS | 0.2794 |

"插值零行"是 `MatFindZeroRows(E)` 的规模，即粗空间完全够不到的细自由度。三档分别
占 74,820 的 12.2% / 1.1% / 0.6%。

![左：粗空间完全够不到的细自由度数量（对数轴），9114 / 834 / 447，即 12.18% / 1.11% / 0.60%。右：同一冻结系统的一次线性求解，8 / 7 / 6 次 Krylov，标注括号内为该次求解的真残差与终止原因；add17 触发的是绝对容差而非相对容差。](figures/ddconf-tumor-coarse-coverage.png)

三步 BDF2（dt = 0.005，T = 0.015）：

| 变体 | 通过 | 接受/拒绝 | Newton | 线性迭代合计 | TSSolve | wall |
|---|---|---|---|---|---|---|
| `tumor` | ✓ | 3/0 | 10 | 43 | 18.47 s | 35.9 s |
| `tumor-add1` | ✓ | 3/0 | 10 | 39 | 17.68 s | 33.9 s |
| `tumor-add17` | ✓ | 3/0 | 10 | **37** | 17.63 s | 33.4 s |

建立时间 6.19 / 6.34 / 6.71 s（add17 略慢，粗单元更多）。

**解没有变化。** 冻结解两两相对 L2 差：add0 vs add1 = 2.75e-7，add0 vs add17 =
**1.40e-8**；瞬态每一步的 SNES 范数 7 位相同；肿瘤核心（以中心为球心 r<0.30 cm，
120 个节点）的 |u| 在三个变体里都是 **0.0133866 cm/s**（全域中位 0.598）。因此粗
空间在这里只作为**预条件**起作用，不改变物理场；"内部速度不再被钉住"这一预期在
细网格解上看不到，能测到的是粗空间覆盖度与迭代次数。

![左：以肿瘤中心为球心的壳层内平均速度，三个变体完全重合；肿瘤核心 0.0134 cm/s，全域中位 0.598 cm/s。右：各壳层相对无内部点方案的差，全部低于求解容差 1.89e-05。](figures/ddconf-tumor-velocity-profile.png)

### 3.2 入口幅值扫描（campaign `tumor-sweep2`，P32）

| 出口流量 Q (mL/min) | 入口倍数 | add0 | add1 | add17 | add0−add17 | 节省比例 | Newton |
|---|---|---|---|---|---|---|---|
| 6.45 | −10 | 43 | 39 | 37 | 6 | 14.0% | 10 |
| 16.1 | −25 | 50 | 46 | 43 | 7 | 14.0% | 11 |
| 32.2 | −50 | 80 | 70 | 68 | **12** | 15.0% | 18 |
| 64.5 | −100 | 发散 | 发散 | 发散 | – | – | – |

表的读法：

- **出口流量 Q**：出口 rc 面实测的流量，`Q = 0.0107479 mL/s × |入口倍数|`。不是速度——
  法向场不是单位法向，没有单一的"入口速度"可报。
- **入口倍数**：`cases/boundary/tumor-qN/inlet_1.dat` 里的稳态 `scale` 值（基线
  `cases/boundary/tumor` 为 −10）。四个倍数的表格都只有 t=0 与 t=1 两行且相等，没有波形。
- **add0 / add1 / add17**：三步 BDF2 里**全部线性求解的 Krylov 迭代合计**，不是每步，
  也不是墙钟时间。
- **add0−add17**：17 点方案相对无内部点在绝对次数上的节省。
- **节省比例**：`(add0−add17)/add0`，即 6/43、7/50、12/80。另一种口径 `add0/add17−1`
  会得到 16.2% / 16.3% / 17.6%，两者不同，本文统一用前者。
- **Newton**：三步 Newton 迭代合计。同一流量下三个变体完全相同（10 / 11 / 18），所以
  只列一列——非线性路径与粗空间无关。
- 最后一行三个变体都发散：各自在第一步被接受、第二步被拒绝后停在
  `DIVERGED_NONLINEAR_SOLVE`，失败前已花掉的迭代是 262 / 250 / 246 次、Newton 31 次，
  这些数字不可相互比较，故不列表。

![左：三步 BDF2 的 Krylov 迭代总数随入口流量变化，三条线对应三种粗网格；64.5 mL/min 处三者同时发散。右：同一流量下 add0 相对 add17 多用的迭代数，6 → 7 → 12，随流量增长。](figures/ddconf-tumor-convergence-vs-flow.png)

- 节省比例稳定在 14–15%，与流量无关；**绝对节省随流量增长**（6 → 7 → 12 次）。
- 上限在 32 与 64 mL/min 之间：64.5 mL/min 时三个变体都在第一步同时
  `DIVERGED_NONLINEAR_SOLVE`（accepted 1 / rejected 1 / SNES 20），粗空间救不回来。
- 冻结线性系统对幅值几乎不敏感：6.45 与 64.5 mL/min 分别是 8/7/6 与 7/7/6，零行数
  不变（9114 / 834 / 447）。但同次数下残差质量差别明显：64.5 mL/min 时 add0 为
  9.12e-5（勉强压线）、add1 1.32e-5、add17 1.03e-5。

### 3.3 时间不能用来比较

本轮的 wall / TSSolve **不可比**。从各 run 记录的 `runtime-affinity-<node>-<job>.json`
看：`tr-q25-add1`、`tr-q25-add17`、`tr-q50-add1`、`tr-q50-add17` 四个挤在 `cn12039`
上，而 `tr-q25-add0`（cn12038）、`tr-q50-add0`（cn12040）独占。观察到的差距是
1.8–2 倍，远大于 8–18% 的迭代差异，且方向与"谁被挤"不一致，因此不能归因于粗空间。
要报时间必须加 `--exclusive` 并有重复样本。

## 4. 过程中发现并修正的两个输入缺陷

### 4.1 mm→cm 只缩放坐标，法向量留在 mm 尺度（10 倍误差）

新导出的 `tumour*_mm.e` 与旧 cm 版本坐标相差 <1e-9，但
`BoundaryRadialValueNormal` **逐点恰好 10 倍**（比值 10.000000，最大偏差 1.1e-16），
因为该场与长度成正比。`tools/scale_exo_coords.py` 原本只缩放 `coordx/y/z`，并在
文档中明确声明不处理 inlet 向量——第一次转换就带着这个 10 倍误差运行：

| | 入口法向 | Q (mL/s) | P 第一步 (mmHg) | rhs_norm | 三步瞬态 |
|---|---|---|---|---|---|
| 修正后 | 1× | 0.107479 | 7.736 | 0.0631 | 3/3 接受 |
| 未修正 | 10× | 1.0748 | 154.47 | 0.9065 | 全部 DIVERGED |

（Q 与 P 都正好 10 倍，是判定依据。）工具已加 `--field-scale NAME`（通过
`name_nod_var` 解析到 `vals_nod_var<k>` 再缩放，并打印缩放前后最大值），重新生成后
入口法向与已验收版本**逐点相同**（比值 1.000000），side set 面积不变。

### 4.2 `tumorCoarseAdd1Point_mm.e` 的法向量场整场为 0

不影响以细网格为 `bc_source_mesh` 的运行，但该粗网格不能单独作为求解输入。

## 5. 复现

```bash
# mm -> cm，同时缩放入口法向场，并归一 elem_type
python3 tools/scale_exo_coords.py tumorCoarse_mm.e coarse_scaled.e --factor 0.1 \
  --field-scale BoundaryRadialValueNormal_x \
  --field-scale BoundaryRadialValueNormal_y \
  --field-scale BoundaryRadialValueNormal_z
python3 tools/exo_tet4_petsc.py coarse_scaled.e tumorCoarse_cm.e
python3 tools/exo_side_set_report.py tumorCoarse_cm.e     # 独立复核 side set 与面积

# 输入闭环
python3 experiments/ddconf/run.py check --case tumor-add17-q50 --method hand

# 直接跑（需在 szcs 的计算分配内）
python3 experiments/ddconf/run.py run --platform szcs --ranks 32 --role validation \
  --timeout 3600 --campaign tumor-sweep2 --run-id tr-q50-add17 --experiment E3 \
  --case tumor-add17-q50 --method hand --phase transient --composition multiplicative \
  --coarse-weight 1.0 -- -dt 0.005 -ts_max_steps 3

# 提交到 szcs（submit.py 会包成 dsub 作业）
python3 experiments/ddconf/platforms/submit.py --platform szcs --ranks 32 --nodes 1 \
  --ranks-per-node 32 --memory-mb-per-rank 2048 --timeout-seconds 3600 \
  --project <repo> --submission-dir <campaign>/submissions/<run-id> --name <run-id> \
  -- bash exp-<run-id>.sh
```

冻结导出（`--frozen-export`，仅 `phase=linear`）产生 `frozen-{jacobian,rhs-*,solution-*}`
二进制，格式为大端 `int32 kind, int32 n, n×float64`；`frozen-solution-{x,y,z,component}`
给出每个自由度的物理坐标与分量号，可直接取速度场做后处理。

## 6. 结论

1. 肿瘤内部加斯坦纳点**确实改善收敛**，且单调：线性 8→7→6，瞬态 43→39→37，
   插值零行 9114→834→447。17 点方案（球面布点）最好。
2. 节省比例是 **14–15% 的迭代数**（`(add0−add17)/add0`），与入口流量无关；绝对节省随
   流量增长（6.45 mL/min 时 6 次，32.2 mL/min 时 12 次）。
3. **不改变物理场**：三个变体的解在 1.4e-8–2.8e-7 内一致，肿瘤核心流速恒为
   0.0133866 cm/s。粗空间是预条件，不是模型项。
4. 当前配置的鲁棒上限在 32 与 64 mL/min 之间；超过后三个变体同时发散。
5. 端到端时间在本案例上看不到改善：建立与装配占主导，Krylov 差异只有零点几秒，
   而本轮的时间数据又因作业共节点而不可用。

## 7. 未做 / 下一步

- **可比的墙钟**：`--exclusive` + 每变体 2 次重复，同时记录逐 rank 绑核与节点。
- **提高并行度**：当前粗空间仅占细网格自由度的 1.8%，P64/P128 下粗校正的相对
  权重更大，最可能把 15% 放大为显著差异。
- **流量上限二分**：在 −50 与 −100 之间定位发散边界（例如 −70），这是鲁棒性实验。
- **物理侧**：肿瘤核心流速仅 0.0134 cm/s（全域中位 0.598），形似盲端腔。若研究目标
  是肿瘤灌注，需要确认几何上是否存在穿越肿瘤的流道，而不是靠粗空间改善。
- **粗空间自身的速度场**未导出；现有冻结导出只含细网格系统。若要把"粗速度不再被
  钉住"做成直接证据，需要在求解器侧增加粗解导出。

## 8. 涉及的文件

新增：`geometry/tumor/{tumorFine,tumorCoarse,tumorCoarseAdd1Point,tumorCoarseAdd17Point}_cm.e`、
`cases/boundary/tumor/`（含 `boundary.json`、`inlet_1.dat`、`outlets.csv`）、
`cases/boundary/tumor-q{25,50,100}/`、`tools/exo_add_side_sets.py`、
`tools/exo_side_set_report.py`。

修改：`tools/scale_exo_coords.py`（新增 `--field-scale`）、
`experiments/ddconf/manifest.json`（12 个 tumor 案例）、`.gitignore`（wholebody 大网格）。

图表：`doc/figures/ddconf-tumor-{coarse-tets,coarse-coverage,velocity-profile,convergence-vs-flow}.png`，
由 `experiments/ddconf/numerics/tumor_interior_points_figure.py` 从
`experiments/ddconf/evidence/20261123/tumor-interior-points-validation.json` 生成
（网格图另读 `geometry/tumor/*.e`）。证据文件里每个数字都带作业号与来源，重跑后
只需替换该 JSON 即可重绘。生成命令：

```bash
python3 experiments/ddconf/numerics/tumor_interior_points_figure.py --output-dir doc/figures
```

运行记录：`runs/ddconf/tumor-20261123/`（第一版，法向量 1×，5 个 run）、
`runs/ddconf/tumor-v2/`（法向量 10×，7 个 run，瞬态全发散，保留为证据）、
`runs/ddconf/tumor-v4/`（修正后基准，7 个 run）、
`runs/ddconf/tumor-sweep2/`（幅值扫描，12 个 run，含 3 个发散）。
另有两次在旧检出上误提交的作业（`campaigns/tumor-sweep/submissions/` 与 v3）已被
`dkill` 取消，未产生 run 目录。

## 9. 同步记录

本工作期间 `szcs` 检出上先后出现四个与本工作无关的提交（`7bc04e3` 整机粗网格
elem_type、`07507bf` wholebody-flip、`e11518d` 入口公式注释、`1c335f2` wholebody-ramp），
均已合并回本机主线，`szcs` 通过 fast-forward 跟随本机提交，没有在超算上分叉实现。
其中一次 fast-forward 失败后提交脚本仍继续提交，导致 12 个作业跑在旧清单上；已在
数秒内全部取消（未产生 run 目录），随后提交脚本加入"fast-forward 失败即中止"与
"提交前校验目标清单存在该案例"两道护栏。
