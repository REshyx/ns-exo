# 单次粗修正的独立有限元读回

`experiments/ddconf/numerics/coarse_correction_readback.py`离线检查同一`J,b`、同一高精度
reference和同一post-RAS残差上的一次粗修正。不调用PETSc、netCDF库、NumPy、MPI、求解器
或调度器，只读显式SHA/bytes绑定的小原件。`passed`只表示格式、几何、残差与原打印指标
复算一致；误差或残差增大也可通过读回，不能据此宣称修正有效或整个原作业通过。

```text
python -B experiments/ddconf/numerics/coarse_correction_readback.py --config INPUTS.json --output FRESH.json --map-output FRESH-map.csv
```

两个输出必须是不同的新路径。失败保留`passed=false`收据及部分map；原始失败和原件不改。
默认180s，参数只允许30..600s；单输入64MiB、累计读取256MiB，小网格最多50000点/
200000 TET4，矩阵最多25000行/2000000个存储非零，穷举点×线段最多2000万。
结束前重新读回全部已消费输入，拒绝执行过程中漂移。

## 原格式与清单

snapshot `step_N.bin`依次为：

1. 17字节ASCII fine-layout：16个小写hex和一个NUL；
2. big-endian double `dt,time,shift`；
3. big-endian int32 outlet数，以及该数目的double tangent；
4. PETSc AIJ对象：classid1211216，int32行/列/nnz、逐行长度、列索引和real-double值；
5. PETSc Vec对象：classid1211214、int32长度、real-double值，即b。

共享`reference/step_N.bin`依次为3个Vec：reference、RAS、`r=b-J*RAS`。
每种粗修正是五份真实Vec：`step_N-{solution,x,y,z,component}.bin`。`solution`在这里表示
单次粗修正c；其余四份是同全局行序的投影坐标和分量标记。行号就是J/Vec的全局索引，
不是Exodus节点号。分量0/1/2为速度，3为压力。不存在额外输入CSV。
所有对象均要求完整结束，无尾随字节；64位索引、复数、little-endian及其它格式明确拒绝。

清单结构如下；示意中的null必须换成原件真实描述符，否则拒绝：

```json
{
  "schema_version": 1,
  "kind": "ns_exo_coarse_correction_readback_inputs",
  "input_scope": "development_single_snapshot",
  "coordinate_unit": "cm",
  "expected": {"step": 0, "layout": "211bf4a4a3dbf023", "dt": 0.001, "time": 0.0005, "shift": 2000},
  "files": {
    "mesh": {"path": "LOCAL/fine.e", "bytes": null, "sha256": null},
    "boundary": {"path": "LOCAL/boundary.json", "bytes": null, "sha256": null},
    "graph": {"path": "LOCAL/graph.txt", "bytes": null, "sha256": null},
    "snapshot": {"path": "LOCAL/snapshots/step_0.bin", "bytes": null, "sha256": null},
    "shared": {"path": "LOCAL/reference/step_0.bin", "bytes": null, "sha256": null},
    "capture_log": {"path": "LOCAL/capture/solver.log", "bytes": null, "sha256": null}
  },
  "corrections": [{
    "method": "centerline",
    "files": {
      "solution": {"path": "LOCAL/centerline/step_0-solution.bin", "bytes": null, "sha256": null},
      "x": {"path": "LOCAL/centerline/step_0-x.bin", "bytes": null, "sha256": null},
      "y": {"path": "LOCAL/centerline/step_0-y.bin", "bytes": null, "sha256": null},
      "z": {"path": "LOCAL/centerline/step_0-z.bin", "bytes": null, "sha256": null},
      "component": {"path": "LOCAL/centerline/step_0-component.bin", "bytes": null, "sha256": null},
      "solver_log": {"path": "LOCAL/centerline/solver.log", "bytes": null, "sha256": null}
    }
  }],
  "provenance": []
}
```

`input_scope`可为`development_single_snapshot`或`archived_replay`，只是输入范围标签，
不替代原生终态审核。`provenance`可列出原控制收据/源闭包等小文件指纹，全部读回，
不据通用布尔字段自动授予资格。每个case/物理step使用一份清单；可同时列centerline和hand，
两者必须使用同一个J/b/ref/RAS/r及完全相同的有序物理DOF映射。缺失或失败方法不填成功占位。

