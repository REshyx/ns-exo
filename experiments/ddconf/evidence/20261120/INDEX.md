# 2026-11-20 新流式缓存实验

本目录保留新 ns-exo 实验的小型原始摘要、精确文件身份和失败状态。
大 binary payload/完整日志保留在各摘要所列的独立远程 run 目录和本地 work 归档；
该归档目录是本轮证据存储，不是历史 work* 求解器或旧实验数据来源。

## 当前正式结果

- 37,563,960 个四面体、23,151,328 个自由度，P128/P256 均完成主程序构造。基线 P256 手工与物理中心线均完成冻结线性和三步 BDF2，完整 TSSolve 分别为 2869.562 s 和 4062.122 s。[结果总表](../../../../doc/ddconf-large-current-results.md)、[手工三步](root-transient-p256-hand-001-accepted.json)、[中心线三步](root-transient-p256-centerline-001-accepted.json)
- 新 P128 手工作业 2190649 使用同一正式基线和新的有限时间预算。原手工和中心线首次 Jacobian 装配超时均保留。含原失败的全部 31 行进入新清单。[新作业与计划](p128-first-jacobian-budget-actual-plan-and-hand-submission.json)
- RC 结构预分配候选的四项小规模验证已闭合。生产矩阵对照和六组 P4 三步积分分别验证结构及积分行为。六组共 48 次 KSP 真残差和 24 次 SNES 结束状态已复核。粗缓存试验在 P1/P2/P4 上另行复算 182 个真残差。[四项资格](rc-v4-four-gates-qualification-bundle.json) [生产矩阵](root-rc-production-pair-v4-2190280-independent.json) [六组原件](rc-six-ts-v4-2190606-closed.json) [粗缓存逐秩结果](coarse-cache-2190956-closed-result.json)
- 37M 手工粗网格的 P128/P256 插值矩阵全零行数为 362,970 和 362,964。P256 冻结与三步构造的投影和零行统计相同。[原始日志与跨分区比较](hand-transfer-p128-p256-original-logs.json)

## 分阶段证据

早期 551/558 稳定化实现用单元体积识别张量 G，存在身份歧义。该版本的 FEM 记录保留原软件标识。后续 4c 正式基线使用逐单元 P0 张量；下表各行按产生时的阶段和版本解读。几何、转换和 reader 等价性记录有各自的独立输入证据。

