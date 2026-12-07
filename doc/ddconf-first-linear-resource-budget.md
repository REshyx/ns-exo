# 首轮大规模 frozen-linear 与三步资源预算草稿

本稿评审固定 controlled 物理/容差下的 RAS、hand、centerline 首轮运行资源，不提交作业、不修改现有预算或源码。**P128 已通过的是 mesh 容量；矩阵、PC、WK、RAP、LU、真残差与三步结果均未测。P256 主应用容量仍待实测。**

## 实测锚点与候选上限

2186480 的独立 final 为 `capacity-p128-002/independent-observation-001/capacity-final-001.json`，SHA `f1023ba290e979b0937288df68501b6973de2f630189618c08ea6be425c663d4`。native、public、independent audit、controller 与 fresh finalize 全部通过。APP4c / numerical f623 / binary923 / PETSc48 不变。

| 对象 | P128 实测 | 口径 |
| --- | ---: | --- |
| tetrahedra / free DOF | 37,563,960 / 23,151,328 | 真正主应用计数 |
| ready setup | 821.586871 s | mesh 构造窗口，不含 PC/求解 |
| fine load/build/partition | 774.712945 s | PETSc 合并阶段，不能拆作纯 HDF5 时间 |
| hierarchy partition/overlap | 23.222425 s | parent；其中 fine overlap 23.196264 s 不可再相加 |
| FE/DS/BC/Gaux setup | 12.194679 s | 合并阶段 |
| inner launcher / public CLI / controller | 837.034145 / 898.584031 / 915.511410 s | 依次包含不同包装/哈希/观测成本 |
| complete rank HWM min / max / sum | 1,086,590,976 / 1,310,859,264 / 157,079,494,656 B | 进程历史峰值，不是同步 node RSS |
| native memory peak | 137965 | 保留 djob 原始单位与 aggregate 口径 |

128 rank 在 cn12108 完整观测同一 CPU class70156668/NEON 七库；effective kernel cpuset 仍 unknown，性能资格 false。最终 solver 必须独立完成 SDK4 同 allocation 的严格硬件、native 与 main CPU coverage 合同，不能借用本次 probe。

拟提交前由 root 固定以下有限 ceilings，**不是 ETA，也不保证收敛或内存足够**：

| 阶段 | launcher child | 整个 public CLI | native allocation |
| --- | ---: | ---: | ---: |
| 首次 frozen-linear | 7200 s | 8400 s | 9600 s |
| strict 三步候选 | 14400 s | 15600 s | 16800 s |

资源候选仍为每节点128 rank、每 rank core1/3072 MiB、exclusive、`UCX_TLS=tcp,sm,self`、固定 NEON profile。P128 为1节点；P256 为2节点，但其准入另等 P256 actual mesh 与最终 `[128,256]` 证书。原始 mesh 3600/4800/5400 上限及所有失败记录不改。

public 相对 child 的1200秒用于已存在的输入/证明/库身份检查及收尾；native 再留1200秒给 SDK4 strict probe、外侧 login observer 有界等待、bootstrap、audit 和清理。P128 本次 public CLI 比 inner launcher 多61.549886秒，只是一次观测，不是未来 I/O 上界。每次 public 仍有已核的 `3*(S+H)=19,877,541,990 B` 逻辑 digest 读取，不能按纯 MPI 时限安排整个 wrapper。

## 向量与稀疏矩阵的静态字节尺度

PETSc 为 real double / 32-bit PetscInt。一个 global fine Vec 至少有 `23,151,328*8=185,210,624 B` 的 scalar payload，理想均分 P128 为1,446,958 B/rank；这不含 halo、allocator 或对象开销，也不代表实际最大 ownership。

`BenchFrozenSystem`（`src/fem/ns_exo_overlap_test.cxx:4578`）在 `TSSetUp` 后显式保留 initial 与5个 duplicate Vec：`udot/rhs/step/probe/image`，合计至少1,111,263,744 B global payload。TS/SNES 已持有的其它对象不能假定不存在。`DMCreateMatrix(J)` 在 `BENCH system assembly_s` 计时开始前，故该计时**不包含矩阵预分配**；整个首个 `KSPSolve` 的 `BENCH frozen` 则包含其首次 PC setup/factor。

