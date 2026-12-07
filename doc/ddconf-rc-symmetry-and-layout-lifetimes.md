# RC 候选：symmetry setter 修复与布局引用相位

原候选 `0076`、generic SDK007、作业 `2189024` 均保留原失败，不重写为成功。该作业只到 P1 callback2；P2/P4 未执行。独立 checkpoint 报告 preflight=1、commit=0、PETSc73；原图 16→22、旧数值保持、Mat ObjectId79→178、NZ2→2、history 被替换清空、LG 两槽 2→3、factor 累计保持[2,2]。这是 **HeaderReplace 与部分 metadata restore 已发生之后的失败**，不能按 guard 前“完全未变”的负例解释，cleanup=0 也只说明短期 handler plan 的清理。

## setter 的准确前置条件与最小新修复

Pinned `src/mat/interface/matrix.c:6500–6503` 的 `MAT_SYMMETRY_ETERNAL` 分支无论 flag true/false，都先要求 `mat->symmetric != UNKNOWN`。所以在未知 symmetry 的新 AIJ 上重设 false 也会报原73。`MatIsSymmetricKnown:9795–9806` 在 unknown 时只设 known=false，不能把第二个输出值当实际 false。

`src/mat/utils/gcreate.c:95–114` 的 MatCreate 明确初始化全部四个 symmetry 分类为 UNKNOWN、symmetry_eternal=false。当前受控 CPU AIJ 的 fresh zero/union 路径不引入 eternal=true。因此新源码 `47287358216ee3cffdbc5cb3fb6a24409d9525f1` 只作如下修正：

1. 原 eternal=true 但原 symmetric 分类未知，在矩阵替换之前显式拒绝；不写私有字段。
2. 原 false 不再调用 setter，也不为了消除错误而编造 MAT_SYMMETRIC=false。
3. 原 true 仍先恢复其原 known symmetry，再设置 eternal=true。
4. 最后用公共 MatGetOption 读回 eternal，必须等于原值。受控 fresh 默认若不符，保留错误退出。

新 `wk_rc_graph_preallocation.hxx` 为 28025B，SHA256 `eda03ce68c19a5a345bcce210d9d20f29dedd0fd1299634ef708bb7d670f197d`。shared header `5a486afa…`、main `c99cb8dc…` 不变，RC 数值插入循环、所有原 handler 支持条件和验收阈值不变。发布目录仅 source-only，没有 ns_fem、没有新计算资格：`/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-symmetry-4728735-dev-20261120/ns-exo`；identity receipt1150B/SHA `bb91582057912fa58ae5c5b648724dd8d4bc0756dc6f1c1161a798a680b17f5d`。

## ObjectId 与 mapping 引用的源码链

`MatHeaderReplace` 的 `gcreate.c:534–560` 交换整 header，保留 A 的引用计数与 state+1、stencil，再对临时 C 调完整 MatDestroy；它没有保留旧 ObjectId。因此 79→178 本身合法，不能回填旧 ID。新 typed history 必须在 commit 完成后按新实际 ID 登记。

MatDestroy `matrix.c:1443–1469` 会释放 Mat 的 nullspaces、bsizes、rmap/cmap；但 PetscLayout 是单独共享生命周期。`pmap.c:127–137` 只在最后一个 layout owner 离开时释放其中的 L2G mapping；`PetscLayoutReference:320–326` 只增加 layout 引用，不给其 mapping 再加一份。相反，`MatSetLocalToGlobalMapping:2292–2304` → `PetscLayoutSetISLocalToGlobalMapping:347–359` 给一个 **不同 layout** 安装同一 mapping 时，会新增一个 mapping 引用。

原 Ensure 的 fresh zero target 有独立 rmap/cmap；AXPY 的 SeqAIJ `aij.c:2986` / MPIAIJ `mpiaij.c:2104` 是沿该 target 的 layout 创建并集，不是重新使用旧 FE Mat 的 layout。新并集恢复旧 mapping，因而可能让两个不同 layout 同时持有同一个 mapping。

不能只把旧 layout 的 owner 归给 ASM submatrix。下列链已经能解释本 P1 fixture 中合法的持有：

