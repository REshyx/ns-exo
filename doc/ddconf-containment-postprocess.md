# 已完成包含性 membership 的边界与节点体积权重后处理

此独立诊断复用2191760的原 `membership.bin`，不重新做包含性查询、不调用PETSc、不更改APP4c/BC/PDE。原node ID不排序或按坐标去重。目的分开两种观测：域外节点在原SideSet标签中的位置，以及它们在细网格P1 lumped-volume权重中所占份额。

显式角色来自原 `boundary.json` 的inlets/walls和其实际outlet参数CSV；所有SideSet的ID与原始name必须逐项完全匹配。患者outlet实际命名为side5…side60，不能用字符串包含outlet来猜。role-file采用版本化文本；原BC/CSV/映射均留SHA和前后闭包，未列出的SideSet拒绝，不忽略。

按原Exodus TET4局部face顺序 `[1,2,4],[2,3,4],[1,4,3],[1,3,2]`，将每个 `(element,side)` 关联到原3个节点。先将有界SideSet引用按cell排序，再一次流式扫全部tet connectivity，同时归并全部SideSet。每节点保存inlet/wall/outlet三个bit，输出互斥0…7八类，以及边界并集、未标记节点、三种inclusive角色、两两交集和三重交集。相交是节点集合语义；跨SideSet同facet另计excess，同一SideSet重复facet明确拒绝。

这里的labelled boundary严格指原SideSet face vertices的并集，未标记节点指其补集。程序不重新为37M网格外排序全部facet，也不单独建立新的global boundary-incidence证明。若要将补集称为几何内部，还须同时引用原raw/admission的完整boundary标签证明；不能用此次分类掩盖漏SideSet。

每个原tet的正体积为raw binary64坐标的det/6，拒绝非finite、非正体积或重复节点，不取abs。定义

```text
w_i = sum_{tet contains node i} volume(tet)/4
outside_lumped_fraction(t) = sum_{membership_i(t)=outside} w_i / sum_tet volume(tet)
```

它是细域P1节点basis的lumped积分权重。以节点是否域外选择basis后会覆盖邻接tet，不能解释成精确粗细域差体积或PDE误差。所有体积与权重单位cm³，节点份额与权重份额同时报告。正tet体积和节点权重采用补偿全局求和，守恒前置容差为 `abs(sum_i w_i - sum_tet V) <= 1e-10*max(sum_tet V,1)`；具体差值保留。孤立未引用节点允许权重0但单列，不把它丢出节点总数。

输出保留每节点role byte和IEEE binary64 little-endian权重，以及完整JSON表。stdlib wrapper独立流式读取全部输出，用Python整数与math.fsum重新核8互斥类、全部inclusive交集及三容差下的outside数/权重，不只相信passed。原fine/membership/BC/role/source/build/实际netCDF库前后闭合。原fine大SHA只在native作业内读取；输入与source均不改。

显式数组workspace上限512MiB；粗估含坐标、权重、两个mask、字节序转换最坏临时数组、SideSet引用及chunk buffer。NetCDF内部缓存和kernel page cache不计为数组证明，因此native资源仍建议2048MiB、共享单节点单核，避免独占节点挤占正式P128/P256。输入mesh只扫一次connectivity；完整输入前后SHA另外计入原生窗口。拟child900/outer1500/native1800秒，最终随ARM小例实测及ROOT资源审查冻结，当前不宣称大计算已完成或预算已获资格。

小验证先覆盖N27/T48的独立几何标签、packed/split坐标、两block全局element ID、跨label facet交集、Fraction全cell/全node权重，以及10个精准拒绝对照。再用实际y30原membership，对全部2176节点权重、所有SideSet角色/交集与三容差统计做独立NumPy/netCDF4核对。参考包只在已有本机环境中使用，不向SZ安装依赖；ARM生产wrapper保持stdlib。全部小门槛完成前不生成大作业提交资格。

