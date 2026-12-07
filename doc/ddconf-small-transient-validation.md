# 原 Exodus 与缓存的真实短时积分门槛

2026-11-20 追加范围：本页是551版本的真实历史记录。后续独立源核发现稳定化G按体积回查不能唯一识别单元；本页的真残差、三步协议与存储等价结果均保留，但它们不独立证明该张量身份实现正确，不能替代修复后数值cohort的小例重新验收。正式大PDE计划已暂置held，见执行日志。

job `2183685` 已 SUCCEEDED：同一独立小项目、P4 单节点 `cn12122`、exclusive、2 GiB/rank、显式 `UCX_TLS=tcp,sm,self`。APP 精确冻结为 v9 `551559f`，fresh build 数值源码 `558806...`、binary `df6b27...`、实际 PETSc `48cd...`；只签出 y30 等小输入，没有拷贝 37M。控制器独立 pin 为 `c31964c`。v9、C5 和所有 SDK 原目录未改动。

新小 case 使用 C5 同字节 cache/admission 副本，保留原 Exodus 和 BC 源。原 controlled 的 dt=.001、BDF2/adapt none、RC 一致 Jacobian、KSP/SNES 容差、iteration caps、ASM/ILU 不变；只显式运行 `-ts_max_steps 3`。RAS、3D 手工实现、1D centerline graph 各做 Exodus/cache 两个独立 public run，单 child 120s，失败也继续其余组合。这里的 hand 输入是 packaged y30 coarse-on，不能当作新 patient 网格或 E6 等预算构造消融。

六组均由新严格审计及 Windows 归档独立重读通过：8477 tet / 4432 free DOF；accepted=3、rejected=0、终点 .003、正常 TS reason。每组实际 4 次 outer SNESSolve（含 BDF2 启动半步），每次 2 个 Newton iteration；其总和 8 与 BENCH 一致。每组 8 个 outer KSP，全数满足原 profile target，迭代和也与 BENCH 一致。没有为真实日志放宽任何 norm/计数门槛。

| 输入 | 方法 | outer KSP 迭代和 | 完整 TSSolve 秒 | 末态 norm（诊断） |
|---|---|---:|---:|---:|
| Exodus | RAS | 168 | 5.13828 | 5703.78410434 |
| cache | RAS | 167 | 4.82670 | 5702.37074632 |
| Exodus | hand | 19 | 4.73433 | 5702.81313231 |
| cache | hand | 21 | 4.85743 | 5702.80788529 |
| Exodus | centerline | 41 | 4.75429 | 5701.29517287 |
| cache | centerline | 40 | 4.83666 | 5702.03494351 |

这张表记录实际短运行，不作方法 speedup 或时间稳定性结论。multiplicative hand/CL 每 apply 含两次 local，RAS 只一次；当前试验没有 E7 同 sweep 对照。末 norm 的 Exo/cache 差分别为 1.41336、.00524702、.739771，只作诊断，不能当完整物理场相等，也尚未证明差异原因。

三方法在同种输入内的 fine layout/ASM 签名一致。Exodus 为 `211bf4a4a3dbf023` / `4f59bf58d1dac5c4`，cache 为 `bf43b5e2d05bd6df` / `bc68f71c05187107`。两者 ASM outer DOF 总数确实为 5513/5519、inner 均为4432，显示实际子域工作量存在差别；layout 哈希本身不能单独区分编号与物理分区变化。

全部 run 的原 BC 源、boundary.json、inlet waveform、outlets.csv 指纹及实际物理参数一致，已在新 gate 绑定；raw 日志还保留逐 step 的 outlet Q/dQdt/P/Pd。这里只证明相同 BC 输入与真实短时积分协议下的求解门槛，没有独立导出每个时刻的完整场或验证时间收敛阶。

完整 gate 路径：`/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-small-ts-app-v9-20261120/ns-exo/runs/ddconf-small-ts/validation-001/transient-gate.json`，SHA `19cddd7df562a47e5425d1aad33ba3e07679785f58943dcf24e0541b337fa645`。原始100份小文件（含 cache 副本、binary/build、每 run 的 log/options/launch/receipts）已归档，索引 `e53c79e6...`。紧凑证据见 `experiments/ddconf/evidence/20261120/small-transient-controlled-summary.json`。

该结果补上了真实小规模三步门槛，不代替 P128/P256、37M 读入/构造/求解或长时间稳定性验收。后续收紧容差诊断必须使用独立命名 profile、manifest、run-id 和结果，保留本轮 controlled 原参数与 gate。

后续单独的 [紧容差诊断](ddconf-tight-ts-diagnostic.md) 已完成：只用 RAS 两种存储，末 norm 差显著减小。该诊断不替换本页 controlled 参数、数据或时间，也不把有限精度 outlet 显示一致称为全场相等；两次 pre-MPI 失败独立保留。

当前公共 `small_transient_validation.py prepare` 支持 `--expected-cohort JSON --campaign NEW`，用于独立新APP；省略时仍为本页551历史默认。JSON必须为schema1、kind=`ns_exo_reviewed_application_cohort`，其 `expected_cohort` 精确包含 `source_commit`、`numerical_source_sha256`、`binary_sha256`、`actual_libpetsc_sha256`。声明不能自行扩张审计器内明确审定的数值源码/PETSc集合；新hash在源核与小门槛就绪前拒绝。

helper gate2185501在修复版96649af、数值源码`f623735c...`上真实7/7通过后，已为该源码登记与旧版相同的冻结/BDF2启动及local/coarse调用协议，实际PETSc仍为48cd。这个显式协议登记用于启动并严格验收新生产小PDE gate；不代表Jacobian、存储等价、三步TS或大PDE已经通过。旧422的P4超时与两个缺aux fatal原生失败继续分别保留，不靠白名单改写结果。

新prepare在提交前导入完整owned-process/NetCDF依赖，并调用实际APP的六个public CLI dry-run，保存argv/preview及其SHA。run只执行这些已审查命令，控制器超时会跟踪和终止其本地owned descendants并保存cleanup；不把该本地清理说成已独立证明所有远端进程退出。所有运行仍使用原controlled/120秒child/三步协议，失败不重试、不覆盖。
