# P128/P256 结果的独立数值审计

`experiments/ddconf/numerics/large_run_audit.py` 只读结果，不启动 MPI、不导出大矩阵、不修改 `run.py` 或 FEM。它独立解析 `solve.log` 的 BENCH 数值、`options.txt`、实际 launcher argv 与小 proof JSON，不调用公共入口的 acceptance 函数。

正式预期矩阵可用 `numerics/large_batch_audit.py --plan ABS_PLAN.json --output NEW.json`，完整最小合同、source/view scope 与严格 SNES 门槛见 [批量执行合同](ddconf-large-audit-execution-contract.md)。缺失行、错误身份和复制的同一 launch 保留，不能作为完整矩阵或新 repeat。

```bash
python3 experiments/ddconf/numerics/large_run_audit.py \
  --run-dirs /absolute/P128-run /absolute/P256-run \
  --scaling-layout 128:1x128 --scaling-layout 256:2x128 \
  --output /absolute/new-audit.json
```

布局是预声明设计，必须与实际 rank records 的节点形状相同；不能靠请求值证明实际 P。不同形状仍不合并为同布局重复计时。没有声明时，不自动把跨节点数量变化当成已审扩展设计。实际 PM/transport 环境缺失或不一致时保留 unknown/不同 cohort，不据此合并时间。此环境快照不证明 UCX 最终 wire transport。

## 分层验收

- **构造**：必须实际打印正的 fine cells/free DOF、有限非负的 ready 窗口。只通过这一层不表示线性或积分成功；提前超时没有 DOF 时仍为未知。
- **冻结线性**：恰有一个冻结 system/solve，实际 KSP 原 profile 容差明确；对每个 `BENCH linear` 从本次 `rhs_norm` 重算 `max(atol, rtol*rhs_norm)`，检查真残差、显示 target、真相对残差、合法收敛原因和原 iteration cap。`CONVERGED_ITS` 不能充当线性收敛。还核冻结组装 RHS norm 与监测 RHS norm 一致。
- **三步积分**：除每次 KSP 都过原 frozen profile 门槛外，必须实际 `accepted==3`、`rejected==0`、正常 TS reason、有限解范数及 `time==t0+3*dt`，固定 `ts_adapt_type=none`。当前受审 fresh BDF2/dt=.001/t0=0 源和实际 PETSc 协议还核全部 SNES norm reasons（startup 至少四条，不硬等三条）、SNES 迭代和与 outer KSP 迭代和，缺行、DIVERGED、ITS/USER 均拒绝。冻结记录不能升格为积分完成。若启用 SNES Eisenstat–Walker 动态 KSP 容差而没有逐 solve 容差证据，明确拒绝按 profile 推断，不放宽验收。

原 run/result 的 passed 状态保留，失败行不会被删除。文本 transport/OOM 诊断只对失败行分类，不把正常完成日志中的 warning 改成失败。deadline、内存、transport、构造未完、KSP 不收敛/真残差失败、TS 未完成与 provenance 不完整分别标记；失败耗时保留诊断，但不作时间比值分母。

## 跨 P 比较的两层时间比

先要求同实际 source commit、数值源码集合、binary/build receipt、PETSc/config 内容身份与其他 ldd 路径、fine cache/原 BC source/最终 schema2 admission、完整边界输入与实际 physics 配置。HDF5 必须有本文件实际 P-reader execution，不能用 P4 的 proof 放行 P128。生成几何、输入格式、物理窗口或 source 不一致的行不自动比较。

同 fine problem、方法 policy、预声明 runtime 设计且两行均成功时，可给 **policy-level observed phase-time ratio**；实际 coarse cells/DOF 的变化和几何身份未知会同时列出。这只比较该构造/求解 policy，不推出粗空间相同。

