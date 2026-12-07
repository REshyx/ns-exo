# P4 runtime 端到端小验证

`small_runtime_pilot.py` 是固定 P4/一节点/core1/2GiB/exclusive 的 validation 入口，
只做一次 E3/controlled/RAS/linear。APP 固定 4c/f623/923/buildfb1/PETSc48，
使用 APP 中已有同字节 y30 cache `4c29137a…`、小证书 `b5a02d44…` 与
manifest `a1391c20…` 的 `y30-ts-cache`；不新造共同证书或大容量结果。

它复用 `final_solver_gate.py` 的原生只读预览、执行、OwnedProcesses 清理、profile
closure2、runtime candidate/原数值/batch/原生终态审计。显式 Python 参数提供独立小
validator、P4 allocation checker 与小 entrypoint；大 CLI 无这些覆盖选项，默认仍必须
满足 P128/P256、实际共同证书、同 P 容量及原大计划合同，不能通过小入口替代。

小准备阶段冻结独立 `pilot-declaration.json` 和单行 `pilot-audit-plan.json`，不会绑定
持续记录进展的大 tracked 声明。审计器的旧通用字段 `final_admission_sha256` 在这个
**validation** plan 中只保存原小证书的身份，绝不是 `[128,256]` 证明。

执行顺序为同 allocation SDK004 strict probe → ROOT 登录侧一次观察 → 唯一公开
solver → 原 true residual 与主进程全部实际 CPU 覆盖核对 → 原生终态离线 finalize。
固定 NEON a0c、CPU class939f、SDK0045d/c055、external login observer、native exclusive
policy 与 TCP。probe launch90/post15/wait90/外层240；public child120/外层180；
native900，后处理预算120。参数不能从 CLI 改成其他数学配置或方法。

```bash
python3 small_runtime_pilot.py prepare --project "$APP" \
  --output "$APP/runs/ddconf-small-runtime/prepare-001" \
  --submission-dir "$APP/runs/ddconf-small-runtime/native-001" \
  --campaign small-runtime-f623-p4-001
```

prepare 只实际运行 import/build guard、SDK `plan`、公开 `dry-run` 与原生 adapter
`--dry-run`，不运行 MPI、不 query/submit/cancel。完整 argv、原文件指纹、stdout/stderr、
review-bundle 中唯一 submit argv 与 observer argv 交 ROOT 审阅。ROOT 唯一提交后，
脚本只运行一个 probe 和一个 public solver；所有失败留在原 attempt，不重试或改状态。

ROOT 保存真实终态后：

```bash
python3 small_runtime_pilot.py finalize --preparation PREP/preparation.json \
  --native-terminal RAW_TERMINAL --native-terminal-sha256 ACTUAL_SHA \
  --output NEW_FINAL_JSON
```

共用结果的原 schema 名称保留；实际 role=validation、P4、单独 case、plan 和 scope
明示其边界。strict runtime performance qualification 即使通过，也只表示这个小
allocation 的实际硬件/库/CPU 覆盖合同通过，不是大 formal 性能数据、扩展性或 PDE
跨存储全场相等。探针 SUCCEEDED 或 generic passed 不能替代主进程覆盖和原真残差。
未收集的原生终态始终保持 pending；失败 candidate 不发布 canonical runtime 证明。

CLI 的完整身份由已 pin 的 SDK004 `common.fingerprint` 提供，包含 `resolved_path`，
只在登录侧读取字节；不会把计算节点不存在的系统 CLI 加入其重哈希输入。首次
prepare001 正确拒绝缺该字段的描述符，失败原件保留，未改严格审计门槛。

测试为 `verify/check-small-runtime-pilot.py`（25 项无执行协议/拒绝控制）与原大入口
54 项回归。实际端到端通过须另有本次真实原生作业和独立闭合证据，测试不作替代。

实际小门槛已在 job2186592 闭合（2026-11-20 01:01:40–01:02:33 UTC，cn12110，
SUCCEEDED0/0）。原冻结 SDK005 finalize 与独立离线 Linux 重读均通过；probe/main
四个实际 CPU0–3、socket0/core0–3 完整对应，七库与预声明 CPU 类一致，kernel mask
仍为 unknown。原 true residual `1.8489991051e-5` 小于原 target `3.4128732018e-5`，
23 次迭代。原始 `performance_qualified=true` 保留，严格限定为 P4 validation eligible，
不能归入大 formal 性能或 scaling cohort。完整原件和边界见
`experiments/ddconf/evidence/20261120/small-runtime-pilot-2186592-summary.json`。
