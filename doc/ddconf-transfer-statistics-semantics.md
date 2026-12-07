# hand004 transfer 统计：当前含义与后续受控实验

这是对正在运行的 P128 hand004/job2187523 的只读统计/源码核查，**不是终态求解验收**。
原 monitor query018/native018 已独立下载重核；当时 native=RUNNING，尚无 linear 结果。
数值 APP4c、numerical f623、binary923、buildfb1、PETSc48均沿原冻结合同。对应四个
APP source 的完整 SHA 记录在同日 evidence JSON，且与本地读到的字节完全相同。

| 实测字段 | query018值 | 精确范围/解释 |
| --- | ---: | --- |
| fine_cells / fine_dofs | 37,563,960 / 23,151,328 | 全局 owned tet / fine global Vec自由DOF |
| coarse_cells / coarse_dofs | 156,679 / 71,611 | 全局 owned coarse tet / coarse global Vec自由DOF |
| owned_vertices | 7,183,990 | fine global-section owner且至少有一个自由DOF的P1顶点；不含重复halo |
| moved_vertices | 1,954,135 | 本地NEAREST使坐标位移>1e-12的唯一owner顶点，亦含本地无cell的待远程点；不是重分区迁移数 |
| queries | 2,277,189 | owner点×远端bbox候选rank的查询对数；同一点可多次、不保证有命中 |
| repaired | 868 | 按responder rank顺序，第一次收到严格重心包含回复后将位移置0的唯一点数 |
| unresolved | 1,953,267 | moved−repaired；不是独立几何域外分类 |
| snapped_vertices | 1,953,267 | 远程修复后仍保留位移>1e-12的同一owner点集 |
| max_snap | 0.2109188843 | 保留下来的本地owned+halo search NEAREST位移的全局最大；当前坐标单位cm |
| uncorrected_fine_rows | 362,970 | 已装配E中数值全零的全局自由代数行数；不是顶点数或fine essential行数 |

71,611有两个实际出口：`BenchMeshSignature` 中 `DMGetGlobalVector(coarse)`→`VecGetSize`
（`ns_exo_overlap_test.cxx:4923–4928`），以及 `CoarseMeshPCCreate` 中 `MatGetSize(E)` 的
列数（`centerline_pc.cxx:309–316`）。后续粗预算使用该实测值；4×顶点等静态上界不冒充
自由DOF。CL的7,665是另一个实际1D graph空间维度，不是中心线Steiner四面体空间。

`mesh_transfer.cxx:170–175` 用 `DMPlexGetPointGlobal` 的 start>=0、end>start 选择点。
PETSc `DMGetGlobalOffset_Private` 会扣掉约束DOF；因此通用意义并非“所有owned几何点”。
本RC算例每个P1顶点的pressure自由，实测计数恰为全部7,183,990个几何顶点。细网格
essential component由 `MeshVertexComponent` 返回−1，并在267–276跳过，不成为E的行；
粗约束component也返回−1，不成为E的列。当前实际命令未启用 coarse_skip_bc，日志为
`skip_bc no`；粗层保留 wall/inlet 边界约束。

零行来自 `MatFindZeroRows(E)`→`ISGetSize`，是分布式全局总数。PETSc接口的定义为全行
数值完全为0：包括无存储项和存储项全部恰0，不是容差意义上的“小行”。当前MPIAIJ
实现检查本地A/B两个块再组成全局IS；不是只看对角块。该数字覆盖所有自由u/p行，
没有日志级field细分，不能将其直接分配给pressure、速度、wall或outlet。粗边界约束
导致支撑列全被剔除是一个候选来源，尚未实际按field/几何位置分解。RAS仍覆盖fine
系统；单凭零行不能推出整个PC失效或迭代一定变差。

远程阶段：`mesh_transfer_remote.cxx:144–151` 对位移>1e-12点筛除自身rank，再按各rank
本地search bbox产生候选对。search含本地owned+halo cells。responder用REMOVE定位，
并以重心权 `128*eps + tolerance/max(longest,PETSC_SMALL)` 的slack复核；239–251只保留
第一次exact回复。因此查询对可因重叠halo重复，也可bbox命中却无tet包含。计数在259
以MPI_SUM归集；repair不会对同点重复加数。`unresolved=moved−repaired` 是算法统计，
即使查询所有候选rank，也不能替代独立全局几何包含oracle。

