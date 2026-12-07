# Dawn f623 构建与小门槛预案

本次只完成隔离 fresh 编译、当前 login loader 身份和 Slurm 候选预览，**没有执行 MPI rank、提交作业或建立 Dawn 新 PDE 成功结论**。通过现有 SSH master 连接，原 canonical 仍为 `a913c2a89d3e18aaf521ad358b4587c86534b18d`、clean；原冻结目录未改。

新目录为 `/work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo-ddconf-stabmetric-20261120/ns-exo`，branch `codex/ddconf-stabmetric-dawn-20261120`，HEAD `4c6568e0f26e07753e51864671a60892e298b376`。使用已有 66202-byte bundle（SHA `facd41aa…`）和 canonical Git objects 做 shared/no-checkout clone，再 sparse 检出小源码/y30 输入；没有复制 patient/37M。最终按不跟随 symlink 的 tracked-entry 统计为 297 项、4071275 bytes。该 clone 依赖 canonical 的共享 Git objects，工作区独立。

## 已测构建身份

Git 实际为 1.8.3.1，操作使用 cwd，未用 `git -C/switch`。Python 明确为 `/work1/siat_crl_2/SHYX/SoftWare/miniconda3/bin/python`。构建前设 canonical `baseline/petsc` 与 `PETSC_ARCH=arch-linux-c-release-plex`，再 source 新目录的 `dawn-env.sh`；`build.py --jobs 2` 强制 fresh make。

| 项目 | 结果/身份 |
| --- | --- |
| 数值源码集合 | 精确 `f623735c2cf65f4f2ef41fa40f12265afd29e04089b8c041fe6ac945d6f374c6` |
| fresh `ns_fem` | PASS，650776 bytes，SHA `975d48bb3956bcfaa5cadf18c1821e5e36c34f7c74976743982d3471160e7f98` |
| new helper | 仅 compile PASS，671832 bytes，SHA `45c7fd0e5fd683cd5ba28ed5ec8ed167068f09244b33f2eff23a2a8efa1045bc` |
| legacy helper | 仅 compile PASS，668128 bytes，SHA `b457725facb17824cb2ba9343c7ea2539293f48e062a5b5fdf41d36f9aec8eb4` |
| 实际 login ldd PETSc | `libpetsc.so.3.025.3`，38905248 bytes，SHA `664904d19e7732bbcf81ec0a10fc1ecc8c9ef7ca6fd4165b70e19be76a0e6f31` |

主/两 helper 的实际 PETSc 一致，四项配置/库文件与 build receipt 匹配。另保存 72 个当前 login ldd 库的路径、真实路径、bytes/SHA。它们不是 compute-node 或历史 rank 的 dladdr 证明。

第一次 helper 命令在编译前因 sparse checkout 缺 `tools/exodus_netcdf.py` 而 import 失败；`probe-build-001.log` 保留。补出约 20 KB tools 源码后，fresh `metric-probes-dawn-002` 编译通过；源码、FEM、HEAD 均未修改。

## 四个隔离候选，均未提交

精确批次计划在新目录外层 `controls/metric-preview-001/batch-plan.json`。四项是 P1/P2/P4 new helper 与 P1 legacy counterexample，每项独立一节点、1024 MiB/rank、180 秒、非独占共享小资源。当前只读 Slurm association 确认 account `siat_crl_2`、QOS `user_siat_crl_2`；`debug,normal` 为 up。

每个 payload 固定新 APP、绝对 Python/MPICH launcher，要求真实 Slurm allocation，检查 HEAD/clean，创建不可复用的新输出目录。实际 rank/host/affinity/library/transport 仍须未来运行后采集。没有把 SZ 的 UCX TCP 配置移植成 Dawn transport 结论。

**所有 adapter 调用均明确 `--dry-run`；`submit.py` 默认会提交。** 当前 preview JSON 只含未来 native script/command，目标 submission 目录没有创建。后续如根线程审定运行，应重新使用对应 adapter 命令，而非直接执行尚未生成的 `job.sh`。

未来正例必须实际完成六 phase、全部 shape、owned 2/6、24 主 DOF、max error≤1e-12；P4 pair 要真实空 rank、并行 cube 要真实 ghost。legacy 必须有完整六 phase 和独立错误张量见证，不能把任意 MPI/启动非零当成功负例。生产 weak-form、BC、Jacobian、TS 与性能测试不在本预案内。

[构建/预览证据 JSON](../experiments/ddconf/evidence/20261120/dawn-f623-portability-preparation-001.json) 固定完整身份与命令。28 份小原始 receipts/logs 已下载到本地 `work/performance-evidence/dawn-f623-portability-001`；archive 22228 bytes、SHA `f970712a1e3ac1066526711e1581e647d57d4efe9f2af607229fe942a0a17e45`，不含 solver 大输入或库 payload。
