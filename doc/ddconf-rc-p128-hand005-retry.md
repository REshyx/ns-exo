# RC-v4 P128 hand005：前置协议重试

`large_rc_hand005_retry_plan.py` 只在原 26 行计划后追加 `linear-p128-hand-005`。
原 001/004 失败及 002/003 计时编号、共同输入、声明、物理参数、运行时合同与已有同 P 容量证明逐对象保留。
输入要求：原计划、实际 SDK004 index/publication、2192107 原 execution/FAILED terminal/一次失败 finalize、compute request、原 broker result。
脚本继续核 preparation、hardware wait failure、broker config/READY 的完整小文件指纹。

2192107 在原 broker 的 `request_max_age_seconds=60` 守卫处拒绝，observer 次数为 0；
计算侧 90 秒等待届满，没有 worker/main。原生失败和该错误文本不能单独证明时钟偏差。
新计划不接受未来 broker、数值或性能结果；ROOT 仍须先审准备，再核真实 READY、活进程、fresh heartbeat 和有界 request age/clock 策略。
不延长原 compute 90 秒、不改变 solver 参数。

005 只有原公共入口、数值、严格 runtime 与 native 全部通过，才可作为同 P/方法 TS 与 002/003 的新前置。
TS request 必须显式 `linear_prerequisite_id=linear-p128-hand-005`；`gate_transient` 重审实际结果。
线性重复没有自动前置字段，ROOT 每次开始 002/003 前仍须单独只读核 005 的严格通过。

固定 SDK004 的 `final_solver_gate.py` 接受三位及以上数字 run suffix，并按计划中完整 row 与 runtime path 校验；没有硬编码 004。
`large_final_audit_plan.py::gate_transient` 按显式 linear ID 取行，再核同 P/方法/profile/cohort 与实际 strict pass，不按后缀推定成功。
首次材料化器只产生 001 的规则不是既有追加计划的运行规则。

实际 27 行计划已只生成一次：APP9 的
`runs/ddconf/controls/rc-final-inputs-v4-p128-hand005-001/final-audit-plan.json`，
59977 B，SHA256 `55cb4a0a10968ecba93d607833d4903280b126abddf743ef23062c0bc36d0c92`。
同目录 receipt 为 7384 B，SHA256 `0edc9874b80eb25bbd335d920daf939c112ff8a6fe81d796cd9cf510dabaf892`。
`rc-p128-hand005-retry-plan-closed.json` 保存 23 份原件的索引、软件发布与 Win/WSL/ARM 各 34 项控制。
本次没有新 MPI、native query/submission 或 solver preparation。
