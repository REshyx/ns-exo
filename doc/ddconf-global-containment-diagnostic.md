# 原始全局粗域包含性诊断

目的仅是判断APP4c原始fine节点坐标是否属于全部156679个手工粗TET4的并集。输入仍为cm坐标，程序不缩放、不调用PETSc定位/最近点、不改缓存、BC或PDE。正式细网格有7183990个node records；37563960是tet数。节点不再次去重，身份为原Exodus node ID及对应坐标；输出不会自动与PETSc实际投影节点ID对应。

固定三档无量纲判据是存在粗tet满足所有四个 `lambda_i >= -t`，t依次为binary64的1e-10/1e-8/1e-6，包含等号。三档inside计数必须单调。fine按原node顺序流式读取；每个node写一个byte，三个bit表示三档inside，最终文件长度必须等于节点数。wrapper独立重算计数并hash该流，域外样例保留原one-based node ID与原坐标。相同外点数仍不能证明与native projected IDs逐点相同，更不能推出PDE作用误差或收敛原因。

## 候选无漏搜与精确语义

lambda_i>=-t且sum(lambda)=1时，令mu_i=(lambda_i+t)/(1+4t)，则mu非负且和为1。因此松弛tet的顶点为 `(1+4t)*v_i-t*sum(v)`。每个坐标的安全范围可写为：

```text
lower = min(v) - t*sum(v_j-min(v))
upper = max(v) + t*sum(max(v)-v_j)
```

不能只索引原tet包围盒。程序在t=1e-6按逐操作nextafter向外舍入构造上述范围，再建全局median BVH；父bbox是子bbox并集，不收缩。叶子完整保留每个原粗cell，遍历包含边界。该候选集同时覆盖三档数学判据，不依赖网格分区或ghost。

通常用含真实逆矩阵的外舍入区间计算四个lambda；只有确定全内或确定有一外时才作判定。临界项与不能安全区间求逆的cell使用精确IEEE dyadic三重积：从double位串解码整数×2的幂，只需整数加/减/移位/乘，比较 `N_i+t*D` 的符号，不作有理除法。负向tet按原det符号处理，不改输入节点次序。精确整数有明确大小上限；溢出、退化、非finite、unsupported block或资源预算不满足时失败，不把未知记成域外。

实现要求binary64、round-to-nearest、gradual underflow，编译显式O2/fno-fast-math/ffp-contract=off。它不依赖Boost，也不安装新包。NetCDF只用raw nc_get_vara_double，不应用CF scale/offset；仅接受3D坐标和所有完整TET4 coarse blocks。

## 独立小对照

`verify/check-containment-geometry.py` 用Python Fraction对每个指定小点枚举全部粗tet，独立于BVH、区间与C++整数。包含面/边/顶点、阈值相邻double、原bbox外但松弛tet内的角、反向tet、全局空隙、完整mantissa随机边界、近相关和下溢体积。另比较native无bbox全粗列表，退化必须精确拒绝。

`verify/check-global-containment-netcdf.py` 对APP4c同bytes y30 off/on分别新跑indexed和无bbox native路径，独立NumPy计算所有fine×coarse pairs；若浮点oracle在临界处分歧，限量使用全粗Fraction明确解答，超过上限则拒绝继续解释。另对固定inside/outside样例做Fraction全粗参照。记录每档结果、临界回退率、候选数、native时间和HWM；小例成本测量后再确定大作业资源，不能按合成小例预认大作业够快。

## 范围与执行保护

大输入固定APP4c：fine SHA585d0073…，975748264B；manual coarse SHAe7bc50d6…，13960420B。计划只读取小staging authority和文件尺寸，不读取/伪hash大payload；实际run在native allocation内才做完整输入前后SHA。source/binary/实际netCDF库、compiler dependencies、original argv、OwnedProcesses cleanup和原始输出都保存。large run不得在login执行，源码不提交调度作业。

ARM实际软件构建source2f25af2已通过，native binary SHA11e2b4e0…，311个实际compiler dependencies；209组2674点Fraction/native synthetic对照通过。系统Python没有可选netCDF4参考包，原import启动拒绝已保留，未安装包；改由冻结stdlib wrapper运行C++小诊断，把小原件交给本机已有NumPy/netCDF4独立参考。这不是修改原算法或放宽判据。

APP4c实际y30 fine为2176个nodes；off/on分别1598/1432个tet。四个全新ARM运行（各自indexed/no-bbox）全部结束、input/source/actual-netCDF/cleanup前后闭合。独立NumPy实际枚举3477248/3116032个pairs，与两native stream逐node完全一致，分歧0；各mask首4个原node还由Fraction枚举全粗域验证。三档outside均为1300/1291/1291，不选择能配合旧投影计数的单一阈值。

