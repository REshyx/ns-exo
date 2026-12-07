# 独立 tiny coarse-cache 生命周期门槛

第四轮验证器有112个明确 synthetic controls，尚未取得新实际门槛；前三轮实际失败保持原样。旧 APP/0076/SDK/gate 不改。`verify/coarse-cache-lifecycle.cxx` 包含**候选根的 exact centerline_pc.cxx**，使用其真实 shell setup/apply、coarse KSP setup 和显式通知 API；用合成 cl_t 避免给生产接口加 test hooks。它不调用 CoarseMeshPCCreate/CenterlinePCCreate，也不宣称几何、真实1D Stokes、BC、FEM或PDE已通过。

## 试件与独立参照

fine是6×6严格SPD：对角 `4+i/4`，相邻项 `-1/8`。E为6×3、行分别 `(1,0,0),(.5,.5,0),(0,1,0),(0,.5,.5),(0,0,1),(0,0,1)`；第0/2/4行给出恒等子矩阵，故列满秩。两个真实 RC-like rank1 更新为 `.4 L0 L0^T + .2 L1 L1^T`，L0在0/5位为1/.75，L1在1/4位为.5/1。两次 Ensure 必须分别新增真实图项，第二次处于 coarse A=NULL但旧KSP/vec保留的 pending 状态；最后才按原 owned-row ADD 顺序加数值。

cold J有16个stored项，warm有20个；cold PtAP有7个，warm有9个。Python用独立稠密乘法计算 E^T J E，并单独用布尔路径计算stored graph，不能把显式零或不存在的角点混同。每次输出fine/coarse完整stored mask与值；每个 ASM 子矩阵也逐个导出6×6完整图/值。

三个正例：默认post=NULL共享inner、显式post==inner且正确增加一份owner引用的去重、physical模式独立3×3对角粗算子。最后一个只证明“与fine图独立的coarse A/KSP/factor保留”分支，**不是实际1D管网装配测试**；实际graph/物理/BC留给新的六组生产TS。第四个case仅暖起两个独立post/inner后，要求精准拒绝 `RC_PATTERN_CENTERLINE_DISTINCT_POST_UNSUPPORTED`；它不是独立post可用性正例。

fixture在冷配置时仅一次显式设置 `MAT_SUBMAT_SINGLEIS=true`，raw记录 `extraction_policy=explicit_initial_singleis_then_owner_commit_v1`。这是已审固定域提取协议，避免把已知MPIAIJ All-fast旧路径混入baseline；生产setup函数不改。cold→cold_numeric把每个对角增加1/8；两次graph通知与一次warm setup后，warm→warm_numeric再增加1/8。两段numeric-only均不调用Ensure或额外hint setter，必须由实际原owner刷新子矩阵和因子。图变更后的hint仅来自实际Commit。 跨graph的MatHeaderReplace可能把新header的ObjectId带到同一Mat指针，不能把cold与warm强行判同Id；只对cold→cold_numeric和warm→warm_numeric各自要求fine ObjectId不变。合成正例显式模拟跨graph的Id迁移，另有两段numeric偷偷换Id的拒绝反例。

## 实际必须验证

1. 原 shell 第一次 fine solve 实际暖起 PtAP、PREONLY/LU/MUMPS与fine ASM/ILU(1)。ASM一rank一full-six域、inner为实际owned行，overlap0/DMsubdomains=false；P4时coarse有零owned行rank。
2. 同一个 fine Mat 的两次 Ensure 经真实 RC模板→outer通知→inner/post去重通知→第一次丢旧PtAP并NULL分离coarseKSP；第二次正确识别pending，不制造placeholder。通知阶段不得出现factor事件。下一原setup因A=NULL走INITIAL。
3. KSP/ycl/zcl public object ID保持，coarse prefix/solver/reuse/inplace和公开非默认zero-pivot设置保持。3D产品/factor ID更新；fine各ILU factor ID更新且配置PC ID不变。两段numeric-only须保留产品/因子ID，实际子矩阵和fine factor公共state增长；3D coarse factor state增长，physical coarse不变。事件取真实 `MatLUFactorSym/MatILUFactorSym/MatLUFactorNum`，不是用setup窗推断。**最后一项是每rank当前stage内fine ILU与coarse LU共用的汇总事件，不是MPI求和，也不能拆称两套独立factor次数**；各owner公共state与原调用链补充实际刷新证据。已读PETSc `src/mat/interface/matrix.c` 的 `MatLUFactorNumeric` 3393–3418在成功末尾增加fact state；只是源码依据，仍须实际小gate证明。
4. fine及独立coarse RHS均由已声明closed矩阵/精确试向量构造。导出实际x/RHS，由Python再算Jx-b与目标 `max(1e-13,1e-12*||b||)`。fine GMRES合法正常reason，coarse PREONLY可以合法CONVERGED_ITS，但必须独立真残差通过。coarse action不得偷偷再次factor。
5. warm产品存在时fresh newFine Mat精确SUP拒绝 `RC_PATTERN_CENTERLINE_FUTURE_FINE_P_REQUIRED`；独立post精确SUP拒绝前述DISTINCT_POST token。两者均preflight1/commit0/cleanup1，完整fine/coarse图值/IDs不变，显式观测的activeFine、targetFine、coarseKSP、coarseA四对象refs与各rank事件不变（不泛指所有内部owner引用）。任意启动非零或其它错误不是预期通过。
6. 最终先销毁outerKSP再cl，fine Mat只剩用户1份引用，再销毁fine，核DM、两个独立L2G、三个nullspace owner全部回各自creation baseline，最后销毁六个owner句柄。fresh负例有独立同等工厂与同等最终检查。不能仅由fineRefs=1推认所有外部owner无泄漏。cold、cold_numeric、独立ownership calibration、第一次图变更、pending第二次、warm、warm_numeric及精准拒绝均有独占写完整checkpoint，不能空payload；失败不得从缺少final result推认通过。

