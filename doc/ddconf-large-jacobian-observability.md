# 大规模 IJacobian 装配：只读可观测性与复杂度研究

本研究绑定 APP4c 的 `src/fem/ns_exo_overlap_test.cxx`，SHA256 为 `36d297eb717af8a4e3b279fd7ea0b8516c83778dc65a01a1fd0cfc95920f71cf`。已从冻结 APP 读取原件，并与本次文档分支逐字节核对；该文件属于已审数值源码集合 `f623735c2cf65f4f2ef41fa40f12265afd29e04089b8c041fe6ac945d6f374c6`。下列行号只适用于这个源码版本。

观察对象是正式 P128 RAS 线性作业 `2187146`。2026-11-20 03:05:43 UTC 截取的活动日志前缀包含：37,563,960 个 fine cells、23,151,328 个实际 free DOF、零 coarse cells/DOF、56 个 RC outlets，以及 `IJacobian begin`，尚无对应结束消息。前缀保留了 `IFunction 21.528s` 和 `ready setup_s=748.364318170`。这些记录不构成 Jacobian、PC/KSP 或真残差成功验收。后续终态由原始 run、原 SDK finalizer 和独立 audit 决定。

源文件、活动前缀快照和计算输入的指纹见[紧凑证据](../experiments/ddconf/evidence/20261120/large-ijacobian-observability-source36d.json)。活动前缀的 SHA 只绑定该次截取的字节，不是完成日志的指纹。本研究没有修改活动源码、参数、时限或调度状态。

## 当前日志能区分的层次

| 源码位置 | 已有行为 | 观察边界 |
| --- | --- | --- |
| `LoggedIJacobian:4408`，begin 在 `4419` | begin 后执行 barrier、WK 更新、体 FEM Jacobian、RC Jacobian，最后再 barrier 并打印结束耗时 | 静默期间无法定位到 FEM、RC、矩阵 assembly 或 barrier |
| `WkUpdateFromLocal:721` | 每个出口计算流量/导数并进行一次 2 标量 Allreduce | 56 个出口的更新位于同一个 IJacobian 时间窗口内 |
| `DMPlexTSComputeIJacobianFEM:4430` | PETSc 体 FEM 装配 | 当前没有单独的 begin/end |
| `WkAddOutletJacobian:624`，调用在 `4432` | 插入每个出口的外积，循环结束后进行一次 `MatAssemblyBegin/End` | 没有逐出口尺寸、插入耗时或重分配计数 |
| `BenchFrozenSystem:4578`，调用在 `4604` | 当前线性冻结路径传入同一个 `J,J` | 该路径只向这个矩阵添加一次 RC 项；一般 `Jac != JacP` 路径允许分别添加 |
| `BENCH system:4613`，`solve_start:4634` | 完成 J/RHS 和随机 probe 后进入 `KSPSolve` | `ready` 与这两条消息之间仍有实际装配工作 |
| `KSPMonitorTimed:4450`，`BenchLinearEnd:4537` | 迭代 0–2 及其后每 10 步打印；post-solve 计算真残差 | `BENCH linear` 才包含 reason、真实残差、原 target 与 passed |

`BenchmarkReportASM` 在首个 post-solve 的 `4567` 行调用。因此，在求解前没有看到 ASM 报告，不能据此断言 PC setup 尚未发生。`BENCH frozen wall_s` 包围整个 `KSPSolve`；`BENCH linear wall_s` 来自 pre/post hook 的计时窗口，两个口径应分别保留。

`IJacobian begin` 打印在入口 barrier 之前，结束耗时的起点在该 barrier 之后；静默窗口还包含入口等待。没有子阶段消息时，无法从总 CPU 增长、桶号或日志不增长推断具体瓶颈及完成比例。

## 两个计算贡献上界

下列数值是源码与已验网格推导的保守上界，均不是实测 nnz、malloc 次数、flops、耗时或已确认的性能瓶颈。