初次NEAREST位移来自本rank coarse owned+halo几何（`mesh_transfer.cxx:196–224`）；
所有远程exact都没修复时仍保留该本地候选。它**不是全局最短距离投影**，可随分区/
overlap变化。max_snap也不是表面Hausdorff误差、单元质量或流场误差。约27.19%的owner
顶点保留snap只说明这个分支触发，不能直接断言全局粗域不匹配或预测收敛。

request/response逻辑payload为63,761,292/245,936,412 B，合计309,697,704 B。
每query请求是3Real+1Int，本次28 B；每回复是4Real+(3+4×4)Int，本次108 B。即使
无命中也回复固定记录。bbox/count逻辑量另为780,288/65,024 B，按128×127计算，不含
self-copy、MPI算法开销或wire transport。comm_max=3.04586843s、total_max=3.10867656s
是各rank独立最大值，二者相减不是可加的compute时间；末尾统计reduce不在该计时内。
外层transfer21.75095s包括局部搜索、矩阵装配和零行查找等，ready929.28660s又包含
外层transfer；三个嵌套窗口不能重复求和。

## 下一组必要实验（仅设计，未执行）

1. **先区分算法支撑与真实几何。** 冻结原fine/coarse字节，用独立全局tet/boundary BVH
   做分块包含与距离oracle，记录近边界的容差带；按“本地exact / 远程repaired /
   unresolved但全局inside / 全局outside”分类。用同一coarse网格做P1/4再P128/256，
   按物理坐标比较选中支撑/非仿射coarse nodal mode和投影距离，不能只比较总数。
   若inside仍unresolved，先定位hash/几何容差；若outside才报告真实域外。未来global
   nearest可作独立算法消融，不能热改当前cohort或假称现路径已经global nearest。

2. **把几何与粗边界空间拆开。** 在小例上对同一PLC/tet分别保留与去掉coarse essential
   约束，按u/p和边界类别统计零E行、行范数、pressure常数/仿射再现与合法velocity
   modes。此项会改变粗自由DOF/RAP/因子预算，不能当单纯布点收益。未来需正式登记
   独立method/profile/结构参数和nullspace/真残差门槛，不靠额外flags覆盖现入口。

3. **Steiner实验用同一个3D CoarseMeshPC。** 普通内部点、中心线内部点、同点加约束边
   三组冻结完全相同PLC/labels及明确点数预算，先小几何完整输入/包含/质量验收，再做
   复杂patient。新增tets/automatic Steiner点及实际自由DOF都如实报告，不能因原始点数
   相同就声称相同coarse工作量。患者中心线segment需先证实整段在PLC内，端点inside
   不足以证明弯曲处整边inside；保留约束恢复失败、sliver和无收益反例。

4. **两种geometry panel分开。** 同PLC产生fine/coarse的exact-domain小panel用来验证
   再现性；真实fine与固定简化coarse PLC的panel用来研究边界近似。若PLC相同且tet化
   合法，改变内部点/边不会自动修复边界域差，理论outside集合应相同；统计若变化先查
   容差/搜索/表面是否被generator改变。不要把更少local snap直接当更好几何。

5. **预期与反例先写明。** 长细、曲率变化大、分叉密集处，中心线或混合布点可能更好
   表达轴向低频模式；全部点挤在轴上可能使径向流型、近壁梯度与单元质量更差，约束
   长边也可能制造sliver。可比较中心线内部预算比例0、1/2、1（三组等总点数）并冻结
   采样seed；这是待验证假设。计数/再现/零行/质量/全局几何距离与总建层/完整solve
   共同报告；RAS1次local与乘性2次local的工作预算仍按既定E7控制，不能把迭代差全
   归因粗空间。当前活run无KSP结论，不提供速度优势或Steiner优劣结论。

PETSc函数行号来自当前`software/petsc`候选树的 `MatFindNonzeroRows_MPIAIJ:203`、
`MatFindZeroRows:336`、`dmimpl.h:472`；库身份48cd已由实际build/runtime合同绑定，但
没有不可变历史完整source inventory，本说明不将当前source树冒充已完全证明的原构建树。
