# ns-exo 正式实验实施清单

本清单与 `ddconf-research-plan.md` 配套。每项完成时追加新的运行路径、提交、验收及限制；历史 work* 结果不填入本表。

[大会报告 PowerPoint](ddconf-nonnested-coarse-spaces.pptx) · [研究结果与原件](ddconf-large-current-results.md)

## 集成与平台

- [x] 统一清单与 CLI 支持列出、预检、命令预览、执行和汇总（独立入口检查通过）。
- [x] 清单拒绝 work* 可执行文件、缺失输入及覆盖已有运行。
- [x] 入口要求二进制、源码、输入闭包、实际加载 PETSc 与有效参数证据；仍须用正式新运行逐项验收。
- [x] 平台配置不强制覆盖另一平台的 MPI 环境。
- [x] szcs 单节点与跨节点新数值检查记录实际逐 rank 独立绑核。
- [x] szcs 至少两节点探针验证主机分布、rank 数和无重复核心（2180192，完整 PMIx 链；资源探针）。
- [x] Dawn Slurm 完整两 rank collective / 绑核 / collector 通过（23277235）。
- [x] 公共入口、平台、数值和后续支撑/网格工具分支已审查合并；开发与入口 smoke 通过。

## E0 正确性

- [x] 检查当前 FEM、边界、出口与 Jacobian；移除不成立的精确压力 nullspace hint，三模型前后回归通过。
- [x] 制造解具有独立参考值，含非零压力梯度。
- [x] n=3/5、1/2/4 进程新开发验证通过，owned-cell L2 阶约 2.927。
- [x] 对 37M 患者手工三维 P128/P256、一维中心线 P256 的各三个接受时间步，复核四入口与 56 出口的总流量。2,912 个入口三角面的 P1 积分与原日志逐口求和给出的九个收支差均在六位有效数字的舍入区间内，最大相对偏差上界为 2.963×10⁻⁶。[四入口的独立积分与原件](../experiments/ddconf/evidence/20261120/patient-inlet-2193320-closed.json) [九项逐步收支](../experiments/ddconf/evidence/20261120/baseline-patient-flow-balance-nine-endpoints.json)
- [x] 在大患者 P256 三步解上，逐一配对 56 个出口的流量和压力。两种粗方法共 336 项离散 RC 方程按原参数和输出精度复算通过。[逐口记录及两种方法的差异](../experiments/ddconf/evidence/20261120/baseline-p256-poststep-56-outlets.json)
- [x] 稳态 MMS 方向导数及生产冻结系统三出口分支检查通过；不等同于独立 RC ODE 时间精度验证。
- [x] szcs 正式稳态 MMS 2180714 与压力辅助回归 2180783 完成；Dawn 23277751/55 也通过，物理坐标/分量比对最大差 2.22e-15。

## E1 构造

- [x] Y30、Y65 的重新生成实验已固定带标记三角表面、厘米坐标、中心线、内点数和边约束。[12 组构造与质量数据](../experiments/ddconf/evidence/20261120/e6-vpe-2192519-complete-matrix.json)
- [x] 对患者正式求解所用手工三维网格，核实 3,773 个中心线点与所有内部网格点一一对应，3,772 条图段全部直接出现在四面体边集中。[完整映射和双重邻接复核](../experiments/ddconf/evidence/20261120/patient-3d-centerline-embedding.json)
- [x] 在同一患者粗网格上按 P1 基函数和实际边界约束分解 71,611 个自由度。3,916 个自由速度节点中有 3,773 个在中心线上。与中心线相邻的四面体占粗域体积 98.82%。[单元分类与体积复核](../experiments/ddconf/evidence/20261120/patient-3d-coarse-velocity-support.json)
- [ ] 完整患者重新生成时，固定简化后的带标记表面及各分支的布点配额。当前患者求解使用冻结的手工三维粗网格。
- [x] 构造 pilot 普通内部点/中心线点/同点约束边可单独控制，加入必须缺边的负对照。
- [x] pilot 保存实际点集、四面体、边约束保留与单元质量。
- [x] pilot 生成 Exodus 边界标签并验证表面 facet/marker；公共入口 E1 smoke 输入闭包通过。
- [x] 合并后公共入口正式 E1 2180715 通过，包含必须缺边的负对照；患者构造消融仍待做。
- [x] Dawn 正式构造回归 23277756 通过。
- [x] 已记录 Y 形小网格的离线生成时间以及患者粗网格在线建立传递与粗层设置的时间。[构造原件](../experiments/ddconf/evidence/20261120/e6-vpe-2192519-complete-matrix.json) [P256 在线建层窗口](../experiments/ddconf/evidence/20261120/p256-coarse-setup-windows.json)
- [ ] 在重新生成的同一患者粗网格上配对报告离线与在线成本。