## 几何、自由分量和行序

工具独立解析经典CDF1/2小型Exodus的float/double坐标、int32 TET4连通性和side sets，
并用boundary的wall/inlet标签及名称恢复全部受限速度节点。压力必须自由；墙/入口
速度恰有三个约束，内部/出口恰有三个自由速度分量。P2、部分分量约束、额外点/自由度、
重复节点坐标、坏连通、缺面和退化tet均不在范围内。

导出坐标对原节点做固定绝对`1e-11`（mesh coordinate unit）范围内的唯一匹配，
分量标签距整数最多`1e-10`，以处理原DMProjectFunction的舍入。记录实际最大误差，
没有round12键或静默合并。多候选也拒绝。完整自由DOF集合须精确等于几何约束集合；
不把缺失行简单视作零。仅已证实受限的三个速度误差分量补齐同质零，不重建物理边界速度。

输出CSV逐自由行给出method、step、row、原Exodus零基node、component、原/导出坐标、
体积权重、零基segment、该节点速度是否受限，以及reference/RAS/r/c和before/after误差。
另记录有序(node,component)的SHA。snapshot的分布式layout本身是不透明hash；
工具核capture和每个reader原日志中的同一hash、行数、step/time/shift，不声称从原Exodus
重新构造该分区hash。输入map的真实SHA和原始来源仍是行序绑定的必要条件。

## 独立残差和模态积分

以`math.fsum`重新计算`b-J*reference`、`b-J*RAS`和`b-J*(RAS+c)`的真实残差。
stored r与第二项须在原`1e-10*max(||b||,||r||)`一致性合同加上公开记录的浮点点积
舍入包络内相符。包络按每行存储项数、`sum(abs(Jij*xj))+abs(bi)`构成，单独列出，
不把它当求解器容差。reference仍须满足诊断相对残差1e-8；b=0时保留相对量null并按
原程序的绝对量约定单列。也单算`stored_r-J*c`，与原`BENCH coarse_error residual_after`
对齐；它与真实`b-J*(RAS+c)`的差额可见，不混称同一浮点运算。

每个TET4几何体积是`abs(det)/6`，向四个顶点各集总`V/4`。这是几何权重，
不更改生产FEM的正detJ门槛；原始连通朝向反号的数量另列。所有节点权重为正且总和
等于全体积V。原节点对全部graph线段穷举夹断投影，按最小平方距离、1e-18的平方距离
tie包络及较小segment序号选择切向。记录全部near-tie节点和距离差；这不是假定全域几何
误差或中心线管径加权最近距离。原BVH的遍历顺序未在离线重造，边界tie若导致原打印
不符将保留失败排查，不能调大容差隐藏。

令`e0=reference-RAS`、`e1=e0-c`，节点权重为mi、单位切向为tau，则：

- 轴向RMS为`sqrt(sum(mi*(e_u·tau)^2)/V)`；
- 横向RMS用稳定的`sqrt(sum(mi*|e_u-(e_u·tau)tau|^2)/V)`；
- 为直接核原打印，另保留原`max(0,|e_u|²-(e_u·tau)²)`形式，避免把相消舍入冒充真实横向误差；
- 段体积`Vs=sum(mi)`，段均压力误差`mu_s=sum(mi*e_p)/Vs`；段均RMS为`sqrt(sum(Vs*mu_s²)/V)`；
- 段内波动RMS为`sqrt(sum(mi*(e_p-mu_segment)²)/V)`，另给总压力RMS及其平方分解残差。

这些是几何集总的节点二次型，不是P1平方场的精确一致质量积分。没有移除压力全局均值或
改变gauge。空segment保留零体积和null均值/局部RMS。before=0的比值为null，并区分
both_zero/nonzero_after；有限非零分母的比值溢出也标为null/overflow，绝不填1或0伪装。
这里的误差是相对已存紧解线性reference的误差，不是连续方程精确解误差；小残差本身
也不是已知条件数下的解误差界。

坐标单位须匹配boundary的真实mesh_length_unit。graph文本自身无单位，此处明确假定它与
已绑定mesh同单位。速度和压力指标分别沿各自原Vec单位，不混加，不凭坐标cm就宣称压力
已经换成dyn/cm²；没有SI转换。原BENCH各12位打印量与复算值逐项比对，宽度和舍入包络
均保留在报告中；不存在强制after小于before的验收。

