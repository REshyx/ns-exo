# 修复cohort主程序构造容量门槛

本预案只覆盖`phase=mesh`，没有矩阵、PC或PDE通过结论。固定APP为4c6568e、
数值源码f623735c、SZ solver92332297、build receipt fb1c18f7及实际PETSc48cd4c9e。
逐cell张量helper2185501、六组新TS2185581及生产consumer004/2185813均已独立
通过；consumer001日志解析失败、002/003运行库cohort拒绝均完整保留。
实际P-specific reader/admission仍须先通过；P128 load/emit不是完整准入。

## 首次请求与可算下界

| 项目 | P128 | P256 | 解释 |
| --- | ---: | ---: | --- |
| native布局 | 1×128 | 2×128 | 每rank独立一个core、单线程、独占；实际逐rank核验 |
| memory请求 | 3072MiB/rank | 3072MiB/rank | 每node393216MiB，低于adapter保守450000MiB ceiling；不是实测上界 |
| 原Exodus BC常驻 | 466.881MiB/rank | 相同 | 489559896B/rank；每128rank/node约58.36GiB |
| P0张量owned平均下界 | 20.15MiB/rank | 10.08MiB/rank | 仅9×double×tet/P；未含ghost/section/labels或不均衡 |
| 主程序child时限 | 3600s | 暂同、待重审 | 对实际主程序/launcher的有限上限，不是预计完成时间 |
| 完整public CLI时限 | 4800s | 暂同、待重审 | 还包括前后输入/依赖指纹和落盘 |
| 原生作业时限 | 5400s | 暂同、待重审 | 为bootstrap、清理及最终证据留余量 |

B61实际P128 reader最大rank HWM为557486080B（531.66MiB），与BC常驻做账约
998.54MiB/rank，只是预算代理；两项不是同时实测，更不是主mesh上界。
BC root读取阶段还可能同时保有约219.24MiB的4N double临时数组。
主程序另外做ParMETIS迁移、overlap1时旧/新DM并存、primary/aux section、labels
及closure index，实际峰值未知。reader默认不重分区/overlap0，不代替这些成本。

`run.py`实际一次run的S/H完整digest读量约3×(S+H)=19,877,541,990B：
selected_inputs的admission核验一次、metadata input_records一次、结束
unchanged_files一次。两项输入S=975748264B、H=5650099066B；预先dry-run、
manifest创建及controller自己的额外检查另外记账，不算在主程序child时限中。
此处不改变已冻结入口或省略校验。4800/5400s仍是上限，不据IO量推断吞吐保证。

## 环境与实际验收

consumer002/2185701说明cn12091可自动选择SVE512/SME KML路径，而构建记录为
NEON。PETSc本体SHA相同不足以使完整loader闭包相同，故保持严格拒绝；不能
用这一失败作PDE不收敛。未来主mesh/求解需固定并实际核验与build相同的运行库
及可比硬件路径。003固定cn12162也未匹配；004使用隔离固定NEON profile才完整
通过。两者说明hostname/native72F5不能预先认定资格。实际bound-CPU/每host库
独立探针的软件检查已过，计算资格仍另验；P128/P256最终扩展性不混未核硬件/库。

新容量run使用当时实际[128]证书和独立manifest/audit plan；旧证书不回填未来
[128,256]身份。只在完整public结果、实际uniqueCPU/layout、input/source/bin/
library前后、原生终态全部通过后记录fine cells/free DOF与构造通过。free DOF
在实测前保持null。各construction stage与rank HWM max/min/sum原样保存；
fine load/build/partition仍为混合窗口，静默不等于已经定位某个子函数。

P256须另外保存两个node的可获得资源证据；缺失snapshot标unknown，leader
不能代表另一node。native aggregate memory、含page cache的计数和process
HWM分开报告。任何超时/内存/通信/清单失败保持原参数、完整输出与终态，
资源或时限改变只另开attempt。通过mesh后才分别评估矩阵/ILU/粗层内存，
不能把本预算直接写成P128/P256 frozen linear或三步TS已安全可行。
