# 编译进程退出与 procfs 竞态

统一候选 ac773dc 的独立 fresh FEM 构建在650秒上限内提前失败：旧 c878 本地进程跟踪器扫描一个已观察自有进程的 `/proc/PID/task` 时收到 `ProcessLookupError/ESRCH`。外层按原合同中止并清理，11.467s、cleanup通过；build receipt仍未完成、没有executable/依赖闭包，不能记为编译通过或源码编译错误。原独立目录 `ddconf-rc-registered-integrated-v2-dev-20261120` 的所有控制和部分build原件保留，不在原路径重编或回写结果。

新源码只在两个已存在的“procfs进程/线程消失”处理点把 `ProcessLookupError` 与 `FileNotFoundError` 一并处理，分别用于 task目录和每线程children文件。PID/start ticks检查、观察所有权、权限错误记录、其它I/O错误和最终清理门槛不变。修复同时应用到独立probe副本和streaming原实现，不修改任何冻结SDK004、旧APP或活作业。

新 `check-owned-process-exit-race.py` 直接编译两份源中的确切proc_identity/OwnedProcesses AST，隔离streaming模块的无关NetCDF依赖。它对旧ac773源精确重现两个ESRCH点，检查新源、ENOENT、EACCES、EIO与PID复用边界；Windows22检查通过。WSL24检查通过，另真实清理两个仅测试自有的跨session后代树，远程进程退出仍不作已验证。无MPI、原生job/query或observer。

新probe helper SHA为 `5d12a9ae02b1ab7c3dea5715331e216ee844547f95e39c3b66cde7ab653f7df2`。后续编译封装需显式选择和记录该新helper，不能只更新本地源码却继续用原冻结c878调用器，再把它称为已修复运行。新的外部SDK与source/index/build/执行闭包分别冻结；原失败不重标。
