# 图替换后的 solver 缓存：只读接口核查

此稿不选择或实现失效策略，不改变ef3、旧APP4c或活作业。ef3 generic生命周期2188562及随后state诊断尚未通过全资格；生产pair没有发布SDK、prepare或MPI，不能用一次callback潜在相同绕过warm失败。

## 对应outer KSP可达，但不能盲操作

ef3 `ns_exo_overlap_test.cxx`（242323B，SHA366f12e1f073e9ccd478fdccdaace42c582f2e2650433ba45ad9512288439ea9）中AppCtx已有TS（248行），Solve创建后保存借用的`user->ts`。在LoggedIJacobian4442起可经`TSGetSNES`、`SNESGetKSP`获得outer；这些是借用对象，不可直接Destroy。

应先`KSPGetOperatorsSet`，只有已set才`KSPGetOperators`，并核A/P与本callback的Jac/JacP是否相同。当前PETSc `itcreate.c:572–585`明确GetOperators可懒创建Mat。当前Frozen4658创建独立J、4662组装callback，直到4673才把J交给KSPSetOperators：outer可能尚未持有这个J，不能把另一个旧矩阵的缓存直接当成当前矩阵缓存。

APP/default BDF的首次源链中未见fine PCSetUp：TSSetUp2527–2610安排method/function hooks；BDF setup433–460建Vec/DM hooks/adapt并GetSNES；CenterlinePCAttachKSP1262–1297只持有inner、建shell并挂setup/apply。此为源码机制，不是运行时factor次数；也不能由generic“activate_first”名字推断其是否已warm。

## public reset的边界

| 当前匹配PETSc候选源码 | 确定机制 |
| --- | --- |
| `precon.c:1269–1300` PCSetOperators | 只有P指针不同才清内部state缓存；相同地址下重新SetOperators不能独立证明全部缓存失效。 |
| `itcreate.c:542–553` KSPSetOperators | Forward到PC，并安排后续matrix setup；不是清理所有项目coarse产品的接口。 |
| `precon.c:106–117` PCReset | 调类型reset，释放mat/pmat引用并置setupcalled=false。 |
| `itfunc.c:1484–1503` KSPReset | 包含PCReset及Krylov work/RHS/solution等清理，重置setupstage。它比只重新SetOperators更广。 |
| `shellpc.c:915–963` PCCreate_Shell | 没有reset handler；公开header也没有PCShellSetReset。外PCSHELL reset不遍历项目cl上下文。 |

这些文件的SHA分别为precon372439e1…、itcreateaeaae80c…、itfunc3212f74a…、shellpcae7f2889…，实际安装SO为48cd4c9e…。当前没有不可变完整历史PETSc源输入清单；不把当前候选全文等同已证明的历史编译输入。不能写private state、伪造state递增，或在IJac内部SNESReset/TSReset拆当前积分/非线性求解历史。

## 项目嵌套缓存必须分别处理

`centerline_pc.cxx`（SHAa5b9f6c38df2f6462eec8ed689d913564a113e28032c15c81e108ce6fa91532c）1141–1158的shell setup只forward inner/post，再对Galerkin路径复用`cl->A`的MatGalerkin产品。若实际选择graph-change失效方案，仅reset外shell不够：

- inner与独立post需项目显式处置；当前controlled的post=NULL，pre/post实际共享同一inner，不能虚称两套factor或重复清理同一对象。
- Galerkin coarse产品不能仅凭same fine Mat地址继续MAT_REUSE_MATRIX。若选择丢弃旧产品/solver，需KSPDestroy、MatDestroy并配套VecDestroy(ycl/zcl)：269–290仅在!cl->ksp时创建这两个Vec，保留旧Vec再覆盖会漏引用。
- 默认1D物理A与fine图无关，dt/Ro未变时其A/ksp可保留；原SetTimeStep425–445另处理dt/Ro变化。E/R和维度不变的fine工作Vec也不应无依据重建。
- 所有rank必须按global graph-change同分支；操作应发生在KSPSolve之外。是否确有matching outer消费者、是否需要全部reset，须依据实际before/new/history与产品使用链审定，不能只看迭代0或flags。

ROOT/A实际state诊断指出cb2的beforeNZ、replacementNZ、historyMax均为2，说明fresh对象的counter不能按stored nnz跨对象推单调。它不允许删掉旧guard后就宣布安全；next source仍须generic warm/cold实际正向、反例、生产J/RHS/完整CSR与多Jac三步分层闭合。
