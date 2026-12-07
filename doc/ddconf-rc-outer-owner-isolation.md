# RC 外层清理依赖与硬件 SDK 隔离

SDK001 的实际 RC 容量 preparation 在小证据阶段拒绝了旧 SDK002 的
`runtime_probe_common.py`。这是正确的指纹拒绝：SDK002 为 22432 B /
`ff27582f928a9daaf1e3fbd065c3bc284b9837c9695db11859bc44fd0834f1b6`；
SDK004 与受审 v4 APP 的 common 为 23035 B /
`4a5fd7ef65749b50a92b9ce48ec3c5eeb4f0ed01c7a45809dcf090862c17006d`。
旧 preparation、已发布 SDK001、原始四个资格关和所有 worker 均保持原样。

新 RC capacity/formal 外层先完整核验相应 SDK002/004 source-index 的所有
真实文件，但不把这些 SDK 的 worker/common/policy 导入当前解释器。
`rc_gate_policy.outer_owner` 只在尚未导入 canonical common 时，标准加载
注册 APP 的精确 common 路径和指纹，再加载已注册的清理 helper。已有其他
路径的同名模块直接拒绝，即使字节相同；不替换既有 `sys.modules` 对象。
这里的全局名注册仅属于首次标准 import，不是跨 SDK 切换模块的机制。

capacity 的原 SDK002 raw replay 在独立 Python 解释器中完成：

```text
mesh_capacity_gate.py _replay-probe --hardware-sdk SDK002 --directory CLOSED_PROBE --ranks P --nodes N
```

这是内部 metadata-only 入口，不执行 probe、MPI、原生查询、提交或数值程序。
子进程仍加载原 SDK002 common/policy 并调用原验证函数。父进程对命令、
有限 postprocess 预算、退出码、OwnedProcesses cleanup、完整 SDK 源闭包及
返回身份重核；失败子进程的自称成功输出不能被接受。新 RC execution 另存
`hardware_validation`，不把它混进原三条 hardware/main/auditor 命令计数。
finalize 复核该原始记录，并在新的派生文件中再次隔离重放。同一父解释器
中的已注册 common 始终不变。

legacy 请求继续采用原装载和原地 replay 路径。formal 的 SDK004 工作进程
仍由原命令在独立解释器启动；正式 runtime 审计继续读取原始证据，不借助
当前外层 common 代替 worker 身份。source/profile/cohort、四关 bundle、
CPU/库/unknown/performance 门槛、数学代码及预算均未放宽。

有限验证入口为 `verify/check-rc-outer-owner.py`。默认运行合成拒绝与装载
控制；显式 `--case` 可在已有真实外部 SDK 和已闭合 hardware-probe 上复核
实际装载与 P128/P256 replay。每个实际 case 必须独立新 Python 进程和新输出，
不能在一个解释器里把 legacy common 改成 RC common。它们不是新容量通过。