**same coarse geometry and counts ratio** 还要求实际粗单元/DOF 与粗空间几何身份相同。对应主字段 `same_coarse_geometry_and_counts_time_ratio`；旧 strict same-coarse-work 字段是 deprecated 别名，仅指几何/全局维数与计数，不能称相同 transfer/RAP 或相同粗校正算子。RAS 没有粗空间；手工粗网格可用同一个输入 mesh hash 证明形状身份，snap>0 另标 possible partition-dependent fallback。当前 CL 是读取图文件的 **1D graph 粗空间**，其身份可由 graph 的 bytes/SHA 和实际 operator、velocity basis、pressure support、search 及有效参数核定；它没有生成 Steiner 四面体网格。MMG 未导出生成几何 hash 时仍为 unknown；同 DOF 不能证明同粗几何，该比值为 null。CL 缺失实际模式/计数日志时也保留 unknown，不用默认参数补证。

CL 使用实际 graph segment 数和 `BENCH transfer coarse_dofs` 作为工作量，显式标为 `graph_segments_and_1d_dofs`。`BENCH mesh` 在 1D 粗空间构造前运行，故其 coarse cells/DOF=0/0 只表示没有 3D coarse DM，不能当作 1D 粗空间大小；原值保留为诊断。跨 P 的 graph segment/1D DOF 必须相同，且全部物理、profile 与实际布局门槛通过，才能给严格比值。

源依据为 `src/fem/centerline_pc.cxx`：`ClLoadGraph`（63 行起）读取坐标、半径、segments 和 terminals；`ClBuildDofs`（126 行起）定向并在分叉腿处分配速度自由度；`CenterlinePCCreate`（873 行起）选择并打印实际模式，默认非 Galerkin 1D Stokes、beta=0；`CenterlinePCSetupTransfer`（931 行起）按选定 nodal/segment 速度基函数及 disk/lumen 压力支撑建传递并打印真实粗 DOF（1081 行）。`src/fem/ns_exo_overlap_test.cxx:4895` 的 `BenchMeshSignature` 只统计 DMPlex。公共 `run.py:590` 对 centerline 传 graph 与 full-pressure；这些源定义与实际运行日志一起作为身份依据。PLC+中心线 Steiner 点的受约束 tetra 构造属于后续 E6。

冻结线性主时间用完整 `BENCH frozen.wall_s`，包含实际 PC/setup-on-blocks；`BENCH linear.wall_s` 总和仅为监测窗口诊断，不跨方法称统一纯 iteration 成本。构造使用原 ready 窗口，积分使用 TSSolve 窗口，三种 scope 不混用。跨 P 的 fine layout、ASM 分区和随机 Jacobian-probe norm 只保留诊断，不要求硬等；随机 probe 向量本身可能随分区变化。

## 小例演示及边界

已用真实 job `2182987` 的 mesh-cache、frozen-exodus、frozen-cache 三份结果演示。真实三步大例结果尚未产生；verify 中三步正例与失败反例均明确标为 synthetic fixture，不能作为 P128/P256 成功证据。

补正又用 job `2183332` 的真实 mesh/frozen 归档复核了原 15 类审计反例；用原 y30 centerline 实际 log/run/options 核得 76 nodes、75 segments、154 个 1D DOF 和 graph `f7b9e24a...`，对应 FEM 源文件与原 build inventory 字节相同。`verify/check-centerline-audit-identity.py` 另外检查 16 类小 metadata 对照和 8 项显式 synthetic 扩展布局/粗工作量控制，不启动 MPI；这不是新 P128/P256 执行。

Windows 原始归档可用 `--archive-index /absolute/hash-index.json` 映射原远程 proof 路径。审计会重 hash 小 metadata/proof；大型 mesh/library 的 pre/post 身份取自已捕获证据，不在每次审计重复扫描所有大文件，也不声称证明完整大 J 相等。JSON 输出同时记录所读文件与审计脚本 SHA。

退出码 0 表示所选 run 全部通过；1 表示至少一行未通过，完整报告仍写入新文件。不要以删除失败行或覆盖旧 audit 的方式取得退出码 0。