controlled 明确 GMRES(30)、right、ILU(1)。实际 pinned `gmres.c:57–64` 与 `gmresimpl.h:85`：`VEC_OFFSET=2`，普通 norm、非 preallocate 默认开始分配9个 long Vec；随迭代增长，默认 `nextra=0` 时最多34个 pointer capacity。其 payload 尺度分别为1,666,895,616 B 与6,297,161,216 B global；31个 Krylov basis 子集为5,741,529,344 B。**34不是必然的初始分配或所有成功求解的下界**，短迭代可少分配。局部 halo/work Vec、真残差检查和 SNES/TS history 另计。

`max_it=600` 是总迭代上限，GMRES会restart；不能因此按601个 full Vec估算驻留basis。

真正证书给出7,183,990 vertices、46,615,570 edges。仅体积 P1 四场标量耦合的完整 vertex-star 结构 envelope 为

```text
z_volume <= 16 * (V + 2E) = 1,606,642,080 entries
```

在 AIJ、每 entry 8-byte value + 4-byte column 的条件下，这一 coefficient/index 尺度为19,279,704,960 B global。约束、数值零可减少实际项；预分配、row pointers、off-diagonal maps、重分配和临时对象又增加内存。该式不是已测 `nz_used/nz_allocated`，也不覆盖 WK 或 RAP。TS/SNES 是否同时持有另一个 Jacobian/预分配对象，需要日志或实测核对，不能仅因显式 `KSPSetOperators(J,J)` 就假定全程只有一份矩阵。

## WK 是 mesh 容量没有覆盖的新增工作

`Run` 在 `ns_exo_overlap_test.cxx:5034` 附近明确 `benchPhase != BENCH_MESH` 才调用 `WkBuildStencils`。当前 RC + consistent Jacobian 不能在资源不足时静默关闭。

`WkBuildStencils:538` 为每个 outlet 建立局部 flux 向量，global owner contributions 后 `Allgatherv`，每 rank 都保存该 outlet 的 `globalDofs/globalWeights`。这部分每 rank 的全局支撑列表不会因 P128→P256 自动减半。`WkAddOutletJacobian:624` 对非零 tangent 的 outlet 显式逐 owned row 插入所有 global support columns，即 `tangent * w * w^T`，并关闭 new-nonzero allocation error；数学上低秩不等于当前实现只存低秩。

证书与 boundary.json 解析得到56个 outlet（ids68–123），共14,512个 boundary triangles、最大单出口440面。P1 支撑满足保守 `nGamma_s <= 9*F_s`，因每面至多3 vertices、每 vertex至多3 velocity components；约束与法向零分量会减小它。因此潜在 dense-entry 保守 envelope 为

```text
sum(nGamma_s^2) <= 81*sum(F_s^2) = 319,759,488
12-byte coefficient/index scale <= 3,837,113,856 B global
volume + WK envelope <= 1,926,401,568 entries
```

这是重复项合并前的保守结构模型，不是实测 nGamma/矩阵规模。row ownership 不均、MPI stash、容量增长和与其它对象重叠的峰值未知。它也不能证明所有 PETSc local count、MPI count 或 RAP 中间量都不会溢出。

## ILU、手工粗网格与1D粗空间

`-pc_asm_dm_subdomains`/restrict + ILU(1) 会引入 ASM submatrix、scatter/work vectors 和 local symbolic/numeric factors。其外层 DOF/halo、ordering 与 level-1 fill 是新的未知量；fill estimate 不是硬上界。WK 的非局部 dense coupling 也会改变局部子矩阵与因子结构。不能把21.53 GiB global matrix payload 理想均分后，直接认定每 rank剩余内存足够。