`check-coarse-cache-lifecycle.py` 是独立stdlib dense/CSR/向量/生命周期检查器。`check-coarse-cache-controls.py` 保留原53项并增加工厂/校准/六owner和安全getter状态反例，共112项；另有实际依赖数为2的synthetic正例，明确没有硬编码fine引用恰减少1。synthetic PASS不构成native资格。

## 第三轮完整metadata与引用合同

2190314的cold与cold_numeric实际通过只说明局部矩阵/因子行为；第一次Ensure在进入handler前因MatDM缺失报75。第三轮不是只补DM后再撞下一guard：fine与fresh负例都经过完整的外部 `FineMetadata` 工厂，N6/P4实际局部行可以是2/2/1/1，故固定bs1，VBS为每个实际local row一个1，不能抄用generic特制2/2/2/0布局的bs2。

| 受审前置 | fixture的构造与观测 |
| --- | --- |
| 矩阵、DM、layout | assembled real SeqAIJ/MPIAIJ，6×6及相同本地row/column range；独立WORLD line DMPlex仅作metadata，不声称六DOF FEM离散 |
| L2G、VBS、Vec | 不同row/column map对象，row为实际owned全局行、column为0..5；bs1、VBS总和等于local rows、Vec STANDARD；逐项getter记录 |
| nullspaces | 真与transpose空间为FALSE/0空空间；TRUE/0 constant只作nearspace，不能把常数当本SPD矩阵kernel |
| options、history | 显式name/prefix，无private options DB及全局/目标`-mat_*`；eternal默认false且不调用false setter；typed SELF GENERAL13历史实际解码并绑定当前ObjectId/NZstate |
| stencil | n=2、finite且全rank一致的tangent；完整原support/weights、合法firstOwned/count和逐项owned覆盖；不依靠Ensure替fixture检查weights |
| PC与产品 | 真outer shell context、两个Prepare先完成、shared/alias去重；warm单RESTRICT ASM/PREONLY/ILU1、reuse/inplace=false；原PtAP exact fine/E operands与PREONLY/LU/MUMPS配置；distinct post精准SUP |
| 修改窗口 | 仅原Ensure改图，numeric-only无Ensure/补hint；图和值逐项独立比较；非L2G metadata引用不漂移，受审L2G临时窗口仅0/+1，最终六creation baseline必须精确恢复 |
| 拒绝与结束 | fresh也完整attach，同一拒绝前后metadata/四对象refs/图值/events精确相同；KSP→cl→fine→六owner baseline→owner销毁，最终result在这些检查后才写 |

matched PtAP自然析构会释放fine依赖，不能把generic direct的MatRefexact直接套到这个阶段，也不能由`MatProductCreate_Private`一个Reference推断所有backend恰减少1。当前pinned源码的`src/mat/interface/matproduct.c` SHA `b80b047287518d655e61a808833c757b52930f104de80dff57d0e3bafb2338ac`，1019–1043保存并Reference A/B/C，998–1010清理依赖及Dwork；其basic PtAP路径可另持AP。`matrix.c` SHA `2c2dae1167e3a678bd25f1a8b572897b04ce08ee181167e22df79b2e42ca0766` 的MatDestroy1461调用ProductClear。它们是当前实际安装旁源码依据，缺完整不可变历史编译source inventory的限制保留。

