# 修复单元稳定化度量后的生产 consumer 小门槛

`experiments/ddconf/numerics/stabilized_consumer_validation.py` 只准备和执行新数值
源码的小型 consumer，不提交调度作业。其数学源码必须是独立审查过的
`f623735c2cf65f4f2ef41fa40f12265afd29e04089b8c041fe6ac945d6f374c6`；
APP commit、实际 binary 和实际 PETSc 另由四项明确 cohort 声明绑定。
这不是 P128/P256 成功，也不把已登记的 TS 源码协议当成实际 PDE 通过。

复用与新执行的范围分开：

| 层次 | 本轮证据 |
| --- | --- |
| 小输入/存储身份 | 固定 C5 gate 中 indexed/reuse generation 与 schema2 admission，同字节复制 y30 HDF5；原实际 reader 集合为 `[1,2,4]`，不再生成或流式重读 |
| 原始入口完整性 | 新执行 `input_audit.py --check-inlets`，检查所有受保护入口查询坐标与原字段 finite/exact |
| 出口与压力语义 | 新 public `e0-nullspace`，stabilized P1-P1 box 上 traction、Dirichlet、RC 三种出口模型；不是三个物理出口 |
| BC 数据源路径 | 新执行 Exo 默认源和 cache 显式 `bc_source_mesh` 两个 `bc_audit_only`，比较 BC/WK 签名；该路径不加载拓扑 |
| 生产物理系统 | 新执行两种存储的 public E3/controlled/RAS 冻结求解，导出本轮 J/RHS/step 和物理 DOF，分别独立审计原 target/合法 KSP reason |
| 稳定化导数 | 两个新生产冻结运行均显式记录 `-check_jacobian_direction`；使用原 `h=1e-6`，严格 `relative < 1e-7`（沿用 `verify/check-ablation-sampling.py`），并要求四个数 finite、FD 范数正与打印比值一致 |
| 系统等价与交叉残差 | 原 `compare_frozen.py`，物理 DOF 重排后 J/RHS `rtol=1e-11, atol=1e-12`；两项 own、两项 cross 真残差均按原 controlled target，不要求近似 Krylov step 逐值相同 |

旧 C5 consumer 的 J/RHS/求解结果不读取、不填入新成功行。旧输入 admission
只是先决条件。`BcDataVerifyMeshCoords` 另保留实际 checked/mismatches/rank；
它最多抽样 rank0 的 20 个 local vertices，0 mismatch 不能推广为全局边界验证。
若实际抽样报告 mismatch，本独立 consumer gate 拒收。没有该可选行保持未知。

准备命令（APP 与四项声明必须是根审定的 fresh source/build）：

```text
python experiments/ddconf/numerics/stabilized_consumer_validation.py prepare \
  --project APP --expected-cohort REVIEWED_COHORT.json \
  --geometry-gate IMMUTABLE_C5/backend-gate.json --geometry-gate-sha256 REVIEWED_SHA \
  --output APP/runs/ddconf-stabilized-consumer/prepare-001 --campaign metric-consumer-001
```

准备阶段先完整导入 OwnedProcesses/netCDF 依赖，核真实 build receipt、数值
源码、执行 binary/库；再调用实际 APP 的两条 public `dry-run` 并保存完整
command/preview。另外保存两个 BC-only argv 和 public tool 的完整命令展开
（该 tool 预览只展开命令，明确 `executed=false`）。所有相关小 proof、输入、
controller、import、build 在执行前后重核 SHA。controlled profile 不修改。

审查 preparation 及原生 submission preview 后，在唯一小 allocation 内运行：

```text
python SDK/experiments/ddconf/numerics/stabilized_consumer_validation.py run \
  --preparation APP/runs/ddconf-stabilized-consumer/prepare-001/preparation.json
```

资源：独占 1 node、4 ranks、每 rank 2048 MiB、1800 秒，显式
`UCX_TLS=tcp,sm,self`。七个实际 MPI child 分别为三项出口诊断、两项 BC-only、
两项 frozen。既有诊断每 child 300 秒；BC-only 外层 125 秒、public frozen
内层 180/外层 205 秒；总 controller 1700 秒留调度收尾预算。超时只清理该
controller 所有的本地后代，远端 rank/native 终态仍须原生证据独立收尾。
失败行与所有已生成 raw 保留，后一个计划 consumer 仍尝试执行；不自动更改
格式、容差、出口或 profile。