当前 3D TET4 的 P1 速度有 3 个分量，P1 压力有 1 个分量。一个未约束单元最多有 `4 × (3+1) = 16` 个局部自由度。对一个矩阵的一次体装配，按完整 `16 × 16` 局部块计，至多有

```text
256 × 37,563,960 = 9,616,373,760
```

个标量单元矩阵位置参与累加。边界约束、为零的耦合及共享位置的合并会减少实际插入或最终存储。这个计算没有统计 quadrature 内的运算、稳定化张量工作、额外矩阵或边界项，不能转换成内存、nnz 或时间预测。

RC stencil 在 `WkBuildStencils:534` 中建立：先累积 owned outlet faces 的通量权重，收集非零 free velocity DOF，再 Allgather/Allgatherv 每个出口的稀疏支持。`Windkessel ... consistent outlet Jacobian` 和 `ready` 已打印，说明这次 stencil 建立阶段已经结束。

记出口 `k` 的实际非零 free velocity 支持为 `m_k`。`WkAddOutletJacobian` 遍历本 rank 拥有的行，每行插入该出口的全部 `m_k` 列；全球一次矩阵添加的标量贡献复杂度为 `O(sum(m_k²))`。它不是对全局 23,151,328 个自由度做平方。当前没有打印 `m_k`。

已完成的全量物理网格证明给出 FaceSet 68–123 的 56 个出口，共 14,512 个三角面，单出口范围 156–440，`sum(F_k²)=3,947,648`。P1 每三角面至多 3 个顶点、每顶点 3 个速度分量，所以即使不利用顶点共享、约束和零权重，也有 `m_k ≤ 9F_k`，进而

```text
sum(m_k²) ≤ 81 × sum(F_k²) = 319,759,488
```

个 RC 外积标量贡献。实际非零 free stencil 可以明显更小。该上界与上面的 9.616B 都不代表最终 nnz；两者的条目数量也不能直接比较耗时。

`WkAddOutletJacobian` 显式关闭 `MAT_NEW_NONZERO_ALLOCATION_ERR`。出口稠密支持可能超出普通局部体单元的邻接图，存在新增图填充及动态分配的成本风险。当前没有 `MatInfo.mallocs` 或分段时间，无法据此归因当前静默阶段。

## 已排除的一种复杂度猜测

`StabPrecomputeMetrics:1045` 在离散化 setup 阶段为当前 DM 建立 cellwise P0 auxiliary tensor；`StabLookupMetric:1123` 只读取、校验当前 cell 的 9 个 auxiliary 标量。它没有按体积查找、按坐标搜索或逐回调扫描全部 cells。

仅按 owned cells 的 9 个 double 计算，tensor 数据为 `9 × 8 × 37,563,960 = 2,704,605,120` 字节，全局约 2.52 GiB；实际还含 ghost、auxiliary DM 及其他开销。这个计算不是当前 RSS，也不排除 PETSc auxiliary integration 本身的成本。

## 若终态证明需要进一步区分成本

是否启动仪表化由原作业的实际终态决定。候选最小观测是在独立源码和新 cohort 中，分开记录 WK 更新、体 FEM、RC 插入及其 matrix assembly 的 begin/end 与 rank elapsed min/max；只记录全局汇总，不逐 cell 打印。同步记录 `sum/max(m_k)`、`sum(m_k²)` 及整个矩阵的 `MatInfo.mallocs/nz_used/nz_allocated`，才能检验填充和分配假设。

现有 Jacobian 结构诊断在 `3886` 起创建四个子矩阵，再求信息和范数，可能引入额外分配和扫描，不宜直接当作低影响的第一步进度仪表。新仪表也会改变计时口径，必须单列版本与 overhead。是否进一步研究图预分配或低秩表示，应依据这些实测，并继续验证相同物理 J/RHS 与原真残差目标。

以上接口尚未实现或部署；原 `2187146` 的 source、参数、子进程及 native 时限保持原样。