第三轮在cold_numeric之后另建一个校准产品：与原setup完全相同的 `MatGalerkin(E,fine,E,MAT_INITIAL_MATRIX,PETSC_DETERMINE,...)`。公开getter记录其与live产品相同的type/algorithm/A/B/C，测实际fine/E引用增加量并立即销毁；必须恢复fine/E/live coarse完整图值、ID/state/refs、coarse KSP operands/owner/configuration与metadata。校准从正式factor-event stage切出，返回后原event计数精确不变。它不绑定solver、不做factor，不延长正式旧产品生命。

正式两次Ensure完全保留自然析构顺序，`extra_main_product_holds=0`：首次matched-drop的fine引用减少量必须等于独立校准实测依赖数，同时cl A=NULL及coarse KSP A/P双unset；pending/physical的引用必须精确不变。两个真实union后照原setup走INITIAL，并保留原CSR/因子/真残差门槛。校准不能替代这些自然主行或最终六owner baseline。

## 第四轮观测状态机与第三次失败

2190856原FAILED10001/job1不变。P1已写cold、cold_numeric、ownership_calibration三checkpoint；独立原checker对四个closed真残差、numeric refresh与校准逐项通过，actual scalable backend的fine依赖数是1。这不等于完整自然通知或API门槛：随后`Ids::Read`在coarse KSP双operator已NULL-reset时无条件调用`PCFactorGetMatrix`，实际PETSc73/MPIAbort，尚未写first_graph checkpoint，P2/P4未运行。

实际pinned `src/ksp/pc/interface/precon.c` 1499–1506的`PCFactorGetMatrix`会先调用`PCFactorSetUpMatSolverType`；`src/ksp/pc/impls/factor/factimpl.c` SHA `54a2a730038a8cecbb338e72956739fbae2eebbfa59d231f82441e990c166114` 第8行要求pmat已绑定，第9行还可能创建factor。因此它不是任意状态都安全的被动getter，不能用旧factor ID填补未知，也不能补设operator/Setup让observer通过。

第四轮只改独立fixture/checker。`Ids::Read`明确分`MaterializedAfterSolve`与`OperatorsUnset`：先在既有PC上用`PCGetOperatorsSet`读取指针flags，部分绑定拒绝；pending只记KSP/ycl/zcl ID、实际`PCGetFailedReason`枚举及双unset，factor ID/state输出JSON null和`operators_unset_unobserved`。该failed reason不证明factor存在或成功。materialized分支仅由已完成真实原Solve/SetUp的callsite调用，核实际绑定cl A后才读factor，并保留原factor events/state/独立真残差；仅flags=true本身不是物化证明。

| getter / callsite | 合法前置及后置 |
| --- | --- |
| cold/cold_numeric/warm/warm_numeric的Observe | 先完成真实fine Solve与coarse closed solve；之后才读coarse/ASM materialized factor，原event、完整子CSR/state和四真R不改 |
| 独立PtAP校准前/后Ids | 已有cold_numeric真实Solve；校准不操作solver，前后实际coarse绑定/IDs/config/全部记录与events必须恢复 |
| 两次3D通知后的Ids | 只走OperatorsUnset；不调用GetOperators制造缺失Mat，不读reset后的factor、不补Setup；KSP/vec保持，factor未知与之后新warm factor实际观测分开 |
| physical通知后的Ids | 原coarse从未被drop，先前已真实Solve；按materialized分支保持原factor ID/state |
| 精准refusal前/后 | 原warm或cold已真实Solve且拒绝不得commit，实际原绑定/factor/metadata/四refs/events不变；fresh完整attach但不成为coarse operator |
| LocalFactors::Read | 只在真实fine Solve后；n=1且sub/sub[0]非NULL，actual子KSP A/P先查set，导出完整CSR与实际factor ID/state；不是cold状态的通用探测器 |
| 最终cleanup | KSP→cl→fine之后才读仍由外部owner持有的六metadata refs；回creation baseline才销毁owners，不对已销毁句柄做getter |

每个P在正式四case前还运行独立unset-KSP微检查：自建并显式配置KSP/PC及coarse-sized Vec，完全不关联正式cl；实际执行同一OperatorsUnset getter，核PC ID、三owner refs、双unset、无factor event增长及全部自有句柄清理，写各rank独立preflight原件。该微检查不能替代真正通知后pending、后续warm INITIAL和全case结果；缺原件或null因子被替换成旧ID/0的反例都拒绝。正式轨迹仍无额外hint/Ensure/补setup，P1/P2/P4、180/780/900与原数学阈值均保持。

## 冻结、软件构建与有界小allocation计划