## 针对性验证与开发原件

```text
python -B verify/check-coarse-correction-readback.py --output FRESH-controls.json
```

可追加`--development-config PINNED-DEVELOPMENT.json`，仅核给定的单步开发原件。
合成oracle是一外tet加中心顶点的四tet划分：总体积1/6，四外顶点权重1/32、中心1/24；
只有中心速度自由，轴向/横向RMS应为1.5/2，压力段均3.125、段内平方波动2.109375，
压力总平方11.875。控制还覆盖CDF1/2和compact坐标、截断/端序/坏CSR/非有限数、
约束/坐标歧义/行序/来源layout/单位/时间/SHA拒绝、半修正、过修正、零分母和失败产物。

首份本地开发清单位于
`work/performance-evidence/coarse-correction-readback-dev-001/development-config-001.json`。
它只引用旧TS失败前已写出的Y30首次半步J/b（t=.0005、shift2000）与另行完成的单步
centerline reader。hand在本地PETSc3.25.1缺少tetra nearest而失败，没有对应成功Vec，
因此未加入这份开发读回。

## 深圳四进程的新运行

作业 2193608 在 Y30 和 Y65 上分别接受 3 步 BDF2。每个几何捕获起步半步（0.5 ms）与第三步（3.0 ms）的细矩阵和右端。对每份冻结系统先取得一个紧容差参考解并实际执行一次相同的 RAS，然后分别做一次物理一维或手工三维粗校正。两种方法共享同一份参考解、局部修正与余量原件。四个参考解独立回代的相对残差为 1.62×10⁻¹² 至 6.58×10⁻¹²。六个 MPI 启动、两个三步捕获和四个重放进程组均成功，原生终态为 SUCCEEDED，退出码 0/0。[完整运行与四份快照回代](../experiments/ddconf/evidence/20261120/coarse-correction-2193608-summary.json)

下表给出粗校正后除以粗校正前的量，范围覆盖两种几何的四份快照。速度按最近的中心线段切向分解，压力先按线段分组。速度和压力均用四面体体积集总的 RMS，残差采用原代数方程二范数。

| 指标 | 物理一维粗校正 | 手工三维粗校正 |
| --- | ---: | ---: |
| 轴向速度误差 | 0.410–0.483 | 0.486–0.496 |
| 横向速度误差 | 1.000–1.000 | 0.542–0.708 |
| 各线段平均压力误差 | 0.353–0.505 | 0.003–0.030 |
| 各线段内压力波动误差 | 0.581–0.736 | 0.126–0.152 |
| 原方程残差 | 14.65–40.10 | 8.12–17.08 |

四份快照上一维校正均减小轴向速度误差，横向分量的变化在舍入精度内，三维校正则同时减小横向速度误差和段内压力波动。两种单次粗校正都使原方程二范数残差上升。表中只测量完整 GMRES 迭代中的一次独立动作，误差以紧容差离散解为参照。患者长轨迹的同类模式还需另行测量。

对同一批校正方向做带权重的独立回代，给出了欧氏残差和几何加权速度、压力误差对权重的不同响应。四个三维方向都满足 `r·Jc < 0`，任取正权重均会增大这个单步的二范数残差。[系数、56 个权重点与逐项物理量](ddconf-coarse-correction-residual-ray.md)

归档的 333 份原件、9,406,347 字节压缩包和 SHA 均在汇总中。解包后，以含 `closed-index.json` 的目录为工作目录，将下例的三个路径改为本机的绝对路径。四份清单均采用相对于解包目录的路径，每一输入保留原字节数与 SHA。程序同时写逐自由度坐标、分量、参考、局部修正和粗校正。四组映射与首次独立读回逐字节一致。[四份可重放清单](../experiments/ddconf/evidence/20261120/coarse-correction-2193608)

```sh
python "$NS_EXO/experiments/ddconf/numerics/coarse_correction_readback.py" \
  --config "$NS_EXO/experiments/ddconf/evidence/20261120/coarse-correction-2193608/y30-step-0.json" \
  --output "$RESULT_DIR/y30-step-0.json" --map-output "$RESULT_DIR/y30-step-0.csv"
```