| 环节 | Pinned source | 寿命含义 |
|---|---|---|
| MatCreateVecs | `matrix.c:10005–10034` | 直接用 Mat 的 rmap/cmap 调 VecCreateWithLayout_Private。 |
| VecCreateWithLayout_Private | `veccreate.c:96–110` | Vec 直接共享同一个 layout，并增加 layout refcnt。 |
| KSPSolve 保存 b/x | `itfunc.c:837–844` | KSP 强持 RHS/solution；driver 在 Solve 尾部 VecDestroy 只释放本地调用者引用，KSP 仍持 Vec。 |
| GMRES 工作向量 | `gmres.c:64` → `iterativ.c:1779,1797` | KSPCreateVecs 优先复制现有 ksp->vec_sol；Seq `bvec2.c:674–679` 的 VecDuplicate 继续共享其 layout。 |
| 后续新矩阵 setup | `itfunc.c:404–413` | NEWMATRIX 默认不重造 GMRES 工作向量；NULL operators roundtrip 只失效 PC，不销毁这些 KSP Vec。 |
| 最终释放 | `gmres.c:240–266`；`itfunc.c:1484–1499` | reset/destroy 才销毁 work、RHS、solution，最后 owner 才释放旧 layout 和 mapping。 |

ASM 在 DIFFERENT_NONZERO_PATTERN setup 时确实销毁旧 local matrix 再重建（`asm.c:274–294,403–405`），但这不代表外层 GMRES work/RHS/solution 已释放。postsetup 的 mapping 计数也不必立即等于 Ensure 前。

这是一条可核实的 source 解释，不把未记录的旧 work Vec 细节补造成历史实际观测，也不提前宣布引用无泄漏。新小测试仍需真正执行到完整 cleanup 才能下结论。

## 建议给新 driver 的最小严格相位断言

旧 SDK007 的立即相等断言与失败原件保持不变。新 driver 可在 ROOT 审定后用以下明确版本化策略，而不是删除所有 ref 检查：

- 每次保存 before、afterEnsure/prePC、afterPCSetup、afterSolve、after最终 Mat+KSPDestroy 的实际六槽 refs。记录现存 KSPGetRhs/Solution 借用 Vec 的 ObjectId，以及公共 MatGetLayouts/VecGetLayout 的同一进程 pointer 关系；不读/写 private layout refcnt 或 GMRES 数组，也不为观测创建额外 Vec。
- 无 graph replacement 时，Ensure 前后六槽与 Mat 引用计数都必须完全相等。
- 有 replacement 时，本 fixture 的 row/column mapping 是两个分别创建的不同对象，新 Mat 的两个 layout 独立；只允许 **LG 两槽各 delta 0 或 +1**，不能下降。DM、三个 space 槽与 Mat 引用计数仍必须完全相等。这个上界只属于当前确切 fixture；不能推广到 alias mapping 或任意 metadata。
- postsetup/postsolve 继续保存实际值与对象关系，不强求即时回到 before。追加有界累计上界，最多按已发生的新独立 Mat/layout 数量计入 LG owner，防止中途无界增长；这仍不能替代最终基线。
- 所有正例完成，先 MatDestroy、再 KSPDestroy 后，reference/candidate 的全部六槽 **逐项等于各自 creation baseline**，维持硬门槛。所有无变更拒绝负例继续 full CSR/对象/metadata/refs 精确不变。
- 实际 symbolic/numeric 增量、固定域 IS 内容、完整 stored CSR/值、四个原目标真残差继续全部核验。不得加 KSPReset 来让计数好看，否则改变了原本要证明的 persistent PC/KSP 对照。

对“输出 refs”的解释必须保留相位、对象 owner 和作用域。只有最终 cleanup 基线和实际因子/数值门槛闭合，才能说本 fixture 的引用生命周期通过；原73失败没有这个证据。

## 原始源码证据

仅做有界 primary source 读取，无新 MPI/native query。三个本机归档均已逐文件 SHA 验证：

- `work/performance-evidence/rc-symmetry-layout-primary-source-001/raw.tar.gz`：5 files/679391B，archive121936B/SHA `8fc50d72e0286c9c9d753b1d06fb1b68b62649db174da97e4058bc7df1973125`。
- `work/performance-evidence/rc-l2g-vec-primary-source-001/raw.tar.gz`：4 files/394478B，archive73488B/SHA `3df86dc7cd2f7486ad268d50ffa69f15facd7ed77b8c9c8ed5bfb78dd11ed64c`。
- `work/performance-evidence/rc-l2g-helper-primary-source-001/raw.tar.gz`：3 files/118836B，archive22461B/SHA `c0f1959c3f59a8fc10c4cc092837eb6783d0604ee42f029df6ab692bb486e016`。

各自 `raw/hash-index.json` 记录绝对 pinned source 路径与完整 SHA；旧 AIJ/AXPY 源在原 `rc-graph-preallocation-source-001` 中引用，不读取大网格或库 payload。
