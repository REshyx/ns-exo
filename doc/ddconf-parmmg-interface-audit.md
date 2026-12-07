# ParMMG 分区界面：源码合同、实际粗规模与缺失证据

本项只读取本轮 E1/E3/E5 的正式记录及精确源文件，不使用 recipes 中历史求解快照。
已完成的定量结果是 v6 小 E3 原日志重读和本地计数器验证；没有新 MPI、PDE 或患者 ParMMG 实验。

## 实际源链分成三件事

源审计以 v6 `ac1b9875d6f0697d6f706abc9c97a7ea791a97e5` 的
`src/fem/ns_exo_overlap_test.cxx` 为固定对象（229324 B，SHA256 `bd288cb92e6702150cd2bf12ebd6a69927137e495236d72b5df7cc1d8fdf1f9c`）。

| 对象 | 准确触点 | 能支持的结论 |
|---|---|---|
| 物理边界 | `CoarsenMeshParMMG` 2018–2043：复制 `Face Sets`，作为 `DMAdaptMetric` 的 boundary label；实际 PETSc adaptor 132–175、374、429–455：转换成 triangle refs，再重建同名标签 | 保留标记语义的传递路径。当前 `no_surf=false`，没有把全部物理表面三角形/点显式设成 required 的应用调用；不能据标签名称称物理 PLC 逐面不变。 |
| MPI 分区界面 | adaptor 208–335、377–382：从 PointSF 的共享顶点建立 node communicators，与 Face Sets 是不同输入 | ParMMG 知道哪些节点跨分区共享；不是把分区面塞进物理 Face Sets。 |
| 局部 remesh 的约束 | ParMmg1.5.0 `tag_pmmg.c` 39–99、375–405：给并行节点、边、面加 `MG_PARBDY/MG_REQ/MG_NOSURF` | 源码支持局部重网格阶段保护当前并行实体。它不是跨所有迭代、所有归属变动的输出等价证明。 |

`CoarsenMeshParMMG` 1943 在 P1 选 **MMG**，P>1 选 ParMMG。
v6 公共 `run.py` 298 行拒绝单 rank 的 `method=parmmg`；下面 P1 只能是明确标记的串行 MMG 对照。

