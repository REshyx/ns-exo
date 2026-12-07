# SDK008 的 MPIAIJ reference 刷新失败

实际 `2189313` / SDK008 / candidate472 的原结论仍为失败：P1 完整检查通过；P2 binary/launch 退出 0、两个 rank 均完成各 case 和最终引用计数清理，但原 checker 拒绝 reference 三次同图数值更新的 factor delta `[0,0]`；P4 未执行。不能将这三行放宽为通过，也不能以迭代解的真残差收敛代替 PC 刷新门槛。

独立重核本地原归档 497 件、3,337,378 字节全部 SHA。原 build/binary、两候选头、实际 PETSc `48cd4c9e...`、profile `a0c1b98c...` 均来自封闭原件，不重新查询 native 或读取库文件。又只读取得 pinned PETSc 源文件；源码 hash 和原实际 parent/factor 表列在同目录 compact。旧运行没有采集子 KSP 的子矩阵公开 state，故下述是源码机制及与实际一致的支持证据，不是补造的旧运行分支追踪。

## 完整源链

1. `asm.c:168–214`：首次 setup 即使用户显式设置 LocalSubdomains，也执行全局域数检查；每 rank 一域时设置 `MAT_SUBMAT_SINGLEIS=true`。reference 首轮并没有漏掉该 hint。
2. `mpiov.c:1945–1949`：该 hint 被 `MatCreateSubMatrices_MPIAIJ` 消费后清零。单 IS 的子矩阵保留 `submatis1->singleis` 信息，普通 REUSE 可由 `1994–1996` 再进入 single-IS 路径。
3. `asm.c:273–281`：后续 parent 图变化时销毁旧子矩阵、采用 INITIAL，但已经 setup 的 ASM 不再执行首次的 `:212` setter。原 single-IS 子矩阵及其记忆也被销毁。
4. 原 N6 fixture 每 rank 的 outer IS 都为完整 `[0,1,2,3,4,5]`。hint 未重设时，`mpiov.c:1957–1982` 的 INITIAL 可选择完整矩阵快速路径；`2002–2004` 调 `MatCreateSubMatrix_MPIAIJ_All`。其后 REUSE 的 `submatis1=NULL` 又在 `1991–1994` 选择同一路径。
5. `MatCreateSubMatrix_MPIAIJ_All` (`mpiov.c:1083–1210`) 只在 INITIAL 的 `1155–1156` 装配。REUSE 的 `1158–1161` 取旧 B，`1168–1206` 直接覆盖 B 的数值数组并做 Allreduce；结尾只有 symmetry metadata 传播，没有 Assembly 或对象 state 增加。公开 wrapper `matrix.c:7628–7666` 也不补 state；`MatPropagateSymmetryOptions` (`8992–9003`) 只复制 symmetry 字段。
6. ASM `:403` 虽再次调用子 KSP 的 SetOperators，但 `itcreate.c:542–553` 只是将 KSP 标为 NEWMATRIX；`PCSetOperators` (`precon.c:1288–1300`) 对同一 P 指针不清缓存 state。`PCSetUp` 的 `:1097` 在相同对象 state 时直接返回；若进入非原地 `PCSetUp_ILU`，其 `ilu.c:163` 本应执行数值分解。
7. candidate 图 union 的已审元数据恢复在 `wk_rc_graph_preallocation.hxx:462–464` 重设 single-IS hint；通知链也明确同域策略。重建子矩阵及后续 single-IS REUSE 走 `mpiov.c:1891–1892` 的 Assembly，公开 `MatAssemblyEnd` (`matrix.c:6304`) 增加对象 state。因此 source 能解释两条路径的刷新差别。

实际 P2 parent 的 state 在 reference cb2→3 为 7→10、cb4→5 为 13→16、cb5→6 为 16→19，而各对的 NZ state 不变；两个 rank 一致。对应 candidate 也有 parent state 递增。reference 的三行 actual delta `[0,0]`，candidate 为 `[0,1]`；改变图或 fresh 时两边均 `[1,1]`。这排除了“parent 完全没被通知数值变化”的解释，吻合子矩阵复用机制；缺失的旧 subMat state 仍明确 unknown。迭代数 6 与 3/1/4 只作为原始附加观测，不承担因果证明。

## 下一最小测试合同

建议新 driver scope 使用显式匹配的 `one-local-domain SingleIS` reference 策略，仍保留持久 KSP。reference 继续原始数值 INSERT/Assembly，不调用候选 Ensure、union、HeaderReplace 或 pattern handler；仅在每次 `KSPSetOperators(current,current)` 后、原 `KSPSetUp` 前，对当前 reference Mat 调公开 `MatSetOption(MAT_SUBMAT_SINGLEIS,true)`，包含 fresh case。只首轮设置不够。该设置是固定域合同下的 setter intent，没有公开 getter 时不能冒称读回原 flag。

这样比每次 cold KSP 更少改变原生命周期：reference 的同图 symbolic=0、numeric=1，以及候选所有实际 Sym/Num 门槛均保留。独立 closed CSR/RHS、四项 own/cross 真残差、ASM IS 内容、所有拒绝反例和最终 creation baseline 均不减。cold-reference 可另作独立 oracle，但它每次会新 symbolic，不能悄悄替换本合同的期望。

新运行应在实际 KSPSetUp 后，按已存在的一域 subKSP、先 OperatorsSet 再 GetOperators，只读记录子 A/P 的 Id/state/NZ 及完整小 CSR。首次未 setup 的阶段不得为了采证调用额外 SetUp 或懒造 Mat。对子 Id 不变且实际数值改变的更新，要求 state 递增；新子 Id 不作跨对象 state 大小比较。仍以真实 factor event 作为硬门槛，并核当前子矩阵数值/存储图等于独立 outer-IS 提取结果。该 witness 证明所需行为，不假装直接观察 PETSc 私有 route 或 cached state。

冷态 getter 也须准确分层：`PCASMGetSubKSP_ASM` (`asm.c:884–897`) 只检查 `n_local_true>=1`。显式 LocalSubdomains 在 `:769` 已设域数，故首次 setup 前可能成功返回域数 1、KSP 数组为 null；默认未指定域时才可能返回 `PETSC_ERR_ORDER`。成功 null 不能解引用或标为 materialized。只读观测可保这两种精确状态，其他错误拒绝，`first_local` 可传 null 避免仅采证产生 `MPI_Scan`。这不放宽候选对 associated-unsetup ASM 的拒绝范围。

新 scope/driver/source/build/native 必须另冻、另审、另跑。旧 SDK008、原失败 gate、未观察的旧子 state 和所有原件保持不变。本审查没有修改安装 PETSc、候选头、FEM 或冻结 SDK，没有新 MPI、作业提交或 native 查询。