source9b8a4cc已在独立ARM SDK001干净编译通过（285实际编译依赖，5.321s），binary154920B/SHA614d316f…、build97180B/SHAd83bb18e…。三正例与10精准负例全部保留原exit/cleanup；本机独立NumPy校验三个unit布局的全部27节点、实际y30全部2176节点，所有角色交集与权重都一致。unit另用Fraction枚举全部48个tet和27个节点，体积精确1；最大node-weight绝对差unit1.39e-17、y301.73e-18。实际y30体积2.661301299105712cm³，lumped总和同值；新C++合并窗口0.010793s、high-water18833408B。此小计时只用于有限资源设计，不作solver或大规模性能预测。

大输入只读header已实测N7183990/T37563960、61个SideSets、3735240条side引用；显式workspace公式366210012B（349.25MiB），低于512MiB数组上限。预计role/weight输出64655910B；其余输入前后SHA/metadata另计。建议共享1node/core1、2048MiB，child900/outer告警1500/native1800秒；保留原native affinity而不在共享节点任意选择CPU，线程数设1，无kernel isolation/性能资格主张。正式P128/P256优先，实际submit只由ROOT统一协调。

## 实际2192018及本地重放

ROOT协调正式资源释放后明确授权唯一提交；native2192018于2026-11-20 10:48:50–10:50:40 UTC在cn12038以共享单核2048MiB运行，SUCCEEDED0/0。原outer/child/输入前后完整SHA/source/build/285实际编译依赖/netCDF/profile/owned cleanup均闭合。C++完整消费37563960个正tet和3735240条side引用，体积与全部节点lumped权重总和均为10.158914367482149cm³，差0，无零权重节点。

在t=1e-8，原全域外1953263个节点分为labelled-boundary1845707个及未标记内部107556个；94.4935%的域外节点落在原边界标签并集。下表inlet/wall/outlet为inclusive集合，不能直接相加：

| 节点集合 | 全部节点 | 域外节点 | 域外P1 lumped权重占细域总量 |
| --- | ---: | ---: | ---: |
| all | 7183990 | 1953263 | 8.0626641% |
| labelled boundary并集 | 1867620 | 1845707 | 7.5056541% |
| 未标记内部 | 5316370 | 107556 | 0.5570101% |
| inlet | 1634 | 993 | 0.0302587% |
| wall | 1860258 | 1841781 | 7.4688171% |
| outlet | 8548 | 5208 | 0.0101776% |

inlet∩wall为348节点、其中296域外；wall∩outlet为2472、其中1979域外；inlet∩outlet及三重交集均0。全部8个互斥类、10个inclusive类、三档容差及其节点/权重指标保存在54行CSV和原JSON。节点域外份额27.1891%与lumped份额8.0627%是不同指标；后者仍不是精确域差体积。

C++metadata/坐标/SideSet准备2.897846s、cell体积/标签流式窗41.410726s、reduce/write0.995980s、程序总45.305019s，high-water321015808B。它们与整个native110s分别记录，不相加冒充纯算法或PDE成本。每节点role byte7183990B和权重57471920B原件完整保留，连同源/库/原native终态等共362path/76562588B逐SHA归档。原压缩包55753571B/SHA74e135b8…；原raw13380B/SHA315b4bb5…。

`verify/replay-containment-postprocess.py --archive-index <closed-index.json> --output <fresh-report.json>` 完全离线扫描全部输出、用Python整数和math.fsum重算所有互斥/交集及outside权重，并核原input/native/source/库的已记录闭包；Windows与WSL实际全部通过。工具不查询、不重读975MB输入或重做几何谓词，不能冒称独立重算了全部tet几何；那一层由原生产C++及此前全节点小例NumPy/Fraction验证支撑。tracked结果见 `containment-postprocess-2192018-closed-result.{json,csv}` 与原byte raw frozen记录。

这些观测支持把**共同边界PLC**作为后续几何对照的前置条件，不能只把内部点替换成centerline-Steiner就称同域受控消融。若共同S过细，粗pressure维度和粗因子预算也会随之增加，需显式报告，不能保持原71611DOF的口头预算。107556个未标记域外节点可能包括贴壁层；未测距，不称为深部点。这里不从任何节点数或权重比例推出传递算子误差、收敛原因或方法排名。