## E2 传递

- [x] 在 Y30 上由真实粗压力自由度给出非嵌套反例。一条完全位于单个细四面体内的线段上，端点预测与粗压力中点相差 0.00539125。三个并行布局的原始传递矩阵都包含该粗压力列。[几何与 FE 逐项复核](../experiments/ddconf/evidence/20261120/e6-y30-k32-nonnested-fine-cell.json)
- [x] 在患者 718.399 万个细顶点上独立判断全局粗单元包含关系。2191760 在三个重心容差下分别得到 1,953,280、1,953,263、1,951,965 个域外点，65 点精确算术复核包含稀有类别的全部 17 个点。[全量结果](../experiments/ddconf/evidence/20261120/global-containment-2191760-closed-result.json) [精确复核](../experiments/ddconf/evidence/20261120/global-containment-2191760-stratified-exact.json)
- [x] 2192018 完成全部细顶点的 SideSet 并集、未标记顶点与 P1 节点体积权重核查。10⁻⁸ 容差下，94.49% 的域外顶点带边界标签，域外节点权重占全域 8.06%。[原件和完整离线复核](../experiments/ddconf/evidence/20261120/containment-postprocess-2192018-closed-result.json)
- [ ] 按原始顶点编号匹配 PETSc 实际投影、零行及全局粗域分类。

- [x] 非嵌套 P1/TET4 矩阵常数/仿射与原始点支撑独立检查。
- [x] 区分本地 owned/halo 支撑、远程精确补回、真正投影和代数空行；保留旧错误路径的负对照。
- [x] 1/2/4 进程固定 coarse 非仿射模式逐坐标一致，差小于 4.72e-16。
- [x] 两节点新开发验证完成（2180549）；正式公共入口 2180718/2180719/2180720 在 1/2/4 rank 通过，独立 CSR 审计通过。
- [x] Dawn 正式 E2 23277752 及两种 BC variant 的独立 CSR 重算通过。

## 基础与大规模推进