| 证据 | 可支持的结论 | 不支持的结论 |
| --- | --- | --- |
| [2182883](stream-cache-attempt-2182883.json) | 独立 raw 小例通过；转换因 PETSc geometry API 缺 J buffer 失败，根因明确，旧失败保留 | HDF5/admission/PDE 成功 |
| [2182926](stream-cache-attempt-2182926.json) | raw/prewrite/cache 1/2/4 全记录/几何通过；admit 的动态耗时身份比较错误导致整体失败 | 该作业完成 BC/J/RHS/PDE |
| [2182963](stream-cache-attempt-2182963.json) | 全记录和 schema2 通过；坏面负对照触发合法 boundary_coverage，但分类清单漏列，整体失败保留 | 该作业完成后续 BC/J/RHS |
| [2182987 完整小例](stream-cache-small-backend-summary.json) | 11 launch、raw/native/indexed/复用三方穷尽、5 类负对照、BC/入口、4432 DOF、冻结 J/RHS 与 own/cross 真残差全部通过；准许固定 A003/B007 进入大文件准备 | 37M 准入、P128/P256 或三步积分成功 |
| [003 成本与记录审计](stream-pilot-003-cost-audit.json) | 单次同 binary indexed baseline/reuse 的完整 stream 阶段与 2E proof、穷尽记录比较身份；保留整体负对照分类失败 | 显著加速、37M 时间预测、整体小例或 PDE 通过 |
| [004 成本审计](stream-pilot-004-cost-audit.json) | 完整小 gate 的单次阶段观察；stream 开销减少，总转换未显示优势 | 统计显著加速或大文件预测 |
| [2183009 大准备启动失败](stream-prepare-2183009-resource-failure-audit.json) | 真实单 replica/16 cores/256GiB/独占和资源 guard 通过；扫描冻结源码中的合法 symlink 提前拒绝，未开始 oracle | 大网格构造、数值或内存不足失败 |
| [当前 patient 中心线图审计](patient-centerline-graph-audit-20261120.json) | 本项目输入实际连通 C=1，V=3773/E=3772/cycle rank=0，终端与 degree1 全覆盖 | volume 域的 Euler 特征、解剖环路已证实、三维 PLC 粗网格丢失拓扑 |
| [2183332 快速版本完整小例](stream-cache-evp-small-backend-summary.json) | A37/B61/实际 libcrypto 的完整小 gate、全部负对照与原方程数值检查重新通过 | 纯哈希微测增益等于整体大网格加速 |
| [快速校验独立差分](fast-validator-independent-review.json) | 保留全部格式门槛，26048 条 old/new 接受及拒绝结果、解码位模式一致 | 大文件已通过 |
| [v8 替换与 v9 启动快照](stream-large-v9-start.json) | v8 原始正 tet 扫描及慢分区观察、人工取消原生终态完整保留；v9 固定新小 gate 后 fresh build/资源 guard 通过并开始 oracle | 完整 oracle、HDF5、P128/P256 FEM 或 PDE 成功 |
| [v8 完整取消审计](stream-prepare-v8-2183085-prefix-audit.json) | 取消时的最终候选分区进度、原生 137/10003 终态及原始资源字段；旧文件全保留 | 原时限已触发、完整 canonical oracle 或构造通过 |
| [小缓存实际 P128/P256 布局](small-cache-layout-p128-p256-audit.json) | 2183444/2183445 原生成功、真实 [128]/[128,128] 布局、独立绑核、实际 TCP 环境、全 E/I/L 字节比较通过 | 37M reader、BC/FEM、PDE 或扩展效率通过 |
| [小缓存联合准入与公共入口](small-cache-union-metadata-public-entry-audit.json) | 复用两组实际 reader 的新 [128,256] admission；公共 P128/P256 选择通过、未证明的 P512 拒绝 | 新增 MPI/PDE 或大文件准入 |
| [当前 1D 图粗空间身份](centerline-graph-identity-review.json) | 图文件/实际 basis/模式及 graph segments/transfer DOF 的源核身份，严格布局与反例控制 | 中心线斯坦纳点四面体粗网格或真实大例扩展比 |
| [冻结构建身份](stream-v9-fresh-builds.json) | SZ v9 与 Dawn 新构建通过，数值源码集合相同；源码提交/平台 binary/PETSc 分开记录 | 新跨平台数值或性能结论 |
| [严格批量审计就绪检查](large-audit-readiness-review.json) | 真实小例回放、原 profile 容差、严格 SNES 及 transfer/fallback/布局反例通过；三步正例明确为 synthetic | 真实三步积分或大例求解成功 |
| [六组真实小积分](small-transient-controlled-summary.json) | 2183685，三种方法各原 Exodus/cache，真实三步、零拒绝、全部原 SNES/KSP 门槛与计数严格通过；原日志和实际布局差异保留 | 大例积分、完整场相等、时间收敛阶或单次计时的速度优势 |
| [37M 独立原始 oracle](stream-prepare-v9-2183395-raw-oracle.json) | 完整 E/I/L 及几何验收通过，82,552,396,960 B canonical，输入前后身份不变；成功私有临时文件按 journal 清理，规范数据保留 | HDF5/prewrite 等价、P128/P256 reader/FEM、实际 DOF 或大 PDE 成功 |
| [独立紧容差小诊断](tight-ts-diagnostic-summary.json) | 2183754 两组真实 RAS 三步通过；四个 KSP/SNES 容差联合收紧后，末 norm 差由1.41336降至1.10e-6，各自分区未改；原控制组保留 | 唯一误差原因、完整场相等、正式配置已改变或大例已通过 |
| [紧诊断两次启动失败](tight-ts-pre-mpi-failures.json) | 2183737 sparse依赖缺失、2183739 CLI标签错误完整保留；两者均未启动MPI求解 | 紧容差 PDE 不收敛或数据可被成功尝试覆盖 |
| [B61 owner-copy 源码与实际布局审计](b61-owner-copy-audit.json) | 当前 PETSc storage3 路径排序 SF leaf，384 份小例 P128/P256 rank manifest 的 owner_copy_bytes 均为 0；保留 8 MiB stream buffer | 大网格实际内存或 reader 已通过、需要按理论上界扩大 buffer |
| [真实小积分成本与源码解释](small-transient-cost-observations.json) | 六个 controlled run 的细层更新、hand/centerline 粗层窗口和重用范围；区分嵌套计时、窗口与独立分解次数 | 单次计时速度优势、所有固定 dt 只需一次中心线重建、改变粗空间的单因素消融 |
| [37M 同次流式转换](b61-v9-conversion-audit.json) | 2183395 的 B61 indexed 单次 source load、完整 prewrite 与原子发布 HDF5 通过；缓存 5,650,099,066 B，转换 3970.731s，完整检查点 HWM 19.303 GiB | raw/prewrite 逐字节 baseline、实际 P128/P256 reader/FEM、DOF 或 PDE 成功 |
| [新数值cohort验证入口预检](small-transient-controller-preflight.json) | 独立e09a2c2 SDK在SZ实际导入完整依赖，并经原551APP六个公共CLI dry-run核参数与指纹；未审定数值hash仍拒绝 | 新MPI/PDE、修复后数值验证或大网格通过 |
| [37M prepare 完整闭合](stream-prepare-v9-2183395-prepared.json) | 原始oracle、同次prewrite/HDF5、外排序、82,552,396,960 B逐字节baseline全部通过；native2183395成功、总11052.09s | 实际P128/P256回读、FEM自由度、矩阵/线性或时间推进通过 |
| [首个P128站点启动失败](stream-reader-2185517-site-hook-failure.json) | 2185517在cn12062缺失site host-pre-hook，0wall、未启动controller，全部提交/原生错误保留 | 网格读取、资源guard、实际128布局、输入错误或PDE不收敛 |
| [稳定化单元身份解析反例](stabilization-metric-identity-review.json) | 等体积异形tet及跨DM/近似体积/线扫反例，旧源码绑定；合法PETSc附加constants槽已核清 | 已测患者PDE误差大小、越界或修复后PDE通过 |
| [首次真实helper门槛失败](stabilization-metric-probe-attempt-001.json) | 2185461的P1/P2通过、P4因空rank坐标场懒集合错序超时，整体失败保留；2185462精确缺aux中止另存 | P4、完整helper gate、生产PDE或final fatal库证据通过 |
| [修复后真实helper门槛](stabilization-metric-probe-attempt-002.json) | 2185501成功；P1/P2/P4共18正阶段张量误差0，覆盖空rank、ghost、跨DM；旧实现/API拒绝各自原样留证 | 九个生产回调的完整数学证明、BC/J/RHS、三步TS或37M PDE通过 |
| [修复后helper独立审计](stabilization-aux-966-independent-actual-audit-002.json) | 逐raw核完整source/bin/lib、各shape/owned/ghost/empty/24DOF；fatal仅精确拒绝观测 | 缺失的fatal最终launch/lib可补认或helper等于PDE正确性 |
| [新f623冻结/BDF2协议源核](f623-source-protocol-independent-review.json) | 54个完整协议/PC函数保持原字节；有条件推导三步对应半步启动加三次完整步，实际计数另验 | 全FEM未改、九回调生产数学门槛或患者PDE已经通过 |
| [新f623六组真实小积分](stabmetric-six-ts-independent-audit-001.json) | 2185581新4c/f623/923/lib48 cohort；六组各3步零拒绝，24次SNES及48次外层KSP原门槛独立通过，手工1291投影原样报告 | 计时优势、hand严格几何支撑、完整场相等或大规模PDE成功 |
| [P128三次原生调度与读取边界](stream-reader-p128-attempts-001-003.json) | 001站点hook失败、002排队人工取消、003在cn12060实际128独立CPU/TCP读取通过；闭合reader763.544s、37,563,960tet/82,552,396,960B及输入前后身份完整 | 外排序、全两pair字节比较、P128准入、主程序构造或PDE成功 |
| [P128 closed reader逐rank归档](stream-reader-p128-2185618-reader-boundary.json) | 522份小原件逐SHA核对；128rank完整E/I/L及正tet覆盖、实际库、maxrank HWM与计时scope独立闭合 | rank0 load marker等于全MPI makespan、reader等于FEM、排序或准入通过 |
| [新生产consumer首次失败与派生审计](stabilized-consumer-attempt-001.json) | 2185605七个MPI exit0，但旧控制器误读BC前缀而整体失败；另存只读数学/J/RHS/四真残差检查 | 派生PASS可以覆盖原生失败或替代完整新gate |
| [consumer第二次KML cohort拒绝](stabilized-consumer-attempt-002.json) | 2185701数值检查通过但cn12091选择SVE512/SME库，与NEON build不符，严格拒绝；原件和独立诊断保留 | PETSc本体相同即全部库相同、矩阵诊断可补认完整provenance、失败耗时可混入扩展比 |
| [Dawn修复版本隔离构建](dawn-f623-portability-preparation-001.json) | 复用SSH master，APP4c/f623及两helper fresh compile通过；原canonical保留，四个Slurm候选均仅dry-run | 新MPI、Dawn生产PDE或跨平台性能成功 |
| [consumer第三次库身份失败](stabilized-consumer-attempt-003.json) | 2185741在cn12162仍选择SVE/SME，七个MPI正常结束但完整cohort拒收；原件/诊断保留 | 同hostname证明NEON、独立数值诊断能覆盖原生失败 |
| [固定NEON完整生产小资格](stabilized-consumer-attempt-004.json) | 2185813原生成功；七MPI、两FD、三出口、完整入口、J/RHS及四原真残差、两独立审计/profile前后闭合，253份原件独立回放 | 每rank历史KML内容全观测、同CPU或大PDE、提速 |
| [KML选择机制与隔离profile](szcs-kml-selection-independent-review-001.json) | 已装脚本/ELF来源、当前七库SHA/重复source稳定、同名native型号不足的实证；原脚本和失败不改 | 登录检查本身等于计算资格或固定NEON等于同硬件 |
| [新writer完整C6资格](buffered-writer-c6-summary.json) | 2185842完整11MPI、5具体原生data拒绝、六current-validator操作与原consumer门槛通过；3880份原件、141632288B规范流离线逐byte回放 | 37M准入、独立大缓冲速度比或大PDE成功 |
| [已闭合reader恢复计划验证](stream-resume-d4f6506-plan-validation.json) | 实际C5/大P128 metadata-only plan通过；新895借旧C5 gate拒绝；串行allocation与复用reader P分开 | 已实际重排或生成新大admission、重新执行MPI |
| [CPU/每host库探针软件准备](runtime-hardware-probe-preparation-001.json) | 独立SDK及48项有界Linux检查、P4/P128/P256实际只读plans通过，APP/launcher不改 | 实际worker/同硬件性能、数值MPI或PDE已通过 |
| [P128原排序阶段超时终态](stream-reader-p128-2185618-validation-timeout.json) | 2185618原4500s阶段上限超时，MPI reader仍单独PASS；19份原件独立核SHA，214份86.5GB partial原样保留，cleanup闭合 | 已完成canonical/geometry/比较、P128 admission、native总时限耗尽或PDE失败 |
| [首个实际资源探针失败](runtime-probe-sdk001-p4-failed-independent-001.json) | 2186117四个原global rank/绑核齐全但无LOCAL变量，worker未采CPU/7库；18份原件独立核SHA，cpuset EACCES单列unknown | 混CPU、库不匹配、同硬件资格或PDE执行 |
| [SDK002原子选举软件准备](runtime-probe-sdk002-preparation-001.json) | schema2/68项Linux检查及真实APP只读plans通过，local_rank可空、CPU类别与kernel状态分开 | 已在计算节点完成native采证、同型性能或PDE |
| [计算环境缺CLI前置失败](runtime-probe-sdk002-p4-failed-independent-001.json) | 2186228在config发布/launcher之前找不到djob；8份原件独立核SHA，0worker/query/PDE | CPU/库失败、已核source-after或native isolation通过 |
| [显式CLI路径仍不存在](runtime-probe-bootstrap003-p4-failed-independent-001.json) | 2186237实际PATH已含CLI目录但文件不存在，bootstrap拒绝；3份原件独立核SHA，OUT未创建 | SDK运行、worker/CPU/库观测或PDE执行 |
| [实际CPU与每host七库观察](runtime-probe-sdk002-observation004-independent-001.json) | 2186251原生成功；38份377536B原件独立回放，四个CPU完整class70156668、唯一真实当选PID与七库身份通过 | kernel mask可读、native isolation、main CPU覆盖或性能/PDE资格 |
| [登录侧采证工具有界准备](runtime-login-observer-readiness-003.json) | 17项synthetic/local mock CLI、源/nonce/自有job/跨host系统文件边界及原子发布检查通过；不改APP或SDK002 | 已完成真实登录/计算握手、实际native或PDE成功 |
| [最终runtime审计软件准备](final-runtime-audit-readiness-001.json) | strict合同、12行材料化与transient前置检查独立通过；观察模式不产生ratio，缺最终证书仍拒绝 | 最终大证书、实际12行或P128/P256扩展性已完成 |
| [P128完整几何准入](stream-cache-p128-2186080-admitted.json) | 2186080的reader复用、完整canonical/两pair逐byte/admission、bootstrap/native及独立358份proof闭合 | 主程序构造、free DOF、PDE或孤立buffer提速 |
| [P256两节点预备审阅](stream-reader-p256-002-prepared.json) / [唯一提交](stream-reader-p256-002-submission.json) | 895/C6与B61、新NEON profile、有限12600/13200s预算，root提交2186458 | 已完成P256 reader、三pair/联合准入或PDE |
| [实际P128容量预备](large-p128-capacity-preparation-001.json) / [首次失败](large-p128-capacity-failed-2186437.json) | 真实prepare/preview；2186437原probe通过但controller复核缺resolved_path，完整失败归档及fresh finalize false | 已启动main mesh、实际DOF/HWM、构造或PDE成功 |
| [SDK003预备](runtime-probe-sdk003-preparation-001.json) / [strict005失败](runtime-probe-sdk003-strict005-failed-independent-001.json) | 原native省略冗余affResource字段导致旧严格路径拒绝，原90s等待和原件保留 | 诊断可覆盖原失败或可放宽已知资源矛盾 |
| [外部native审计准备](external-native-audit-sdk003-readiness-001.json) / [SDK004实际006独立审计](runtime-probe-sdk004-actual006-independent-001.json) | 源版本明确选合同，006小握手/native独占/预声明CPU/七库与nonce/source闭合；kernel unknown保留 | 大run同allocation main CPU覆盖、PDE或扩展性 |
| [容量封装修复冷回放](capacity-election-fingerprint-repair-readiness-001.json) / [SDK002 root资格](capacity-sdk002-root-qualification.json) | 仅一行使用冻结SDK完整election身份；原004/128共22项真实metadata反例和90项有界检查通过；首次测试路径错误另存 | 旧2186437改认成功、新main已执行、free DOF或PDE |
| [P128第二次容量预备](large-p128-capacity-preparation-002.json) | 新31ef控制器、78小输入/9源、public/native精确预览及同3600/4800/5400s预算通过；root已提交2186480，终态另验 | 已测主构造、DOF/HWM、线性或TS成功 |
| [正式solver入口软件准备](final-solver-controller-readiness-001.json) | prepare/run/finalize已合并，真实共同证书/同P容量/SDK004与原线性前置强制检查；root独立54项及30项计划控制通过 | 已成功实际prepare、native提交、大求解或扩展性 |
| [P256 reader阶段独立闭合](stream-reader-p256-2186458-closed-stage.json) | 2186458双节点256rank reader896.022s通过，完整R/37M正tet及输入前后/库/绑核；1036小原件逐SHA核验 | 尚在运行的native作业整体成功、完整canonical/三pair/联合准入或PDE |
| [P128主构造完整容量](large-p128-capacity-success-2186480.json) / [阶段CSV](large-p128-capacity-success-2186480.csv) | 2186480原生SUCCEEDED；37,563,960tet/23,151,328freeDOF，ready821.587s、maxrankHWM1,310,859,264B；全部原证据及fresh finalize闭合，root逐byte复现f102最终证明 | PC/矩阵/线性/TS成功、求解内存上界或P128/P256扩展性 |
| [小P4严格链路预备与失败](small-runtime-pilot-preparation-002.json) / [完整原件总结](small-runtime-pilot-2186592-summary.json) / [root实际联合复核](small-runtime-pilot-root-audit-2186592.json) | 2186592的SDK004 strict探针、login observer、公共E3 validation/RAS/linear、main CPU覆盖、closure2、原生SUCCEEDED与最终审计全通过；134原件及root独立numeric/runtime/native重核 | 大共同证书、P128/P256正式PDE或扩展比 |
| [正式入口SDK发布](final-solver-sdk001-publication.json) / [未来runtime合同暂存](final-runtime-contract-staging-001.json) | 同9ab代码347份精确快照，SZ25/54/30/22检查通过；只声明各未来job必须独立证明的合同 | 已生成最终declaration/共同manifest/正式plan、已观测未来job或已执行大solver |
| [首轮PDE静态预算](first-linear-resource-budget-review-001.json) / [root条件预算](first-linear-resource-root-review-001.json) | 实测mesh锚点、Vec/AIJ/WK/RAP/ILU/MUMPS源码与有限7200/8400/9600s首轮上限；同P容量和实际共同输入仍强制 | 3GiB已证明足够、实际矩阵/因子/大线性成功或已批准三步执行 |
| [P128/P256共同几何完整准入](stream-cache-union-2186458-admitted.json) / [原样暂存](common-final-admission-staging-001.json) | 2186458原生/boot/4stage/独立1836原件全闭合，新[128,256]证书2d76；3pair完整6R读取，无旧失败回填 | P256主程序构造、任何大PDE或并行提速 |
| [共同输入与24行材料化](common-final-input-materialization-001.json) / [冻结声明](../../frozen/20261120/large-final-declaration-001.json) / [原始审计计划](../../frozen/20261120/large-final-audit-plan-001.json) | 同byte缓存/BC、原物理配置、独立不可变输入绑定，所有未来/失败行保留 | 材料化即solver成功、per-P容量可互代或可修改已绑定声明 |
| [首波正式线性提交](first-formal-linear-submissions-001.json) | RAS2187146/CL2187172实际运行；hand2187175因多窗口证据consumer表示门槛在main前FAILED且完整保留 | hand PDE不收敛、原失败可补认、ready可作线性成功 |

