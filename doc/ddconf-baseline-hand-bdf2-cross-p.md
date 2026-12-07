# 基线手工粗空间的三步 BDF2 跨 P 配对

[配对 JSON](../experiments/ddconf/evidence/20261120/agent-platform-baseline-hand-p128-p256-bdf2-by-step.json)
可直接供展示程序读取。`summary`给出总时钟，`runs[].steps`给出每个接受步的
SNES/KSP 工作量、回调窗口与原始行号，`runs[].ksp_solves`保留每次真残差和实际目标。
这是闭合原件重放，未新增 MPI、调度查询或数值资格。

本对为 P128 hand2192038 与 P256 hand2188282，均为 APP4c/FEMf623、
binary923/buildfb1/PETSc48；实际 CPU class、七库、NEON profile、MPI、TCP、2s
采样合同和物理输入匹配。每 P 仅一条严格接受的三步轨迹，不据此作因果归因。

| 接受步 / 物理区间 | P128 SNES Newton | P256 SNES Newton | P128 / P256 Krylov | P128 / P256 监视器间隔 / s | 间隔比 P128/P256 |
| --- | --- | --- | --- | --- | ---: |
| 1 / 0→.001 | 4+2 | 4+2 | 64 / 65 | 7048.786 / 2211.942 | 3.1867 |
| 2 / .001→.002 | 5 | 5 | 42 / 43 | 844.568 / 404.982 | 2.0854 |
| 3 / .002→.003 | 3 | 3 | 29 / 29 | 535.117 / 252.625 | 2.1182 |

第一步有 BDF2 启动的两次实际 SNES 调用，三步合计四次 SNES、14 次 Newton；
两 P 都接受恰好3步、拒步0、达到 t=.003。累计 Krylov 为135/137。
第一步 KSP 序列为 P128 `[15,15,10,7,8,9]`、P256 `[15,16,10,7,8,9]`；
第二步为 `[10,9,8,8,7]`、`[10,10,8,7,8]`；第三步均 `[7,11,11]`。
没有将前两步的实际工作量差异归一化掉。28次外层 KSP 逐条按
`max(1e-6,1e-4*rhs_norm)`重算目标并核真残差，全部通过。

| 原始窗口 | P128 / s | P256 / s | 含义 |
| --- | ---: | ---: | --- |
| ready | 926.179590367 | 1506.798125570 | 构造就绪，TSSolve 之外 |
| 首个 IJacobian 打印回调 | 5861.465 | 1649.039 | 嵌在第1接受步和 TSSolve 内 |
| 完整 TSSolve | 8428.483097617 | 2869.562233678 | 原 BENCH transient，观察比2.9372 |
| 公共 MPI 进程窗口 | 9393.120517135 | 4403.551465788 | 含 TSSolve 外构造等阶段 |

首个 IJacobian 两个 TimingNote 之间的时差另为5863.545/1649.708s，
与回调内部打印时长分别保存。原件未提供“首次完整系统装配”的独立计时。
第1步减首个打印 Jacobian 得1187.321/562.903s，整个 TSSolve 减它得
2567.018097617/1220.523233678s；这只是包含四舍五入和嵌套窗口的算术余量，
不能命名为独立测得的稳态耗时。后两步的原监视器窗口已直接列在表中。

`BENCH linear`只记录 pre/post-solve hook 窗口，并非完整 KSPSolve 或 PC setup。
IFunction、IJacobian、粗层设置窗口及 hook 和都保留原义，不能相加为互斥耗时。
粗层设置窗口次数6/5/3不是独立数值因子分解次数。不同主机、未单独测量的等待等
无法由这些窗口进一步归因。相同网格计数和输入字节也不证明跨 P 的分布式转移矩阵相等。

完整复放新增 P128 的封存索引后核验4,509条记录、83,953,056B，涉及4,056个
不同原始路径（共享证明有重复记录）。两条既有 P256 报告的全部投影字段仍逐项相等。
另用独立原始日志读取和 Decimal 时钟差执行142项字段核验，
[读回记录](../experiments/ddconf/evidence/20261120/agent-platform-baseline-hand-p128-p256-bdf2-readback.json)
保留数据、完整报告与核验脚本指纹。

本地复现配置位于
`work/performance-evidence/bdf2-work-by-step-replay-001/closed-p128-hand-config-003.json`。
在仓库根调用以下命令，输出必须是新的空路径：

```text
python -B experiments/ddconf/numerics/closed_bdf2_work_by_step.py --config <closed-p128-hand-config-003.json> --output <FRESH_LOCAL_OUTPUT>
```

该配置引用原始封存索引和旧 P256 参考表的独立字节副本，不读取活动路径。
后续 P128 中心线须在其终态封存后按相同源码组另行配对，当前数据未填占位成功。