只从已冻结统一v4候选source9d1c360ad75324da1ac157012a55f5d5de7ab115取 exact CXX/headers/mesh-transfer依赖；NUM183999c89bb0135435937ab1f4de83db1acdb5a5e6732aa448e5dfe2b683ad70、FEM binary21498cfc…/build231a00aa…软件身份保持。包含C guard861aa7c以及B shared4527d45（shared SHA602e136c4731675760992ff780eed8d05ce2ee2f9c0bff3b4227f9c18f8eb50c）。第三轮只换独立utility fixture/checker，不改v4生产源码/NUM。旧v3 e14与旧SDK不能冒称本轮资格。**本独立bin不与FEM同binary/build**；source-index须列driver/checker/mk、CXX/.hxx、wk/shared、mesh-transfer两cxx/两hxx、Makefile及实际PETSc配置/库身份。

Make目标仅建独立 `PROBE_BINARY`，不覆盖ns_fem，`SOURCE_ROOT`指冻结候选源码；-O2/-fno-fast-math。运行/发布若使用OwnedProcesses，必须取Root新ESRCH修复helper的 exact source（5d12/4a5对应叶），不能隐用失败c878；原SDK004/活CLTS不变。

候选资源为单节点4核、2048MiB/rank、exclusive、固定NEON与TCP。一个allocation内顺序P1/P2/P4，每P只一次真实launch，执行本P全部4cases；每launch上限180s（含launcher收尾）、整体controller780s、native900s，离线与归档保留余量。以上采用ROOT最新明确预算，仍须actualpreview/review；不自动扩。无需大mesh、MMS、大J或新的大作业。

命令草图（尚未prepare/执行）：

```text
make -f verify/coarse-cache-lifecycle.mk SOURCE_ROOT=FROZEN_CANDIDATE PROBE_BINARY=FRESH_SDK/build/coarse-cache-lifecycle -j2
launch.sh szcs P FRESH_SDK/build/coarse-cache-lifecycle -skip_petscrc -qual_output_dir FRESH_RANK_OUTPUT
python verify/check-coarse-cache-lifecycle.py --directory FRESH_RANK_OUTPUT --ranks P --output FRESH_CHECK.json
```

`experiments/ddconf/coarse_cache_lifecycle.py` 提供独立薄封装：只登记统一v4 source9d1/NUM1839/bin2149/build231a与PETSc48、NEONa0c、ESRCH-safe owner5d12。build分三translation unit生成实际完整compiler dependencies，不覆盖ns_fem；软件receipt也绑定候选FEM软件身份，但不把独立bin等同FEM。plan仅生成P1/2/4；run-batch必须在实际Donau allocation，逐P由已有OwnedProcesses执行，失败停止后续P且原checkpoint/result保留。controller成功仍须原生终态和ROOT独立签署admission，不能单凭passed布尔准入。

原SDK001/job2190199完整保留FAILED：P1 MPI已启动，但observer在首MatCreate前取factor event ID，矩阵包尚未lazy注册，故Init精确SUP56/MPIAbort，未进入任何case。该结果是fixture初始化失败，不是cacheAPI或PDE结论。新fixture显式调用公开 `MatInitializePackage()` 后仍要求三个真实event存在；编译单元0改取新utility SDK自己的verify源码，production include仍以宏指向原clean9d1的centerline实现，两个header与FEM tuple均不变。actual `.d`分别绑定新fixture和原v4依赖，旧SDK001/APP/verify旧文件不热改。初始化修复尚须新实际完整gate，不能迁移旧失败为成功。

```text
python experiments/ddconf/coarse_cache_lifecycle.py build --candidate-root EXACT_V4_APP --output FRESH_BUILD
python experiments/ddconf/coarse_cache_lifecycle.py plan --driver FRESH_BUILD/coarse_cache_lifecycle --platform-env PINNED_NEON_PROFILE --ranks P --run-output FRESH_P_RUN --output NEW_PLAN
python experiments/ddconf/coarse_cache_lifecycle.py run-batch --plan PLAN1 --plan PLAN2 --plan PLAN4 --plan-sha256 SHA1 --plan-sha256 SHA2 --plan-sha256 SHA4 --output FRESH_BATCH_OUTPUT
```

29个controller控制只用标明synthetic的元数据，覆盖错source/build/profile/owner、遗漏精准post负例、错argv/transport/layout/deadline、假PDE/performance扩张、缺rank或错库等；不调用编译器、MPI、scheduler。实际SDK source-index还须固定wrapper、rc_graph_lifecycle共享工具、run、owner/common、checker、平台叶与候选全部编译源码/headers；不能借未固定的top-level imports。

Root最终独立签署的小admission可用 `kind=ns_exo_rc_coarse_cache_admission`、`scope=synthetic_centerline_cache_api_lifecycle_only`、executed_ranks=[1,2,4]、实际native/source/build/library/profile/checker闭包；candidate_sources绑定same exact CXX/.hxx+wk/shared，独立driver有自己的source/bin/build。PDE/performance资格均false。所有成功实际原件和Root独立审阅结束前，固定总资格常量继续None，禁止生产pair/六TS/大PDE借此草稿通过。