| [P256实际预备](large-p256-capacity-preparation-001.json) / [完整构造容量](large-p256-capacity-success-2187120.json) / [跨P核对](large-p128-p256-capacity-consistency-001.json) | 2187120原生SUCCEEDED，37,563,960tet/23,151,328freeDOF与P128一致，ready1287.127s、maxrankHWM1,151,287,296B；23项跨P检查及914原件闭合 | 矩阵/PC/KSP/TS成功、构造时间比即扩展性 |
| [原hand失败与多窗口修复](hand-2187175-runtime-window-failure.json) / [SDK002发布](final-solver-sdk002-publication.json) | 原hand001主程序前失败永久保留；新consumer逐条查所有窗口，22双侧正反控制、原件冷重放及六组SZ检查通过 | 旧job重标成功、hand PDE已执行或放宽物理/CPU合同 |
| [ROOT独立归档与容量复核](root-closed-archive-and-capacity-review-002.json) / [实际P128预备](formal-p128-first-linear-preparations.json) | 1836几何+914容量+343失败原件全部逐SHA复核，P256 fresh finalize逐byte复现16f1 | 原失败可覆盖、大求解或性能资格 |


| [hand004实际预备](hand004-actual-preparation.json) / [SDK002四实际提交](formal-sdk002-actual-submissions-wave-001.json) | 新hand004与三P256001均曾唯一提交/observer通过；原准备外围status拼写失败单列，未重跑prepare | 运行采证通过即PDE成功或原hand001被覆盖 |
| [P256实际预备](formal-p256-first-linear-preparations-001.json) / [三次主程序前失败](formal-p256-first-linear-premain-failed-001.json) / [CSV](formal-p256-first-linear-premain-failed-001.csv) | 三SDK002作业原生FAILED，producer256/2host通过但compressed host表示被消费者拒绝；1757原件+23共享source闭包完整留档，原finalfalse | P256 PDE失败、构造失败或可用冷回放把原job改成功 |
| [压缩主机摘要修复](native-host-summary-consumer-readiness-001.json) / [SDK003发布](final-solver-sdk003-publication.json) | 47控制、三原探针全部rank/window/native/外握手冷重放、小P4完整回归及七组SZ发布检查通过；全部原矛盾检查保留 | 新正式P256已执行或通过、已知host矛盾可忽略 |
| [hand004新计划](hand004-actual-plan-revision-receipt.json) / [P256004新计划](p256004-actual-plan-revision-receipt.json) / [冻结28行](../../frozen/20261120/large-final-audit-plan-p256004-001.json) | 原24→25→28逐结构追加，旧失败与002/003计时编号均保留；各004实际严格达标后才能作对应后续基线 | 计划/软件发布本身授予PDE或扩展性结论 |
| [实际装配可观测性](large-ijacobian-observability-source36d.json) / [PETSc48 AIJ机制](petsc48-aij-allocation-source-audit.json) | 原源/实际ELF只读研究与有界公式；待实测区分FEM/RC插入/assembly，不能由静默归因 | 已测扩容次数、已证明当前瓶颈或已部署图优化 |

