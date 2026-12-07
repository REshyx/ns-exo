# CL/P128 首轮冻结线性作业：期限失败

`linear-p128-centerline-001`（原生作业 2187172）在原 7200 秒 solver child 期限到期后终止。原生终态为 FAILED（10001/job1），公共入口 exit=-15。原 SDK001 的一次性 finalize 返回 false；原始独立 auditor 分类为 `runtime_deadline`。所有原件及失败状态保留。

已经观测到 37563960 个四面体、23151328 个自由度，ready setup 为 769.799515115 秒；当前中心线方法是 3772 条图边、7665 个 DOF 的 1D 图粗空间。它不是中心线 Steiner 点四面体生成。ready 时最大 rank HWM 为 1311649792 字节，只代表该阶段。

原始末尾 timing 行为 IFunction 22.540 秒完成，随后 IJacobian begin。期限前没有完成的 Jacobian 时长、BENCH system、solve_start、linear、KSP reason 或独立真残差。因此本次只能判断 Jacobian 阶段的运行期限失败，不能判定 KSP 收敛失败、粗解器分解失败或拆分归因 FEM/RC 成本。失败耗时不能用于达标性能的 speedup 分母。

同 allocation 的前置 128-rank 硬件观察与显式 native-policy 资格曾通过；kernel cpuset 仍是 unknown。超时后主程序的最终 launch、options、PETSc log 和运行库闭包未完整保存，原 profile closure 也为 false。profile 前后字节相同、公共 source/input/cache/binary unchanged 为 true，不能替代主程序完整证据验收。

完整原件 917 个、11361255 字节已下载逐 SHA 核对。远端归档根为 `BASE/ddconf-formal-linear-evidence-20261120/cl128-2187172-deadline-001`；本机为 `work/performance-evidence/formal-cl128-2187172-deadline-001`，包含 flat 原件及 Windows/WSL resolver index。离线 22 项检查验证失败分类和原件一致性，不代表 PDE 验收通过。

冻结摘要、原终态、原 finalize 与原独立 auditor 分别保存于 `experiments/ddconf/evidence/20261120/cl128-linear-deadline-2187172.json` 及同目录三个 `cl128-2187172-*` 文件。没有重试、调大预算或更改 APP/正式 SDK/容差。