`niter=1` 与 `nobalancing=true` 的组合只执行一轮 adaptation，并跳过该末轮输出 load balancing。
实际 adaptor 357、359–368 传入这些选项；项目 patch 将 nobalancing/ifcLayers 显式接到 API。
ParMmg `libparmmg1.c` 608–610 仍有初始 group split，897–906 中非末轮仍调用 repartitioning。
因此 `niter>1,nobalancing=true` 不代表迭代之间的界面不移动。
`ifcLayers` 是另一项位移层数控制，本轮公共 argv 没有显式设置，不能补称测过了某层数。
[参数定义](https://github.com/MmgTools/ParMmg/blob/v1.5.0/src/libparmmg.h)、
[实体标签](https://github.com/MmgTools/ParMmg/blob/v1.5.0/src/tag_pmmg.c)、
[重网格与再平衡](https://github.com/MmgTools/ParMmg/blob/v1.5.0/src/libparmmg1.c)。

应用 1954 行的 `freeze interfaces` 是意图日志；2035 行附近的 “freezes a face-only bit-index”
指 `DMLabelGetBounds` 的查询索引，不是第二个几何锁定机制。
正常 benchmark 先由 `DMSetFromOptions` 完成 fine load/distribution，再生成 coarse；
没有另设 coarse recut 时，`DistributeHierarchyOverlap` 只加 overlap。
本轮实际日志也记录 `no further recut`，但这不替代 ParMMG 内部前后几何/归属检查。

## 本轮正式小 E3 原件

`2181690`，2026-11-19，v6/ac1b987、binary `225cb6b2…`，P4/1host、sm,self。
从已审计的30行中只取六条 ParMMG：每条 `run/result/log/options/command/launch/PETSc log`
都按原 descriptor 取回重 hash；连原 source、submission/native，共48路径、1626574 B。
实际 argv 与带来源注释的 options 一致：level1、hsiz .23、hmin_frac .8、niter1、nobalancing true、fine/coarse overlap1。
实际运行打印 `no_surf off`。

| 案例 | P | fine tet / 实际 free DOF | ParMMG coarse tet / 实际 DOF | 重复 |
|---|---:|---:|---:|---:|
| y30 | 4 | 8477 / 4432 | 3437 / 1976 | 3次均相同 |
| y65 | 4 | 10825 / 5705 | 3915 / 2261 | 3次均相同 |

同一 v6 母审计的手工输入也应列出不同预算：y30 off/on 为1598/1432 tet、786/670 DOF；
y65 为2324/1910 tet、1148/892 DOF。ParMMG 的粗 DOF 分别约为 off 的2.514倍/1.970倍。
这些是不同构造策略/域/点集的观察对照，不能从同为4次迭代或粗 DOF 差推出界面锁定的因果效应。
此处也没有把真正1D图粗空间误当 tetra/Steiner 网格。

六条原件没有保存生成 coarse 文件、拓扑 hash、适应前后 MPI 界面实体计数或 required 标记计数。
更具体地，adaptor 397–399 读出 `requiredVer/requiredCells/requiredFaces`，422、455、464 随即释放；
没有将它们转为 DMPlex label，事后不能从现有 `Face Sets` 恢复。
所以目前不能给出“保留了多少分区面/点”的实测百分比，也没有同源 P 扩展粗规模曲线。

E1/2180715 的正式范围是 TetGen 给定点/边构造及缺边负例，不是 ParMMG 界面诊断。
当前37M受控 E5/求解矩阵只有 RAS、手工、1D；容量成功不提供患者 ParMMG 结果。
v3 patient pilot 与 v6 的源码、wrap 和运行环境不同，本表不纳入，也不合池。
旧 v6 数值验收只保留为历史事实；本次不为旧稳定化实现重新授予当前 PDE 资格。

## 可复现小入口与独立计数

`parmmg_interface_audit.py` 以完整 XYZ 键重建 owned-tet incidence。
它逐条验证 rank、global vertex ID/坐标、cell owner、ghost 对应、物理三角面标签及 manifold 性。
精确坐标排序使用 numeric order；不拿跨网格 local/global ID 当物理身份。
分别报告原 MPI 界面的点/边/面是否仍为任意实体、面是否仍跨 rank、保留面的 rank 集合和保留 tet 的 owner。
“精确未找到”不能被解释成已经识别了移动还是删除。`passed` 只表示完整计数合法，保留与否是独立观测字段。

35项纯 stdlib 控制覆盖9个解析可预期的 P1/2/4格点、halo不重复、漏 rank/重复 owned/坏 owner/
错坐标/坏标签/错实际DOF的拒绝，以及界面变形和纯重分区的分类。
真实 y30 另用 NetCDF/NumPy 的原 node-ID face incidence 与坐标计数器独立比对，3个 P 均通过。
该本地实验的 owner 是明确的 deterministic centroid 分割；不是实测 ParMETIS/ParMMG 分区：

| 本地 y30 控制 | MPI 界面 face | edge | vertex |
|---|---:|---:|---:|
| P1 | 0 | 0 | 0 |
| P2 | 90 | 150 | 61 |
| P4 | 285 | 483 | 202 |

原fine为8477 tet/2176 vertex。全量物理边界 union 算出的 P1 free DOF 可对照历史实际值；
本地计算不是 PETSc 实测。原数组单位由该输入的 BC authority 显式声明 cm。

`parmmg_interface_probe.py build` 将 v6 的完整 `MeshCountCells/CoarsenMeshParMMG` 函数原 byte 切片编入外部小程序。
仅准 hsiz .23、one level、P1/2/4、niter1..3；serial-first 和 complexity 分支显式 unsupported，不能换路降级。
原 APP 不改动。小程序导出 before/adapted/overlap 三阶段 owned/ghost connectivity、XYZ 和全部物理面标记，
另用独立 clone 测量 P1(vel3,pres1)、显式 inlet/wall union 的真实 global Vec 大小。
这个 DOF 量只属于外部几何 probe，不冒称完整 `SetupDiscretization` 或 PDE/动态 BC 验证。

后续拟定9个隔离 child：P1串行基线；P2/P4各比较 (niter,nobalancing)=(1,1),(1,0),(3,1),(3,0)，固定 no_surf=false。
原 y30 或 y65 文件同 bytes，分开输出；不得替换不同 P 的 fine 输入。
每个全局最多20000 owned tet、本地最多20000 tet/vertex、每rank/阶段 JSON最多32MiB。
建议最多2节点4rank、每rank1core/2048MiB、TCP、每child120s、controller1500s、native1800s、post120s、磁盘4GiB。
9×3×4×32MiB 的保守输出上界为3456MiB；这不是实测峰值或已提交资源。
原 P4 FEM 日志的 maxrankHWM约0.90GB只作预算背景，不是这个新工具的内存测量。

编译及计划命令（不启动 MPI）：

```sh
python experiments/ddconf/parmmg_interface_probe.py build --project FROZEN_V6 --output FRESH_BUILD
python experiments/ddconf/parmmg_interface_probe.py plan --driver FRESH_BUILD/parmmg_interface_probe \
  --mesh FROZEN_V6/geometry/y30/fine.e --boundary FROZEN_V6/cases/boundary/y30/boundary.json --output FRESH_PLAN
```

生成的 plan 明确 `ready_for_native_submission=false`，没有调度命令。
必须另外固定工具/launcher/owner/profile、输入与所有实际库的前后闭包，ROOT审资源与原生预览后才能执行。
保留全部 child/native 失败；required 内部标记依旧是未观测，不能用几何保留计数伪补。
如果需要该内部量，须在新的诊断 adapter 中于释放前另行导出，与当前 cohort 分开。

ROOT 后续已明确授权一个真实小批次。`parmmg_interface_execution.py` 因而补充独立有界控制：
只接受已编译的 SDK001/driver `48e0c93d…` 和原9项 plan `de784eb4…`，不改原软件、APP 或计划。
实际资源固定为共享1节点4rank、core1/2048MiB，使用 proposal 允许范围内的单节点；不占2节点做性能比较。
计数与软件控制不再冒充 native 资格；提交前须生成完整实际 prepare、九条 launcher 预览和原生 dry-run。
每 child120秒、controller1500秒、外层1650秒、native1800秒；外层 alarm 不被 child 的普通 Exception 捕获吞掉。
普通明确退出的 child 失败保留并继续其他项；超时或进程清理不闭合则终止余项，不让不明残留影响后续 child。
终态后独立重读全部快照、原 command/launch/cleanup、source/input/library 闭包与 native/SUB。
同 P 的初始 owned-cell/owner 完整字典也须比较，分区不同的政策观察不称严格受控构造消融。
此时所有9个实际 case 仍待运行；这里只登记入口与有限合同，不填未来结果。

另有独立离线 `parmmg_interface_tolerance.py`：将逐位签名与0/1e-12/1e-10 cm的明确绝对容差分开报告。
MMG scale/unscale 的末位舍入不能直接解释为点移动/删除。它对所有候选作精确dyadic距离比较，
只接受唯一双射；多候选或多对一保持歧义，不用 nearest 隐去不确定性。
同时计输入界面顶点中物理边界/显式 essential union 的交集，帮助区分受约束边界点与内部点预算。
8项平移、严格阈值、歧义与解析交集控制在Win/WSL通过；此后处理不改活工具或原快照。

## 来源边界

ParMmg1.5.0 源包 SHA256 `0baec7914e49a26bdbb849ab64dcd92147eff79ac02ef3b2599cb05104901a7a`。
当前实际 adaptor 为23333 B / `59de5a90…`；当前 installed ParMMG SO 为931352 B / `a6368df9…`，MMG3D为1142504 B / `e1999806…`。
当前 public libparmmg.h 与该源包对应文件逐 byte 相同（`80ecf9db…`）。
这些是现在观测的指纹，不能回填为 v6 当年的独立库内容证明。
v6 原件捕获的实际 PETSc是 `48cd4c9e…`；原 ldd 有 ParMMG/MMG 路径，但没有其独立库 SHA。
目前也没有不可变 PETSc/ParMMG 编译源全集，源码机制结论与实际实体输出证明继续分列。

## 实际九项：2192737

原生 **FAILED / 10001 / job1**，cn12038，13:01:51–13:04:41Z。九个 MPI child 的原退出码均为0，
逐 child 所有已跟踪本地进程清理通过、remaining 为空；source/input/library 前后内容记录全部闭合。
控制器154.501 s。批次仍失败：6项严格计数通过，3项 Face Sets 覆盖不完整。
原 SDK 的终态 audit 也拒绝原生失败；没有回填或重跑。没有 PDE 或性能资格。

| P | 迭代档 | nobalancing | owned coarse tet | 实际 P1 free DOF | 全局 Face Sets 缺面 | 原严格接受 |
| ---: | ---: | --- | ---: | ---: | ---: | --- |
| 1 | 1 | true | 2747 | 1629 | 0 | 通过，串行 MMG 控制 |
| 2 | 1 | true | 3055 | 1799 | 0 | 通过 |
| 2 | 1 | false | 3055 | 1826 | 38 | **拒绝** |
| 2 | 3 | true | 2714 | 1612 | 0 | 通过 |
| 2 | 3 | false | 2714 | 1612 | 0 | 通过 |
| 4 | 1 | true | 3437 | 1976 | 0 | 通过 |
| 4 | 1 | false | 3437 | 1976 | 9 | **拒绝** |
| 4 | 3 | true | 2726 | 1614 | 0 | 通过 |
| 4 | 3 | false | 2726 | 1644 | 58 | **拒绝** |

拒绝行的 DOF 是真实测量，但它对应缺标签后的约束，不能当作合法 BC 相同的粗工作量。
P4/niter1/nobalancing=true 的3437/1976重现 v6 原尺寸；本程序仅重用原构造函数，未重做原 PDE。
P1 后端是串行 MMG，不能将它计入“ParMMG 强扩展”。

### 分区面与物理边界分开计数

默认 niter1/nobalancing=true 下，P2 原分区面74、边124、点51；P4为192、327、138。
在预声明的绝对分量容差1e-12及1e-10 cm下，所有这些点、边、面均唯一匹配，
仍为分区面且 rank 集合相同。最大坐标末位差约5.1e-16 cm；逐位匹配只得 P2 的1/51点、
P4的22/138点，因此不能拿 exact-bit 不同直接否定实体保留。

P2 的51个界面点中26个在物理边界上，另25个在内部；P4的138个中78个在物理边界上，
另60个在内部。面本身由两个 owned tet 的全球 incidence 定义，与只有一个 owned tet 的
物理边界面不同。这是本例对“约束不只是物理表面”的直接计数证据。

niter1/nobalancing=false 时，原界面几何仍保留为普通网格面，但 P2 的原74面已全不再是
分区面，P4的原192面仅76面仍是分区面；不能把“所有者改变”当作“面被删除”。
niter3 两档中，P2/P4 原界面仅余1/51、7/138点，原边和面均不保留。
这与每轮重分区后保护当前局部界面的机制一致，不能把单轮结果推广为永远固定初始界面。
该小例中 coarse budget 随 P/niter 改变；没有隔离分区、额外适配轮次和后端差异的单一因果效应。

物理 marker 值保留也不等于同 PLC。默认三档 coarse 体积的绝对四面体和约为2.55985、
2.56198、2.57295 cm³，原 fine 为2.66130 cm³，表面面数和面积也变化。
本批 no_surf=false，不可将这些网格叫作固定原表面的粗网格，也不以此推断患者效果。

### 三个拒绝不是仅 owner/ghost 单份漏报

新 `parmmg_boundary_diagnostic.py` 以 global vertex ID 独立重建 owned tet 面 incidence，
对**所有 rank 的全部已导出本地 Face Sets**求并；没有只取 owner 标签。
它能区分“owner没有、但ghost持有”与“全球所有副本均没有”，不会把缺标签改成通过。

| 原拒绝档 | 缺面按配对完整参考赋 marker | 缺面所属新 owner 没有原本地该 marker | overlap 后恢复 |
| --- | --- | ---: | ---: |
| P2 / niter1 / balancing | 11入口27；102出口11 | 38/38 | 0 |
| P4 / niter1 / balancing | 102出口9 | 9/9 | 0 |
| P4 / niter3 / balancing | 11入口31；101出口18；102出口9 | 58/58 | 0 |

这里每个缺面都在同P、同niter、nobalancing=true完整参考中按完全相同三个 XYZ 精确命中，
没有靠平面位置猜角色。适配后与 overlap1 后的 owned 几何/所有者、全球标签字典完全相同，
缺面38/9/58全部持续，全球副本没有补上。可以确认**返回 DM 的导出 Face Sets 全球记录缺失**；
不能仅称 owner 过滤造成的显示问题。尚未导出库内部 faceTagsNew、required flags 或旧空 stratum 元数据。

当前匹配源 `parmmgadapt.c:451–452` 在新面重建时先问旧 rank 的
`DMLabelHasStratum(bdLabel,faceTagsNew[i])`，仅为真才赋新标签。
实际运行的48cd库在 `DMAdaptMetric_ParMmg_Plex` 的 `0xaeca7c` 调用 HasStratum，
`0xaeca84–0xaeca88` 读返回布尔并条件跳过 `0xaecaa0` 的 SetValue，已保全有界反汇编。
全部缺面与旧 owner 无该 exported marker 一一对应，强烈支持本地 stratum 过滤的解释；
这与“ParMMG 无条件丢弃物理边界”是不同层次，仍不声称恢复了原构建的完整源 inventory。
后续若修库，应另源/库 cohort 用全球 marker authority 做完整回归，不能给本批失败补标签后冒充成功。

原274件、14,678,273 B已逐SHA归档；index `759ce6c9…`，压缩包 `154c369b…`。
原失败、全部75份逐rank网格快照、九份 launch/cleanup、输入与源均保留。
新增26项 owner/ghost/缺面控制、12项含实际冷重放的拒绝控制，在Win/WSL通过。
完整独立重放绑定原 index 的bytes/SHA，保持9项中6接受/3拒绝：

```text
python experiments/ddconf/parmmg_terminal_replay.py --index ORIGINAL/index.json --objects ORIGINAL/raw --output FRESH.json
```

本例支持将全局面/点约束与粗 DOF预算列入后续 E6 同PLC非嵌套对照；
不能从这九项构造观察宣称数值收敛、性能优势或37M患者 ParMMG 结果。