| [SDK003三个实际新提交](formal-sdk003-actual-submissions-wave-001.json) / [实际prepare](formal-p256-first-linear-preparations-004.json) | RAS2187815/hand2187828已越过旧拒绝并开始public main；CL2187849原生额度20618排队，ROOT首300秒等待失败保留，同job第二900秒登录等待另记 | 全部observer已过、排队等于PDE失败或新submit重试 |
| [hand004实测transfer](hand004-transfer-statistics-snapshot.json) / [统计语义与Steiner对照](../../../../doc/ddconf-transfer-statistics-semantics.md) | 实测coarse71611 DOF、owner顶点snap约27.19%、E零代数行362970；独立区分搜索/容差/几何/粗边界约束，计时保持嵌套口径 | snap等于域外比例、queries等于唯一点数、零行等于细essential行或已预测KSP优劣 |

几何准入、FEM 构造、冻结线性收敛和三步积分分别验收。

新增闭合结果见[37M当前结果及限制](../../../../doc/ddconf-large-current-results.md)：

- [P128 RAS600次不收敛](linear-p128-ras-001-terminal.json)与[ROOT原PETSc事件观察](root-linear-p128-ras-001-events.json)；[CL128装配期限失败](cl128-linear-deadline-2187172.json)。
- [P256 hand15次严格通过/RAS600次失败](formal-p256-ras-hand004-linear-results.json)、[ROOT独立达标复核](root-linear-p256-hand-004-accepted.json)及[2255原件逐SHA](root-p256004-closed-archives-check.json)。没有成功RAS速度比分母。
- [CL004采证衔接失败](formal-p256-centerline004-orchestration-failed-2187849.json)、[append-only29计划](centerline005-final-audit-plan.json)、[ROOT独立计划核对](centerline005-root-independent-plan-check.json)和[005实际broker握手](centerline005-actual-pre-submit-broker.json)。原失败保持。
- [独立broker SDK发布](runtime-queue-broker-sdk001-publication.json)及[SZ有界控制](runtime-queue-broker-sdk001-linux-tests.json)；软件控制和握手不等于PDE通过。
- [新P4仪表on/off闭合](ijacobian-stage-p4-2188084-closed.json)与[ROOT完整CSR/数值/四真残差](root-ijacobian-stage-p4-2188084-independent.json)。source07保持独立，无37M瓶颈/优化结论。
- [TS3实际准备](p256-hand-transient-actual-preparation.json)、[strict线性前置](p256-hand-transient-linear-prerequisite.json)、[ROOT有限预算](first-transient-resource-root-review-001.json)及[实际broker启动链](hand256-ts3-actual-pre-submit-broker.json)。积分结果仍待验收。
- [中心线005完整线性达标](formal-p256-centerline005-linear-result.json)、[ROOT独立重算](root-linear-p256-centerline-005-accepted.json)与[3293份小归档逐SHA核验](root-centerline005-closed-archives-check.json)：原容差48次，单次完整KSPSolve178.979s；不是重复计时或扩展性结论。
- [hand128原装配期限终态](hand128-linear-deadline-2187523.json)：原7200s child到期，没有linear/trueR，原finalize=false保留。
- [RC generic原拒绝](rc-graph-lifecycle-2188562-failed.json)、[独立状态诊断](rc-graph-state-2188693-diagnostic.json)及[公开缓存API源审计](rc-public-pc-pattern-lifecycle-source-audit.json)：诊断实际2→2，原FAILED保留；P2/P4和生产资格未通过。
- [ROOT独立大hand三步验收](root-transient-p256-hand-001-accepted.json)：2188282原native/SDK003通过，3accepted/0rejected/.003，14原真残差及4SNES/累计计数闭合；不替代P128、中心线三步或扩展性。新增[中心线三步资源预审](centerline-first-transient-resource-root-review-001.json)尚未授予实际执行成功。
大文件顺序与资源见 `doc/ddconf-streaming-execution-plan.md`；所有正式数据需实际重跑。
修复后大例声明见 [新cohort首轮计划](../../plans/large-stabmetric-v1-first-pass.json)。
旧551计划保留held；新计划中的未执行行不代表提交或成功。共同准入、manifest与P128/P256主构造free DOF已实测，求解逐层另验。
新主程序容量的有限预算和未知峰值见 [f623容量预审](../../../../doc/ddconf-f623-main-capacity-review.md)。
共同输入冻结、24行材料化与每个P的实际启动顺序见 [执行手册](../../../../doc/ddconf-common-solver-runbook.md)。
原P256 [接线草稿](../../plans/main-capacity-p256-001.draft.json) 仍原样保留；实际新预备、2187120构造闭环与跨P DOF核对已另存上表证据。