| 小例 | indexed实际谓词对 | exact回退 | fine读/判定/写合并窗 | HWM |
| --- | ---: | ---: | ---: | ---: |
| y30 off | 7638 | 0 | .006126s | 17842176B |
| y30 on | 7902 | 0 | .006129s | 18644992B |

这些是小计算资源锚，不是正式solver性能或大规模速度保证。完整小原件355个path/5218572B逐SHA归档；紧凑证据为 `experiments/ddconf/evidence/20261120/global-containment-y30-small-validation.json`。

候选大预算经ROOT消息确认可生成预览：1node/1rank/core1、2048MiB、独占节点；child1500s、outer告警2100s、native硬限2400s，谓词对硬上限2e9、leaf16/chunk16384。两次原文件hash加一次fine坐标scan约2.18GB，不能称为已证明纯IO瓶颈。索引持有156679个粗cell及其区间/树，不持有37M fine connectivity；估计百MiB级，仍保2GiB余量。原生硬限覆盖计算与完整SHA/收尾，超限保partial，不自动换精度或加预算；正式读取时机/唯一submit由ROOT协调，不进入PDE时间。

外层 `global_containment_bootstrap.py` 是独立受控文件，不修改已编译的2f25诊断SDK。preflight只核小source/build/library/proof闭包、原APP Git状态与大输入stat；实际CCS_JOB_ID存在后才进入完整hash和child。执行显式绑定现有allowed CPU集合中的一个CPU，记录前后affinity，不据此宣称kernel隔离或正式性能资格。2100秒alarm会令执行失败，2400秒native硬限还覆盖OwnedProcesses清理及原runner的输入后hash。输出单独保存controller、diagnostic、raw result、membership与partial，任一失败均不改为域外或补写成功。

唯一实际预览位于 `BASE/ddconf-global-containment-dev-20261120/sdk-001/preparation-001`（BASE为原SZ实验根）。`root-review-request.json` 14712B/SHAfc1ade6f…、`native-preview.json` 2709B/SHA9f020562…已冻结；实际ARM导入/preflight、bash语法和28项配置拒绝检查全部通过。46个小原件674025B逐SHA归档，未在准备阶段读大payload或创建native提交目录。完整参数、固定proof、原始输出路径及终态验收保留在tracked `global-containment-37m-preparation.json` 与两份原byte frozen记录。

ROOT随后唯一提交2191760；原预览的prepared状态表示生成时点，不回写为实际成功。实际native与输入/原membership/source/library/profile/cleanup闭包全部结束后，另立终态记录。准备通过、RUNNING或partial均不是全局包含性结果，也不改变PDE正式证据。

## 实际大诊断2191760

原生SUCCEEDED0/0，2026-11-20 10:15:39–10:16:40 UTC，cn19545。全部7183990个原fine node records与156679个粗tet完成全局查询；每节点一个byte的原membership完整保留。独立post-audit重算全部mask计数、核原生资源/输入前后SHA/source/build/311编译依赖/实际netCDF/原profile/OwnedProcesses闭包，并用独立ctypes NetCDF C读取16个原node共48个坐标标量，逐bit确认所有输出样例。没有在login重hash大输入；采用原allocation内实际前后SHA与固定staging authority对账。

| 无量纲barycentric容差 | inside | outside | outside节点份额 |
| --- | ---: | ---: | ---: |
| 1e-10 | 5230710 | 1953280 | 27.1893474% |
| 1e-8 | 5230727 | 1953263 | 27.1891108% |
| 1e-6 | 5232025 | 1951965 | 27.1710428% |

原mask0/4/6/7分别为1951965/1298/17/5230710，逐节点及全局均满足单调。实际27094455次谓词、精确回退0；coarse读入0.072444s、索引0.934733s、fine读/判定/写合并38.766836s、程序总39.784476s，进程high-water80748544B。以上是独立诊断成本，不进入PDE或正式scaling时间。

独立终态audit为 `preparation-001/independent-monitor-2191760/audit-001/closed-audit-001.json`，17450B/SHA4e15bfb1…；原membership7183990B/SHAe3000e20…。完整383原path/12045786B归档，压缩包SHA55bf3493…。tracked闭合汇总为 `global-containment-2191760-closed-result.json`，原raw与独立audit均以原bytes另存frozen证据。

容差是barycentric slack而非cm距离；未将这份node-ID stream与PETSc的1953267个实际投影ID逐点对照，计数接近不等于集合相同。也尚未按边界/内部分类或做体积加权，不能从节点份额推出域差体积、传递算子误差或PDE收敛原因。后续这些问题用独立后处理解释，本次包含性原件不改。
