# SZCS KML 选库与固定 NEON 候选

原站点环境会按执行模块脚本的节点 CPU 自动选择 KML 实现。新 profile 已在隔离目录完成语法和登录进程装载检查，仍是待计算节点验证的候选；没有修改原站点环境、APP、SDK，没有运行 MPI 或提交作业。完整来源和范围见 [独立审查 JSON](../experiments/ddconf/evidence/20261120/szcs-kml-selection-independent-review-001.json)。

`/home/share/nsls_chenrl/ns-exo-port-20261119/jobs/szcs-env.sh` 第 4–6 行加载 GCC/HMPI/KML 模块，SHA256 为 `dd817d0b65246291da98bbef8480729ab81063fc73fa0653a6cf9faa0c1d5df4`。实际 KML 模块 `/work_ssd/software/HPCKit/25.2.1/kml/gcc/modulefiles/kml` 第 30–60 行读取 `/proc/cpuinfo` 首个 CPU implementer/part：

| implementer-part | 主 KML / kspblas | kblas/multi |
|---|---|---|
| `0x48-0xd01` | neon | neon |
| `0x48-0xd02`、`d03`、`d06` | sve | sve |
| `0x48-0xd22` | sve512 | sme |
| 其余 | neon | neon |

`kblas/multi` 的分支位于第 45–70 行。它在 d01 上另外把 SME 目录加进编译期 `LIBRARY_PATH`，没有加进该分支的 `LD_LIBRARY_PATH`。安装的 `env/setvars.sh` 第 64–85、97–137 行提供线程变体选项，所读入口没有架构 override 参数。模块 SHA 分别为 `0efed8ec…`、`91adfd4b…`，setvars 为 `fcda8b4c…`，完整值保存在 JSON。

consumer002 / 2185701 的 build 指向 NEON，计算节点 cn12091 的 prelaunch 与 runtime 均指向 SVE512/SME。当前共享路径的六组文件 SHA 均不相同；本次另外独立读取 NEON 六库及 noarch `libkm`，与已记录的当前文件内容相符。原始 rank 没有捕获六库内容 SHA，不能补成历史观测。观察到的路径与 d22 分支一致，但该批次没有历史 CPU implementer/part 证据，不能据路径反推硬件。

实际 APP `ns_fem` 和 PETSc 使用 `DT_RUNPATH`。它包含 NEON 路径，但站点 `LD_LIBRARY_PATH` 能改变最终解析结果。公共 launcher 会先 source `NS_EXO_PLATFORM_ENV`，再 source 既有 `dawn-env.sh`，并将最终 `LD_LIBRARY_PATH` 显式交给 `drun /usr/bin/env`；rank wrapper 不再 source KML。public run.py 的前置依赖证据早于 launch.sh，所以父 wrapper 也必须先 source 同一个 profile。

候选源码是 [szcs-neon-25.2.1-001.sh](../experiments/ddconf/platforms/profiles/szcs-neon-25.2.1-001.sh)。已发布的隔离副本为：

```text
/home/share/nsls_chenrl/ns-exo-port-20261119/runtime-profiles/szcs-neon-20261120/profile-001/szcs-neon.sh
3602 bytes
SHA256 a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948
```

它先核原 site 脚本 SHA，再 source 原 site；剥离继承的 KML 路径，加入完整 NEON/noarch 目录，同时保留其他工具链路径。每次 source 都核七个库的 SHA，读取总计 138,383,392 bytes。这是当前 source 进程能读取的文件身份，仍需独立的实际 rank 运行证据。脚本没有改变线程数协议或求解器参数。

`bash -n` 已通过。在登录子进程故意继承 SVE512/SME 路径后，source profile → source APP 环境，七库均解析到已审 NEON/noarch，路径与 build 的 ldd 逐项相同；再 source 一次后，七库路径、bytes、SHA 全相同。首轮辅助 Python 记录器因占位符替换造成 SyntaxError，profile 本体未变；失败已留在准备记录，后续独立记录器通过。两轮均没有 MPI。

固定准备 receipt 为同目录 `loader-review.json`，8,414 bytes，SHA256 `d172aac1013d8ef78f77c43dee2442478cfc21adc895c35d1679b79e8db1444d`。它明确 `status=prepared_not_compute_qualified`、`compute_qualified=false`。新批次应固定该 receipt/profile 的执行前后 SHA，父 wrapper 与 `--platform-env` 指同一路径；原始 consumer002/003 保留。

原生 `dsub --help` 明确提供 `--node-list`、`--label`、`--any-arch`；`dnode --help` 没有 modelName 筛选或分组参数。没有证据可支持虚构 `-R model=...` 表达式。当前一次原生元数据查询中，q_hpcapp 共 526 个节点，524 个都报 `72F5;72F5;`，2 个未知。cn12091 与 cn12162 的 modelName、aarch64 标签都相同，不能以这个字符串区分已观察到的 KML 选择，更不能证明 ISA 同型。此查询不是预留资源，也没有改变任何作业。

已知 literal 节点可用原生 `--node-list` 约束；help 给出了空格列表/拓扑/排除语法，但本次没有提交双节点列表来验证站点政策。正式 P128/P256 仍需在实际 allocation 记录每 host 的 CPU implementer、part、features/model 和实际 KML；先建立实测兼容节点列表，再核实际分配是否同型。固定 NEON 库本身不等同硬件同型，也不能把当前登录检查当 d22 或任意 CPU 的兼容证明。
