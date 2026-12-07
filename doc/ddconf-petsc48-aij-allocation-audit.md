# PETSc 48cd AIJ 扩容与 RC 图预分配的只读核查

本记录核查的是静态机制，用于决定下一轮有界仪表，而不是解释 `2187146` 当前装配静默的实测结论。原 RAS 作业的源码、参数、进程和时限均未修改，没有新增 MPI 或调度操作。证据摘要在 [对应 JSON](../experiments/ddconf/evidence/20261120/petsc48-aij-allocation-source-audit.json)，先前的阶段可观测性范围见 [Jacobian 记录](ddconf-large-jacobian-observability.md)。

## 库与源码对应关系的证据边界

APP4c 构建记录所指向的实际 PETSc 库为 `software/petsc-arm64-opt/lib/libpetsc.so.3.025.3`，`33,054,712 B`，SHA256 `48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502`。本次只读确认源树 `software/petsc/arch-arm64-gcc-kml-opt/lib/` 中的库逐字节同 SHA；arch 与安装前缀的 `petscconf.h` 也同 SHA。两处版本头均为 `3.25.3`、`PETSC_VERSION_RELEASE=0`、Git/date unknown，配置为 real double、32-bit indices、shared、debug=0。

但 `software/petsc` 没有 Git 仓库，也没有当时构建的不可变完整源码清单。本次文件指纹只能固定“目前配置源树”的内容，不能补成完整的历史源码构建证明。因此下面同时保留当前源码行号与实际 `48cd` ELF 的反汇编佐证；没有声称二者全部源码已经闭合对应。

## 行容量增长与实际搬移范围

此配置源树的宏名是 `MatSeqXAIJReallocateAIJ`（`src/mat/impls/aij/seq/aij.h:236`），不是旧名 `MatSeqAIJReallocateAIJ`。当待插入行的 `NROW >= RMAX` 时：

- `240` 行令 `CHUNKSIZE=15`，`new_nz=AI[AM]+15`；只为这一个行的容量增加 15 槽。
- `245–247` 行重新分配整个该 SeqAIJ 子矩阵的值、列号、行指针数组。
- `251–258` 行复制旧数组的前后两段，调整后续所有行偏移，清零新增值槽；不是只复制待增长的行。
- `260–271` 行释放并替换旧存储，更新该行容量与 `reallocs`。

`MatSetValues_SeqAIJ` 的新结构位置调用此宏（`aij.c:458`）。如果行尚有空余，不走这次整块重新分配，但新位置仍需移动该行内后续项（`464–467`）。已有结构位置的数值相加走另一分支。

MPIAIJ 的本 rank 数据分成 diagonal `A` 与 off-diagonal `B` 两个 SeqAIJ 子块（`mpiaij.c:535–541`）。局部/远程列分派位于 `573–576` 与 `613–614`，私有插入宏分别在 `431`、`475` 调用相同扩容宏。因而这里的“整块搬移”是**本 rank 的 A 或 B 子块**，不是全 MPI 全局矩阵。另有新远程列可能使已压缩 B 进入 `MatDisAssemble_MPIAIJ`（`590`），也不能在没有运行计数时认定它发生。

实际 `48cd` ELF 的 `MatSetValues_MPIAIJ` 反汇编可见 `0x587648` 的 `+15`、`0x587670/0x587698/0x5876c4` 的三次数组分配、`0x5877d0/0x58782c/0x58785c/0x5878d4` 的复制以及后面的旧存储释放；另一子块分支也有对应序列。`MatSetValues_SeqAIJ` 亦有同类序列。这独立支持这种分配机制确实存在于实际库中，**并不证明本次运行调用次数、复制字节数或占用耗时**。

一次容量耗尽可能造成与整个局部子块存储量相关的复制成本，反复耗尽可能放大成本。目前没有 `MatInfo.mallocs`、实际新增结构位置或阶段耗时，不能把这一可能性写成当前瓶颈。

## APP 初始图与 RC 外积图

实际 APP 源 `src/fem/ns_exo_overlap_test.cxx` SHA 为 `36d297eb717af8a4e3b279fd7ea0b8516c83778dc65a01a1fd0cfc95920f71cf`。冻结线性路径在 `4600` 调用 `DMCreateMatrix`，`4604` 以 `J,J` 调用 Jacobian。`WkBuildStencils` 的全局自由速度 DOF 清单只由 `604–607` 的 gather 写入，`624–644` 再按 owned row × 全 outlet 列做 `MatSetValues`；没有把该清单登记成 DM adjacency 或矩阵预分配图。

当前配置 PETSc `plex.c:3018` 的 `DMCreateMatrix_Plex` 在 `3137` 调用 `DMPlexPreallocateOperator`。`plexpreallocate.c:879–891` 从 DM、PetscDS、section 的 mesh adjacency 形成各 field 的列集合，`894` 设置 XAIJ 预分配，`895` 设置 `MAT_NEW_NONZERO_ALLOCATION_ERR=true`。该算法没有访问 APP 的 `WkStencil`。APP 的 `WkAddOutletJacobian` 在 `629` 将这个错误检查显式关闭，然后插入 RC 外积。

所以没有发现初始图显式并入全 outlet RC 图的路径；不能因此说每个 RC 位置都缺失——部分位置可以已经属于 FE 图。真实缺失位置数和扩容次数仍需测量。关闭 allocation error 只是允许需要的结构位置被加入，不是提前分配。

## 下一轮最小观测与候选改造

若原终态表明需要仪表，应在新源码与独立 cohort 中给体 FEM、RC 插入、RC `MatAssembly` 各记录一次 begin/end、rank elapsed min/max，并记录实际矩阵类型。只保留有界汇总，不逐 cell、逐 row 打印，也不使用现有四子矩阵诊断作为第一步进度观测。

可在 FEM 的 assembly 完成后与 RC assembly 完成后各取 `MatGetInfo(MAT_LOCAL)`，汇总 `mallocs/nz_used/nz_allocated` 的增量。这个版本 `aij.c:1159–1160` 在 SeqAIJ assembly 时把 pending `reallocs` 加进 `A->info.mallocs` 并清零，`MatGetInfo_SeqAIJ` 在 `2042` 只读取累计值；因此插入中尚未 assembly 的 `mallocs` 不能当作实时扩容计数。`MatGetInfo_MPIAIJ` 在 `1606–1650` 组合 A/B 的计数。它的 `memory` 字段在 SeqAIJ 中为 0，不能替代 RSS 或复制字节计量。

如果这些实测支持预分配不足，可研究一次构建 **FE 图 ∪ RC 外积图**：保留现有约束后的 global DOF 语义，每个 owned row 对合并后的列去重，再按真实列 ownership 分为 diagonal/off-diagonal 容量。候选可用显式 CSR/预分配矩阵来表达完整 union；不能简单把重复的 outlet 列数直接相加后宣称精确图，也不能直接替换原 DM 的 FE 部分。新实现需对同一 J/RHS、BC、约束 DOF、真残差原目标做小例和独立大例验证，再比较计时。

这些观测与图改造均未实现或部署。静态复杂度、native aggregate CPU/memory accounting 和原日志静默，不构成当前性能归因。