本门槛不单独证明九个 weak-form 回调的所有状态导数，也不证明三步积分。
每单元 aux identity/等体积与 empty/ghost 的 helper gate、这里的实际生产
冻结系统、以及由另一公共 controller 执行的六组真实三步 TS 是三层证据。
没有新观测之前均保持待执行，不能用任何旧 consumer 填补。

本地有界控制器反例：`python verify/check-stabilized-consumer-gate.py`。
它只验证 metadata、命令与严格数值解析，不冒充实际 PETSc 运行。

首轮 `2185605` 的七个实际 MPI child 均以 0 正常结束，但 `afb967b`
controller 错把 WK 子记录要求为独立 `WK_AUDIT` 前缀，实际编译源输出
`BC_AUDIT wk`，因此原 native job/consumer-gate 均为 **FAILED**，完整保留。
`derived-readonly-001` 对现成导出的事后只读审计通过：两份生产 RC 方向导数、
J/RHS 物理重排、四项 own/cross 真残差和三种出口矩阵诊断均通过原门槛；
这不把原 native 终态改为通过。精确原始证据见
`experiments/ddconf/evidence/20261120/stabilized-consumer-attempt-001.json`。

后续控制器按两个实际源文件的 literal 识别 `BC_AUDIT wk`，并检查固定
y30 的完整 inlet/wall/两 outlet/模型/两 WK 七行，有限参数、唯一角色和两存储
签名一致。`verify/fixtures/stabilized-consumer-2185605-bc-signatures.json` 保存
本次真实日志摘录及完整 raw/source SHA；负例包含缺 WK、旧错误前缀、重复
出口、非有限/负 C、坏 profile、改 waveform/角色及两源不一致。fresh gate002
必须使用新 SDK、新 campaign/preparation/output，重跑完整七个 consumer；
不得回填首轮结果。

第二轮 `2185701` 在 `cn12091` 的七个 MPI child 也均正常结束，完整 inlet、
BC 签名和数值检查通过，但严格库身份审计发现 build 的六项 KML NEON 路径
被节点上的 SVE512/SME 路径替代，故 native/controller 继续 **FAILED**。
`derived-readonly-002` 保持 `passed=false`、`numerical_checks_passed=true`、
`complete_runtime_provenance_passed=false`；事后 CSR 比较不替代运行库门槛。
PETSc 本体的相同 SHA 不证明其他库相同。补充读取的 KML SHA 明确属于当前
login 可读共享路径，并非原运行每个 rank 的历史 dladdr/内容 SHA。
证据保存在 `experiments/ddconf/evidence/20261120/stabilized-consumer-attempt-002.json`。
第三轮预定使用同一不可变 SDK8c/APP4c、同数学参数，只将 native node-list
明确为先前实际使用 NEON 的 `cn12162`，并保留新的 campaign/目录与只读
`dnode` 资源池状态证明；提交前仍须根审查，不保证未来运行库自动相等。

第三轮 `2185741` 实际在 `cn12162` 运行，七个 MPI child 正常结束，但仍选择
SVE512/SME，完整 provenance 因同六项 KML 路径差异拒收。因此节点名或
`72F5` 型号均不能当作 NEON/同硬件证明；失败及全部 raw 保留在
`stabilized-consumer-attempt-003.json`。独立 CSR 重算数值通过也不改变其失败。

第四轮 `2185813` 使用独立固定 NEON profile，原 APP4c/SDK8c/所有数学参数
不变，实际在 `cn12091` 完整 **SUCCEEDED**。七项 MPI、两项原 profile 独立
审计、三出口矩阵诊断、完整入口、两项生产 RC 方向导数、J/RHS 与四项
own/cross 原 target 真残差均通过；profile 前后 SHA 和 consumer/bootstrap
exit code 也闭合。离线重读253份原始文件，重新构造4432物理 DOF的 CSR，
J 最大误差 `1.3322676295501878e-15`、RHS误差0、四真残差全部满足原门槛，
七个捕获的完整 ldd 路径映射均匹配 build。证据为
`stabilized-consumer-attempt-004.json`。这只给该小正确性/固定库 profile
计算资格，不证明同 CPU 类、每个 rank 的历史 KML 内容 SHA、大 PDE 或提速。
后续正式性能分组仍须独立 bound-CPU/per-host 库 witness。