- [x] E3 小案例首轮 v3 pilot：y30/y65 五方法全新运行，真残差通过；尚未建立计时优势。
- [x] E3 中等患者首轮 v3 pilot：P16 四方法完成；RAS 600 次未达标，手工/中心线/ParMMG 通过。
- [x] E3 post-wrap 小例统一新 cohort：2181690，30/30 正式验收，十组各三次、已知 actual runtime，独立 source/input/ldd/真残差复核通过。
- [x] Y30 的串行 MMG 与两种 ParMMG 分区共九项完成逐面复核。关闭末轮负载均衡时，一轮保留了全部原分区面，三轮后保留数为零。另三项因缺少物理边界标签被拒绝。[九项记录与原件](ddconf-parmmg-interface-audit.md)
- [ ] E3 post-wrap 中等患者与同 sweep 预算对照。
- [ ] E3 中等患者：重新生成时间轨迹，验收完整时间积分。
- [ ] E3 Fine1：使用合并后修正版本生成新状态。
- [x] E5 在深圳使用 P128 和 P256 完成 3,756 万四面体的同方法强扩展对照。两种粗空间均达标，各次计时与并行布局分别记录。[逐次测量](ddconf-large-current-results.md#从正式原件生成扩展表)
- [ ] 为同一患者补充低并行度 P32/P64 的资源与内存准入。
- [ ] P512 多节点扩展。
- [ ] E5 szcs 1024/2048 多节点扩展。
- [x] 37M 大网格在 P128/P256 的主程序构造均实测 23,151,328 个自由度。已核四入口场、56 个出口，并保留各阶段内存峰值。[大网格结果](ddconf-large-current-results.md)
- [x] 新大输入生成作业 2180821 给出 7,183,990 点、37,563,960 个正 TET4 和四入口覆盖。
- [x] 大输入 P128 构造试验 2181350 完成原时限观察并保留超时；actual free DOF 仍 null，不作 PDE 成功。
- [x] 大输入完整 HDF5 拓扑及标签与 Exodus 比对通过。联合证书覆盖 P128/P256，两个并行度均完成带原 Exodus 边界数据的实际导入。[输入与容量证据](../experiments/ddconf/evidence/20261120/large-p128-p256-capacity-consistency-001.json)
- [x] HDF5/BC 双输入小例验证：2182312，1 rank 写、1/2/4 rank 读、全部 labels/BC/4432 DOF/物理 J 与 RHS/真残差通过；不代替大文件准入。
- [x] 大文件 streaming-exhaustive-v1：独立 raw oracle、同次转换 prewrite、P128/P256穷尽重载和联合新证书全部闭合（2183395/2186080/2186458）；不代替主程序或PDE。
- [x] 新 streaming 原/缓存 1/2/4 小例完整验收：2182987；快速格式校验与显式 EVP 版本重新完整验收：2183332。5 类负对照、原 BC/J/RHS/真残差门槛不变。
- [x] 快速格式 old/new 独立差分、SHA FIPS/分块/复制/非破坏终结、实际 libcrypto 内容和运行路径身份检查通过。
- [x] v8 2183085 慢分区的人工替换取消完整留证；v9 2183395 已冻结新代码并启动。这里只勾选操作与留证，不勾选大文件验收。
- [x] 小 Y30 缓存 exact-layout 2183444/2183445：实际单节点 P128/双节点 P256、统一 tcp,sm,self、完整 stream/外排/全字节对照通过；只证明小输入功能。
- [x] 小例复用 [128,256] reader 的新联合 admission 与公共入口选择通过；无 proof 的 P512 拒绝。不代替大缓存对应 P 的重新验收。
- [x] v9 37M 独立 raw oracle 完整通过：2183395，64 桶全部 E/I/L/几何与输入前后身份验收，canonical 82,552,396,960 B；这不勾选缓存、FEM 或 PDE。
- [x] v9 同次 PETSc indexed load/prewrite/HDF5 转换阶段通过：2183395，单次 source DM load，缓存 5,650,099,066 B 已发布；全量 raw/prewrite baseline 和 P-specific reader 仍须另验。
- [x] 原 controlled 小 Y30 真实三步：2183685，RAS/3D hand/1D centerline × Exodus/cache 共六组，全部原 SNES/KSP/TS 门槛及累计计数通过。末范数及布局差异仅诊断；紧容差诊断另存。
- [x] 独立 `diagnostic_tight_ts` 小诊断2183754：两种输入均真实三步通过，保留原分区，仅联合收紧四个容差；标量差显著下降，但不宣称完整场相等、不更改正式profile。前两次pre-MPI启动失败2183737/2183739单独完整保留。
- [x] v9 完整 raw/prewrite/HDF5 与 baseline 通过：2183395原生成功，总11052.090s；外排序2713.099s、完整逐字节baseline478.759s/R82,552,396,960 B。仍不是P-specific reader或PDE准入。
- [x] 修复稳定化G的volume身份歧义/跨DM缓存/线扫，逐cell P0 auxiliary保留原G/tau公式；真实helper2185501的P1/P2/P4与空rank/ghost全部通过。首次2185461 P4超时与两个fatal负例完整留证。
- [x] 新f623数值cohort生产Jacobian、BC/入口、Exodus/cache物理J/RHS及own/cross原真残差全部通过：004/2185813及独立CSR复核；前三次失败保持原样，固定NEON profile闭合。不代替同硬件或大PDE资格。
- [x] 新f623数值cohort六组原controlled真实三步独立审计闭合：2185581，APP4c/solver923/lib48，24次SNES与48次外层KSP原门槛全部通过；hand1291投影保留，不沿用旧551稳定化数据作为此项。
- [x] P128新reader003的load/emit闭合：2185618实际128独立CPU/TCP、全部37,563,960tet、82,552,396,960B；该项不勾选外排序/准入或主程序构造。001hook失败、002人工取消完整保留。
- [x] 修复后独立12行首轮声明已写入large-stabmetric-v1-first-pass.json，旧551计划继续held；新consumer完整重跑、P-specific准入与实际资源仍是前置门槛。
- [x] 64KiB writer完整小资格C6/2185842：11真实MPI、5原生坏数据拒绝、新raw/全部current-validator规范流/BC/J-RHS/四真残差通过，独立逐字节回放；无大I/O提速结论。
- [x] closed reader串行恢复入口已合入：10项有界检查、真实P128只读plan和895借旧gate拒绝通过；新serial2186080的完整准入见后续独立验收。
- [x] 原2185618完整终态与214个partial文件保留：MPI reader通过，后续sort在原4500s阶段上限超时；不是native总时限、invalid mesh或PDE失败。新2186080是独立尝试，不能回写原失败。
- [x] 独立CPU/每host库观测SDK已实现，48项Linux有界检查与真实只读plans通过；实际2186117仅新资源观测试验，不是PDE或同型性能通过。
- [x] 首次实际CPU探针2186117的18份原件独立核SHA并归档；LOCAL变量缺失导致worker启动拒绝，CPU/库未观测，cpuset EACCES为unknown。原SDK001与失败均不改。
- [x] SDK002实际小CPU/每host七库观察004/2186251原生成功并独立回放：38份377536B原件、4个完整实际CPU class与唯一真实当选PID、七库身份通过；kernel unknown/isolationfalse/performancefalse保持。
- [x] native采证前置失败2186228与bootstrap2186237分别保全；计算镜像没有djob，均无worker/PDE，不改系统或复制CLI配置。
- [x] 登录侧只读observer入口与原子不覆盖/nonce/跨host边界的17项有界检查合入；实际握手失败与后续SDK004成功分别留证。
- [x] 最终runtime/12行材料化/三步前置审计分支已合入，root独立45+29项及后续46项/实际004重放通过；最终大证书、manifest及逐run证据仍待实测。
- [x] P256 基线三维手工与一维中心线的冻结、三步共四项正式求解，均通过同一分配内逐进程实际 CPU 类别与每节点库身份验收。新增作业逐次验证。[正式求解与验收](ddconf-large-current-results.md)
- [x] P128 大缓存完整几何准入：2186080原生、bootstrap、controller、两组全量逐byte比较和全部admission检查闭合；排序3771.271s、比较1049.606s，独立358份proof/9份bootstrap身份核验。原2185618失败不回写，不作独立buffer提速结论。
- [x] SDK003 strict005/2186342前置失败完整保全；新SDK004 strict006/2186385真实小握手、预声明CPU类别、native独占与七库闭合，kernel仍unknown。没有main CPU覆盖或大PDE结论。
- [x] P128容量尝试2186437失败完整保留：128rank探针通过，controller复核缺resolved_path退出，尚未启动main；fresh finalize仍false，无DOF。
- [x] P256新reader002/2186458已按2×128独占和有限12600/13200s预算唯一提交；本项只记录提交，联合准入另验。
- [x] 正式P128/P256 solver薄入口77f8bf7已审查合入：root独立54项协议/拒绝及30项计划控制通过；同P容量/共同证书/SDK004与实际线性前置缺失均不得执行。尚无真实大prepare或solver成功。
- [x] 新小P4端到端严格链路2186592通过：同allocation SDK004 strict→唯一login observer→public E3/validation/RAS/linear→main CPU/closure2→原生终态与候选/最终审计；root独立联合审计通过。所有发布/prepare前置失败保留，不代替大共同证书或formal PDE。
- [x] 同一大缓存P128独立APP主mesh完整通过：2186480，23,151,328freeDOF/37,563,960tet、ready821.587s、maxrankHWM1,310,859,264B；全部public/audit/controller/native/finalize闭合，root独立复现同SHA最终证明并核477原件。无PC/矩阵/PDE/perf结论。
- [x] 同一大缓存P256 reader与实际[128,256]联合准入完整通过：2186458原生/boot/4stage/独立1836原件，sort3849.594s、完整3pair比较1706.277s、admit25.161s，证书2d76原样暂存；共同manifest2560与24行不可变plan118a已材料化。不代替P256主构造/PDE。
- [x] 同一大缓存P256独立APP主mesh完整通过：2187120，37,563,960tet/23,151,328freeDOF与P128一致，ready1287.127s、maxrankHWM1,151,287,296B；914原件、23跨P检查及ROOT逐byte final复现闭合。无矩阵/PC/KSP/TS成功。
- [x] hand001启动前多窗口表示拒绝完整归档；新consumer检查每份窗口，22双侧控制与原失败冷重放通过，SDK002六组软件检查和真实小P4完整冷回归通过。原FAILED不重标。
- [x] 新25行协议重试计划已冻结：原24行与所有原字段不变，只追加hand004；ROOT已唯一提交2187523、observer通过。尚无该新行PDE成功，002/003计时重复编号未占用。
- [x] 基线 P128 和 P256 在同一细系统上分别完成 RAS、手工三维与一维中心线的冻结求解测量。手工两种布局均为 15 次迭代，中心线均为 48 次，RAS 均在 600 次后超过原真残差目标。[同方法跨布局比较](../experiments/ddconf/evidence/20261120/baseline-p128-p256-scaling-after-2191053.json)
- [x] 原P128 RAS2187146的600次不收敛完整保留，527小原件ROOT逐SHA复核；真实残差0.02279未达4.06e-5，不作成功速度比分母。
- [x] 原P128 CL2187172首轮装配7200s child超时已观察闭合；0linear记录，原SDK001 finalize=false，不评收敛或延长原attempt。
- [x] 原P256 CL0042187849的外部采证等待到期、0worker/0main与晚到FAILED采样完整归档；独立预提交broker控制通过，新005仍须实际READY/唯一submit/严格验收。
- [x] 隔离新source07的小P4装配诊断开关对照2188084原生成功，J/RHS/step数值与原真残差通过；不合并原APP4c cohort、不宣称大规模装配优化。
- [x] 预分配版本的小规模 CSR 数值、真残差和三步瞬态已复核；同布局 37M 首次装配在 P128 RAS 和一维中心线上均已测量。[小规模和大规模证据](ddconf-large-current-results.md#rc-结构预分配候选)
- [x] P128 手工三维（2190649）和一维中心线（2191053）的正式冻结求解通过，原超时保留。[手工原件](../experiments/ddconf/evidence/20261120/agent-platform-baseline-p128-hand005-accepted.json) [中心线原件](../experiments/ddconf/evidence/20261120/formal-linear-p128-centerline004-2191053.json)
- [ ] P128 两种粗空间的三步积分各自验收，并与已达标的 P256 同方法配对。
- [x] P256 hand004/2187828首次大规模冻结线性strict完整通过：15次、原真残差3.99084e-5≤4.05885e-5、canonical/runtime/native闭合；不代表P128、重复计时或TS3。
- [x] P256 1D中心线005/2188216冻结线性strict完整通过：48次、原真残差3.74103e-5≤4.05885e-5；原SDK003一次finalize和ROOT独立重算通过。包含新中心线的3293小原件/源码逐SHA复核，不代表重复计时、P128扩展比或TS。
- [x] 原P128 hand004/2187523在首轮IJacobian达到7200s原child期限，完整失败与原finalize=false保留；没有linear/trueR，不评粗空间收敛。
- [x] RC generic2188562首个图回调拒绝及独立2188693状态诊断完整归档；实际2→2没有跨Mat递增保证。两者原native/controller均FAILED，P2/P4未执行，不勾选候选资格。
- [x] 首个大hand P256 TS3完成实际同P线性前置、有限资源评审与broker预提交READY，唯一提交2188282；本项仅启动链，不勾选三步成功。
- [x] 首个大hand P256 TS3/2188282完整通过：原生06:07:55Z SUCCEEDED0/0，原SDK003一次finalize、strict runtime与ROOT独立原数值重算闭合；3accepted/0rejected/t=.003，14次KSP原真残差、4SNES正常收敛、14Newton/137KSPits。只此P256/hand/三步，P128与其它方法另验。
- [x] 首个大中心线P256 TS3/2189132实际prepare、ROOT独立审阅、broker预提交READY与唯一submit闭合，SDK004一次observer通过；本项仅启动链，完整积分仍待原终态验收。
- [x] 基线手工三维在一、两节点各完成同一三步 BDF2 轨迹，均为 3 步接受、0 步拒绝，P128/P256 分别用 135/137 次 Krylov 迭代。完整 TSSolve 耗时比为 2.94，各布局各一次。[逐次验收及配对](ddconf-large-current-results.md#从输入到求解)
- [x] P256 一维中心线作业 2189132 随后完成三步 BDF2，3 步接受、0 步拒绝，4 次 SNES、14 次 Newton、14 次 KSP，累计 387 次 KSP 迭代。完整 TSSolve 为 4062.122 s。[原终态及独立验收](../experiments/ddconf/evidence/20261120/root-transient-p256-centerline-001-accepted.json)
- [x] 新generic2189024部分修改后PETSc73失败与2189313的P1通过/P2参考因子刷新拒绝全部留证；P4未执行，不认候选资格。下一source需匹配参考提取策略及实测子矩阵状态。
- [x] shared与coarse图通知明确收窄至单个去重ASM/default或alias post；多独立ASM/distinct post在矩阵替换前拒绝。此为源码边界，不等于新generic或coarse-cache实际通过。
- [x] 新matched-reference generic2189764原native SUCCEEDED0/0，实际P1/P2/P4全部通过；ROOT独立精确checker重放、1070原件SHA及真实JSON终态闭合，generic-only准入已发布。不代替生产pair、coarse API、六TS或大PDE。
- [x] 合并v4的24个数值源、独立fresh FEM build、lib/profile及startup源协议已核；50项六TS入口有界控制通过，RC注册仍pending实际pair。构建与软件检查不勾选真实PDE。
- [x] 新候选 v4 小生产矩阵开关对照 2190280 及六组三步 2190606 通过。六组共 48 次 KSP 真残差按原阈值重算通过。[开关对照](../experiments/ddconf/evidence/20261120/root-rc-production-pair-v4-2190280-independent.json)、[六组逐次验收](../experiments/ddconf/evidence/20261120/root-rc-six-ts-v4-2190606-independent.json)
- [x] 2190956 在 P1/P2/P4 上验证已有 Galerkin 乘积的两次图增长、重建和后续数值复用。记录了 182 个真残差，并保留前三次小作业各自的失败和原始输出。[数值记录及失败目录](ddconf-coarse-cache-actual-result.md)
- [x] 37M 手工非嵌套传递的三份原日志已复核。P128、P256 细层插值零行数相差 6 行，P256 冻结及三步作业得到相同零行数。[跨布局比较](../experiments/ddconf/evidence/20261120/hand-transfer-p128-p256-original-logs.json)
- [x] 只增加构造仪表的代码分支已合入；2181778 单节点四 rank validation 验收 8 阶段、同 cells/DOF/layout/输入。
- [x] 原 Fine1 P128 的 BC 广播传输失败独立留证；不得记为算法收敛或扩展性失败。
- [ ] 重复计时、阶段分解、扩展效率与失败结果均已保留。

### 结构预分配候选的大算例

- [x] P128 在新装载器记录下完成 37,563,960 四面体的主程序构造。2191708 的 496 份原件已归档。[终态和分阶段耗时](../experiments/ddconf/evidence/20261120/rc-v4-capacity-p128-2191708-accepted.json)
- [x] P256 完整构造验收。2192059 用时 1591.561 s 到达 ready，两台节点共 256 个进程，929 份原件已归档。此前 2191715 的公共入口记录解析失败。[成功重跑](../experiments/ddconf/evidence/20261120/rc-v4-capacity-p256-2192059-accepted.json) [此前的失败](../experiments/ddconf/evidence/20261120/rc-v4-capacity-p256-2191715-public-collection-failure.json)
- [x] 归档候选 P128 两次求解前的失败。2191858、2191876 的原始硬件记录和正式退出码均已保留。[归档与原因](../experiments/ddconf/evidence/20261120/rc-v4-formal-p128-2191858-2191876-pre-solve-failures.json)
- [x] 候选 P128 一维中心线在 2192106 完成 48 次 GMRES 并通过。RAS 在 2192062 完成 600 次且超过目标。相同方法分别与基线配对核查装配与求解。[一维中心线的两版比较](../experiments/ddconf/evidence/20261120/rc-v4-p128-centerline-2191053-2192106-assembly-comparison.json) [RAS 的两版比较](../experiments/ddconf/evidence/20261120/rc-v4-p128-ras-2192062-assembly-comparison.json)
- [x] 候选 P128 手工三维在 2192633 完成 15 次 GMRES，原始真残差和运行时证据均通过。与基线的配对包括物理输入、粗网格、PETSc 配置和首次装配窗口。[两版手工三维比较](../experiments/ddconf/evidence/20261120/rc-v4-p128-hand-2190649-2192633-assembly-comparison.json)
- [x] 候选 P256 的手工三维与物理一维中心线分别用 15 和 48 次 GMRES 达到原始真残差目标，两个布局和粗空间均已有正式 PDE 结果。[P256 手工三维](../experiments/ddconf/evidence/20261120/rc-v4-linear-p256-hand-2192385-accepted.json) [P256 一维中心线](../experiments/ddconf/evidence/20261120/rc-v4-linear-p256-centerline-2192384-accepted.json)
- [x] 候选 P128、P256 的三种冻结方法均已逐项核查真残差。手工三维和一维中心线分别用 15 和 48 次达到目标。单层 RAS 在两个布局均达到 600 次迭代上限。P256 的 1,066 份失败原件已归档。[P256 失败记录](../experiments/ddconf/evidence/20261120/rc-v4-p256-ras-2192632-600-iteration-failure.json) [两种布局的六对装配实验](ddconf-large-current-results.md#两种并行布局上的装配成本与收敛)
- [x] 两个版本的手工三维均已有三次 P128 冻结求解，六次都在 15 次 GMRES 后达标。P256 的合格重复计时按同一采样窗口独立汇总。[基线](../experiments/ddconf/evidence/20261120/baseline-closed-plans-after-2192433.json) [预分配版](../experiments/ddconf/evidence/20261120/rc-v4-closed-plans-after-2192669.json)
- [x] 预分配版 P128 一维中心线完成三步积分和逐口复核，14 次线性残差达标。首步全局流量差超过打印舍入范围，相对差为正的 0.684–5.093 ppm，后二步的区间包含零。[逐步物理读回](../experiments/ddconf/evidence/20261120/rc-v4-physical-transient-readback-after-2192669.json)
- [ ] 对同一并行度和方法，冻结求解达标后验收三步积分，收齐重复计时后计算扩展比。[24 项求解安排](../experiments/ddconf/evidence/20261120/rc-v4-current-runtime-common-plan-closed.json)

## 中心线约束四面体生成

- [x] Y65 固定 64 点的三档端部退距完成网格和传递矩阵检查。0.50 R 与 1.00 R 都恢复了端点三个速度分量的细层支撑。0.25 R 跨库严格零列校准失败，保留该终态并封存全部条目比较。[2193525 原始状态和支撑数](../experiments/ddconf/evidence/20261120/e6-retreat-2193525-summary.json)

- [x] 两种 Y 分叉、两档内点数、三种点边策略的 12 项全部完成。与首次部分运行共同完成的 10 项网格逐字节重现。四组 P/E 点集和四面体连接相同。Y65、64 点的极小角单元从 V 的 3 个增至 P 的 8 个。[全量几何记录](../experiments/ddconf/evidence/20261120/e6-vpe-2192519-complete-matrix.json)
- [x] Y30、32 点在同一冻结细系统上完成 1、2、4 秩的传递与求解。三种粗网格均为 1736 个自由度、3 次 GMRES。体积采样组的 297 个速度零行来自已受约束的粗支撑，中心线两组均为 0。[Dawn 23295228](ddconf-e6-small-fe.md)
- [x] Y65、64 点完成全部 12 次冻结求解，11 次达到原目标，单秩 V 的真残差失败。V/P 造出的极小角单元分别有 3/8 个，P/E 的物理传递矩阵在三种并行度都逐项相同。原始失败批次和矩阵导出均已保留。[独立 FE 回放](../experiments/ddconf/evidence/20261120/e6-y65-k64-23295499-physical-replay.json)
- [ ] 在更多体采样种子和不同弯曲度、腔径的部位上检验中心线点的适用条件。

## 当前执行记录

- [x] 深圳 Y30/Y65 在同一 RAS 后直接比较物理一维和手工三维粗修正。两份三步捕获、四个快照、八组修正的逐自由度读回通过，保留原始残差增大的观测。[原始输出与可迁移读回](ddconf-coarse-correction-readback.md)
- [x] 深圳 P128 手工三维在同一患者缓存和物理输入上完成 RC 稀疏预分配开关的两版三步轨迹，逐步 GMRES 数相同，全部逐出口流量和压力打印值相同。[原始终态、应用和输出匹配](../experiments/ddconf/evidence/20261120/matched-p128-hand-transient-2192038-2192781.json)
- [x] 深圳 P256 物理一维完成同配置的两版三步积分。两版均用 387 次 GMRES，56 个出口的逐步打印值相等，完整 TSSolve 为 4062.122 s 和 1618.245 s。预分配版从 P128 到 P256 的整段实测时间比为 2.647，两个布局的 Krylov 数为 384 和 387。[版本配对](../experiments/ddconf/evidence/20261120/matched-p256-centerline-transient-2189132-2192798.json) [跨布局逐步核算](../experiments/ddconf/evidence/20261120/rc-v4-physical-transient-readback-after-2192798.json)
- [x] 物理一维预分配版在 P128、P256 各收齐三次相同 2 s 观测窗的冻结计时，六次均用 48 次 GMRES。中位数分别为 280.436、241.286 s，两者之比为 1.162。[六次正式样本](../experiments/ddconf/evidence/20261120/rc-v4-closed-plans-after-2192799.json)
- [x] 新生成的 Y65 三档退距网格各在 P1/P2/P4 重做冻结 PDE，并重做三种布局下的单层 RAS。12 项公共求解各有真实残差，独立离线回代通过，原批次审计错误保留。[退距 PDE 与计时](ddconf-e6-retreat-pde.md)
- [x] Dawn 新运行 Y30、四进程的八种局部与粗校正组合，直接计量每次完整 GMRES 所需的局部求解、粗解和额外细矩阵乘。保留实际失败的首轮和全部通过的次轮。[等局部预算与实际总工作量](ddconf-cycle-controls-pilot.md)
- [x] 深圳在 Y65 固定表面、64 个内点和分支配额上比较 0.25、0.50、1.00 倍局部半径的端部退距，报告严格零列、原失败判据与细行支撑。三组网格的求解另行验收。[退距构造与物理列复算](ddconf-e6-terminal-retreat.md)

基线手工三维在 P128（2190649）和 P256（2187828、2191205）已通过相同真残差目标。第三次 P256 作业 2192025 完成了 15 次迭代，原始真残差达标。主程序仅取得 255 个进程的运行中绑核样本，性能验收失败。该次耗时从扩展性样本中排除。[逐次达标数据和两点比较](../experiments/ddconf/evidence/20261120/baseline-hand-frozen-2190649-2191205-scaling.json)

执行记录见 `ddconf-execution-log.md`。勾选的软件与平台项表示接口或资源探针已验收，不等于 E0–E5 科学结论已成立。数值开发检查与正式数据分开记录。