hand coarse 只读取13,960,420 B 文件的 NetCDF header，得59,863 nodes /156,679 TET。P1 四场的无约束维数上界239,452；**actual constrained coarse DOF 尚未建层测量**。`CoarseMeshPCCreate`（`centerline_pc.cxx:294`）先生成 P；当前 TET4/P1 每个 fine row至多4个粗顶点同 component 支撑，entry payload 尺度至多1,111,263,744 B global，另有 row pointers/maps/临时 buffers。remote exact-support fallback 还可能产生 bbox candidates/Alltoallv 发送、响应及重复候选内存，必须保留 queries/bytes/unresolved/projection 记录。

其 PC setup（`centerline_pc.cxx:1141`）先 setup local ASM/ILU，再调用 `MatGalerkin(E,P,E)` 和 coarse MUMPS LU。因此 local factors、Galerkin intermediates、coarse matrix 与 factor 可以同时在内存；不能分别以峰值相加前的“会释放”假设抵消它们。239452维的纯 dense values 尺度已达458,698,082,432 B，**这不是实际填充预测**，只说明“小粗空间”不足以从维数证明容量；真实 RAP/fill/分布需要实际值。

hand 的默认 coarse solver **并非串行 LU 或每 rank 一份冗余 factor**。`CoarseMeshPCCreate` 使用 fine 的全 MPI communicator，P 的列 ownership来自分布式 coarse DM；`ClSetCoarseSolver:269` 明确 PREONLY+PCLU+MUMPS，再应用 `coarse_` 前缀选项。当前 controlled 没有 `coarse_pc_type`、`coarse_factor_solver` 或 MUMPS OpenMP-rank grouping override；该实现没有 PCREDUNDANT、MatCreateRedundantMatrix 或 COMM_SELF coarse KSP。

实际 pinned PETSc `src/mat/impls/aij/mpi/mumps/impl/imumps.c`（SHA `ca9fec7f96687c936026d4b24d46f7f6f05793045e13838f0f6022416717fa7c`）给出：无显式 `-mat_mumps_use_omp_threads` 时使用原 matrix communicator（2660–2677），host参与 factor/solve（2679）；MPI size>1默认 ICNTL(18)=3分布式 assembled input、ICNTL(21)=1分布式 solution（2705–2710）。LU为 nonsymmetric `sym=0`（3827）。这是全 communicator 的 parallel MUMPS 接口，不是复制整套 coarse factor到每 rank。**并行接口不证明 frontal memory/analysis/ordering均匀**；ICNTL(28)在此处保留 MUMPS初始化值并接受选项覆盖，当前没有大 hand 的 runtime view，不能宣称 parallel ordering或 root峰值已验证。

patient graph203,482 B，4 inlet/56 outlet，3773 vertices/3772 segments。按 pinned `ClBuildDofs:126` 的整数 BFS 与 junction-leg split 静态复刻得到 `n_u=3892`、pressure3773、`ncl=7665`（3 basin bridges）。这是 source-derived allocation dimension，非一次新的 FE/粗因子测量。默认1D采用独立 Stokes算子，不做 Galerkin；矩阵输入行布局集中rank0，`ClSetCoarseSolver:269` 默认 PREONLY+LU/MUMPS，不能未经实测声称因子均匀分布。

1D 的 rank0 input行布局也**不能推断为 root-only factor**：它仍创建全 communicator的 MATAIJ/MUMPS，适用上面的 MPI 输入/求解规则。它集中的是原始 sparse input行，不是强制复制或串行化整个 factor。

`CenterlinePCSetupTransfer:931` 默认 BVH 搜索，构造不同的 E 和 Rt，each fine row至多2个 coarse endpoint scalar entries；每个 transfer entry payload envelope 555,631,872 B global，另有指针/maps/预分配。1D coarse 7665维的 dense values 尺度470,017,800 B，实际算子稀疏，MUMPS工作区/fill仍另计。

默认 multiplicative cycle复用同一个 inner ILU 做 pre/post 两次 apply（`CenterlinePCApply:1257`）。未设置 `-bench_post_ilu_levels` 时没有第二份独立 ILU，但有 fineResidual/ywork 等额外 Vec；单纯因为“两次平滑”而把因子内存乘2不正确。若以后研究独立 post smoother，那是另一个显式实验合同与额外因子峰值。

