# 单独收紧容差的 y30 短时诊断

本诊断保留原六组 controlled 结果与 gate `19cddd7d...`。新 manifest/profile 明确命名 `diagnostic_tight_ts`，仅把 KSP 和 SNES 的 rtol/atol 从 `1e-4/1e-6` 收紧为 `1e-8/1e-10`；dt=.001、BDF2/adapt none、三步、caps600/20、ILU1、物理和边界输入均不变。APP551 / 数值558806 / binarydf6 / 实际PETSc48cd 未改、未重编。这里没有提高正式 profile 精度，也不以诊断时间替代正式计时。

第三个提交前先在全新 SDK-v3 `c24fd64` 完整导入 OwnedProcesses 及其 tools 依赖，并调用实际 APP551 的两条完整 public dry-run。Root 已逐字复核 command/preview/preparation 指纹；实际执行复用同一 argv，E3、validation、P4、1 thread、独立 r3 campaign/runids。此前两次可避免失败都保留：`2183737` 漏 sparse tools 依赖，`2183739` 错用 solver 不接受的 E0 分类；它们均未启动 MPI 求解，不能记成紧容差 PDE 不收敛。

job `2183754` 已 SUCCEEDED：单节点 `cn12107`、P4、exclusive、2 GiB/rank、tcp,sm,self，600s allocation、各 child120s。Exodus/cache 两个实际 RAS 三步 run 均通过 public 及严格独立审计：accepted3/rejected0/t=.003、正常 SNES norm reasons、原紧 profile target、所有计数与有限值。四次 SNES 的累计 Newton=10，outer KSP 迭代和分别239/240。Windows 从46份原始归档再次独立重读通过；没有追加数学运行。

| RAS 三步 | Exodus 末 norm | cache 末 norm | 绝对差 |
|---|---:|---:|---:|
| 原 controlled | 5703.784104342093 | 5702.370746324605 | 1.413358017488 |
| diagnostic_tight_ts | 5702.675184270865 | 5702.675185372978 | 0.000001102113 |

这个包含速度/压力 DOF 的向量2范数差缩小约 `1.2824×10^6` 倍；紧结果的相对 norm 差约 `1.93×10^-10`。它说明此标量对联合 KSP/SNES 容差很敏感，支持不同 inexact 求解路径的影响；没有单独隔离 KSP 与 SNES，也没有证明唯一因果或完整场相等。

实际 argv 差分只有四个容差值与两条输出文件路径。源、binary、build、库、输入、BC 与物理身份在每种存储的前后匹配；actual PM/transport/layout 设计相同。Exodus 原/tight 的 fine layout 均 `211bf4a4a3dbf023`、ASM outer/inner=5513/4432、signature=`4f59bf58d1dac5c4`；cache 原/tight 均 `bf43b5e2d05bd6df`、5519/4432、signature=`bc68f71c05187107`。诊断没有为求一致而改变分区；两种输入之间的布局差别仍保留。主机不同和共同收紧两个 solver 的容差也提醒本结果属于诊断，不能变成唯一误差来源证明。

已有 `WkPostStep` 的三步两 outlet Q/dQdt/P/Pd 按实际 TS step/time 逐项对齐，无新增输出 flag。原 controlled 的跨存储最大**显示值**差为 Q=`9e-6`、dQdt=`.017661`、P/Pd=`8e-7`；紧诊断的这些显示值全部相同。原输出只有 `%g` 有限精度，零显示差不能解释为精确数值或全场相等；完整逐步显示值及差保存在独立派生审计中。

原始诊断：`/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-small-ts-app-v9-20261120/ns-exo/runs/ddconf-small-ts/diagnostic-tight-003/diagnostic.json`，SHA `6accc6ce4a5f97f68d42a4ddb60b755b1a72f3111e018b125d1e0d15f007a3ae`。归档索引 `b9ff4b35...`、本地独立复核 `fe5cfe1a...`；原两个失败索引 `6675c1f4...` / `77eb38a7...` 未改。紧凑证据见 `experiments/ddconf/evidence/20261120/tight-ts-diagnostic-summary.json`，失败另列 `tight-ts-pre-mpi-failures.json`。

本结果不表示 P128/P256 或37M 已完成，不证明时间收敛阶、长时间稳定性或原 controlled 的完整物理场精度。正式大例继续使用原受审 profile；后续需要实际大 run 目录独立验收。
