# 候选 P256 中心线重复的封存时间窗口

本工具仅比较已严格接受的9d1/NUM1839、binary2149/build231a/PETSc48候选。
两个已关闭样本2192384、2192797均为2×128、48次GMRES，同一细网格与布局、
物理1D粗空间、RC预分配、ASM签名和规范化求解参数。第三个2192799只有在原件完整
关闭并保留原严格资格后才可加入；不读取活动文件、不查询调度器。

原P128固定工具、原证据JSON及其复放命令完全保留。新
`compare_closed_centerline_p256_windows.py`直接复用其Archive、严格JSON、BENCH与
PETSc事件解析器，独立核对P256的两host/256秩、所有原始runtime文件、每host七库和
原双零native终态。它不会重新授予正式成功或性能资格。

## 两份原值

| 窗口 | 2192384 / s | 2192797 / s | 后者减前者 / s |
| --- | ---: | ---: | ---: |
| `BENCH frozen`，完整KSPSolve调用 | 142.113041684 | 257.251112434 | 115.138070750 |
| `BENCH linear`，pre/post hook内 | 97.190040926 | 216.752887170 | 119.562846244 |
| 完整减hook，包含多个未分解区段 | 44.923000758 | 40.498225264 | −4.424775494 |
| frozen系统装配 | 59.487742293 | 62.531104776 | 3.043362483 |
| mesh/FE/transfer就绪 | 1422.273261925 | 1611.436116551 | 189.162854626 |
| public进程墙钟 | 1768.571109633 | 1985.762590436 | 217.191480803 |
| 粗层设置的`coarse_factor`子窗口 | 2.307356907 | 2.583245827 | 0.275888920 |

慢样本完整求解约为快样本1.810倍，hook约2.230倍。相同迭代数没有解释这个差异。
原件没有独立“首次完整PC设置”计时，该字段始终为null。实际PETSc源先执行KSPSetUp
和KSPSetUpOnBlocks，再进入pre-solve hook；应用post hook先停止计时，后做真残差
和报告。因此完整减hook既含前序设置，也含后序检验/报告，不能命名为首次PC设置。
`coarse_factor`也排除了前面的inner ASM设置。

| PETSc MainStage事件 | count(max)，两次相同 | 2192384 max / s | 2192797 max / s |
| --- | ---: | ---: | ---: |
| KSPSolve内部事件 | 1 | 97.205 | 217.42 |
| PCSetUp | 2 | 57.601 | 82.187 |
| PCApply | 50 | 94.047 | 211.38 |
| PCApplyOnBlocks | 100 | 30.485 | 121.70 |
| MatSolve | 150 | 73.483 | 151.03 |
| MatILUFactorSym | 1 | 9.1127 | 35.086 |
| MatLUFactorNum，未按owner分解 | 2 | 6.6166 | 21.393 |
| KSPGMRESOrthog | 48 | 7.3086 | 50.735 |
| VecMDot | 48 | 6.8408 | 49.621 |
| BuildTwoSided，整个MainStage | 466 | 91.616 | 196.05 |

全部79个事件名称与count(max)均相同。慢样本PCApplyOnBlocks的time max:min为10.1、
MatILUFactorSym为11.9、VecMDot为133.5；这些是已舍入累计事件的秩间极值比。
事件彼此嵌套，并且可能含等待，不能相加为互斥分解、不能把VecMDot或BuildTwoSided
时间直接称为网络成本，也不能由其中一个事件单独归因整个差值。

## 原始采样文件和内存

两次配置的runtime采样均为2s。2192384有4个原文件、512个envelope、653个sample，
覆盖256秩；2192797有2个文件、256个envelope、384个sample，同样覆盖256秩。
工具逐JSON行多重集重建，核原文件和launcher合并内容完全相同，不把重复envelope算为
更多进程。每个文件的host、原metadata、采样起止和计数均单独输出。

| 原host/file末尾 | sample数 | launcher启动后观测范围 / s |
| --- | ---: | --- |
| cn19568 / 897587657 | 128 | 1.480994–3.380826 |
| cn19568 / 897587658 | 128 | 1.587115–3.727887 |
| cn19569 / 897587657 | 141 | 1.072675–3.258931 |
| cn19569 / 897587658 | 256 | 1.610526–4.974110 |
| cn12120 / 897591540 | 256 | 1.534166–4.721741 |
| cn12130 / 897591540 | 128 | 1.612935–3.302720 |

这些是有限启动期sample的跨度，不是连续观测时长或长求解CPU占用。文件未记录完整
窗口起止的字段不予补造，不从文件名猜测测量覆盖。按实际记录的配置采样秒数和完整
workload/runtime身份分组；未来出现10s或不同配置时，工具分别汇总，不混入2s中位数。

两次分别运行在各自的两个host，每次256个主进程、每host128个，均实际绑定唯一物理核；
class为70156668…、七个KML
文件、NEON profile、公共环境、MPI版本与TCP传递相同。kernel cpuset仍是原始
unknown_unreadable，原资格采用native_exclusive_allocation_v1，没有改成内核已验证。
CPU频率、NUMA带宽、页面缓存、负载和通信的独占成本仍未观测；相同class与库不等于
这些运行条件被因果控制。

complete阶段maxrank HWM依次为1692430336B和1694146560B，sum-HWM为
406759673856B和408258682880B。这是进程启动以来的高水位及其归约，不是即时RSS或
同时发生的节点内存峰值。fine cells37563960/freeDOF23151328、fine layout
807af72d70e48512、ASM436d9eb0221d8ac2和新增RC唯一槽5929110保持相同。
这些标量/布局相同不代替大型矩阵逐项相等证明。

## 复放与输出

```text
python -B experiments/ddconf/numerics/compare_closed_centerline_p256_windows.py \
  --closed CLOSED-2192384 --closed CLOSED-2192797 \
  --source-repository LOCAL-GIT-WITH-9d1 \
  --petsc-itfunc PREVIOUSLY-ARCHIVED-itfunc.c --output FRESH-DIRECTORY
python -B verify/check-closed-centerline-p256-windows.py \
  --actual-report FRESH-DIRECTORY/comparison.json --output FRESH-controls.json
```

输出包括完整comparison.json、逐窗时间CSV、79事件CSV、全部原件解析索引与三份源
快照。输入均为本地已封存原件；失败写新目录failure.json，原件不修改。
初次两份复放核对2286份/47190959B原件。Windows与WSL各42项针对性控制通过，
含2s/10s分组、原始文件/launcher多重集、漏秩/移核/错host、终态FP、严格残差和
未测首次setup的null。旧P128原17项控制也各自重放通过。