## hand 的资源决策与独立诊断备选

3 GiB减去实测 maxrank mesh HWM，算术差为1,910,366,208 B，约1.779 GiB/rank。**这不是保证可用的 headroom**：mesh peak与 algebra对象的生命周期、coarse ownership/fill、frontal imbalance及allocator余量不同。239,452只是无约束上界；实际 coarse velocity边界剔除后维数可能低很多，但当前没有 coarse section，不能以猜测缩小它来授予容量。

源码没有显示默认 root-only factor，故无需凭这条误判直接改变正式共同配置。RAS与graph可在严格资格后先尝试原3 GiB/rank；hand若按同配置独立尝试，失败单独保留，不能用未测的 coarse维数或头部文件大小保证其fit。以下只作为**后续单独命名、root重新审查的资源诊断**，现在不执行，也不与正式12项混池：

| 备选 | 每节点资源 | 条件与限制 |
| --- | --- | --- |
| P128 1×128，3456 MiB/rank | 442368 MiB/node | 小幅增加384 MiB/rank，低于450000保守ceiling；需实际资源/available核查，仍不保证 LU峰值 |
| P128 2×64，6144 MiB/rank | 393216 MiB/node | same P/physics/controls，增加每rank内存；改变host shape，必须新容量/严格硬件与layout合同，当前128-rank/node控制器和资格不能冒用 |
| P256 2×128，3072 MiB/rank | 393216 MiB/node | 已在主设计中，但须等P256 actual mesh/final证书；fine algebra分摊可能下降，BC/WK replica部分不会减半 |

P128单节点4096 MiB/rank会请求524288 MiB，超过450000 ordinary-memory guard，不能因物理内存565 GiB就这样提交。原 linear7200/public8400/native9600 与 TS候选14400/15600/16800也不因此自动扩大。若未来确证 MUMPS analysis/frontal内存问题，先用实际 `coarse_` view/INFO指标定位；不静默换 solver、ordering或物理/容差。

## 提交前与失败后的判别

1. 先完成 C 的真实小 P4 strict probe→public linear→独立 audit 链；大运行仍要求最终同一 `[128,256]` certificate、相同 frozen physics/controls 与当次严格 CPU/库/native/main coverage。
2. P128 本次 mesh通过不授予 P256 主容量；其固定128-rank/node的 BC全副本和 WK全局支撑仍按每 rank保留，不能把所有内存估算简单除2。
3. `ready` 前新增 WK/transfer，`ready` 之后但 `BENCH system` 之前还有 TS setup/Vec和matrix preallocation；缺 system不能一概归因KSP失败。`BENCH system` 才表示首冻结 IFunction/IJacobian/probe完成。

   准确的前后关系是：Run在 `ready` 前已做 WK stencils与coarse transfer/1D sparse operator；SolveNS与BenchFrozenSystem在 `ready` 后才有 TS/Vec/J及装配。public `phase=setup` 在Run:5056跳过SolveNS，**不覆盖 fine Jacobian、local ILU、Galerkin RAP或 coarse MUMPS factor**，不能用它作factor容量准入。
4. 首次 `BENCH frozen` 含 setup与factor；记录 assembly、transfer、coarse_factor、ASM outer/inner size、迭代与原 target真残差。仅有 setup/若干iteration或超时不能做 speedup。
5. 三步仍要求 accepted3/rejected0/t=.003、正常 TS、全部原 KSP target与SNES验收。BDF2半步startup涉及4次SNESSolve；可能有多次Newton/线搜索/Jacobian/PC刷新，14400不是按一次linear乘2即可保证的时间。
6. 保留全过程阶段与最终 process HWM/native memory、实际 Mat/PC日志和失败callstack。若不能在7200/14400内完成、OOM、MUMPS/ILU失败或真残差不达标，按原配置保留失败；不自动改物理、ILU fill、coarse策略、容差或预算。

目前结论只支持“候选3 GiB/rank与有限时限值得在严格门槛后尝试”。它不是 PDE 可装下、可收敛或可扩展的证明。
