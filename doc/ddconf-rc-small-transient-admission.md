# RC 图优化的新六组小 TS 准入

controller 已加入固定 profile、精确 prerequisite admission 和实际每次 RC callback 检查，见 `rc_small_transient_admission.py` 与 `small_transient_validation.py`。ROOT 已独立复核 generic job2189764、生产 on/off pair job2190280 的完整原件、实际 native JSON 与原检查器，登记唯一 v4 prerequisite：`six-ts-admission.json` 3924 bytes / SHA256 `032bb91c98e52d5afc72330b963f48cb2d5dacbb1805c0c077755bb1c332e4c2`。它绑定 APP9d1、数值源码183999、binary21498、build231a、PETSc48及最终两个 header；这只是执行新六组小 TS 的前置条件，不是 TS 结果。旧 APP4c/f623/923、旧 controlled 和所有失败不改。未登记或不匹配的 proof 仍在输出、复制、dry-run 或 launch 前拒绝。

50 项 synthetic 控制在独立导入的两个测试 module 对象中临时隔离 pending registry，结束后恢复原对象；没有改 runtime 源或其实际注册字面量。另有独立 allocation wrapper `rc_six_ts_bootstrap.py`：固定 NEON/TCP/单线程，计算节点前后实际 ldd 路径及七个 KML/PETSc whole-file 指纹、两 checkout/source 和完整 pin 闭包；仅调用原六 TS controller，不 submit/query/retry。新 SDK 的 owner 必须是 `mesh_stream_campaign.py` 49664 bytes / `8bcc9629eca42eb70cc5247c9e9591bbf02437ef84d5a386a37931955095b89e`，不能混用独立 `runtime_probe_processes.py` 的文件指纹。

以下为已实现接口的准入合同和实际执行步骤；v4 source protocol 已独立登记，真实新六 TS 结果仍待闭合。旧 f3fd、v3 软件构建及后继 header 不能相互推认。RC helper 的 fingerprint 和 prerequisite 文件在 prepare/run 两次核验；普通历史 preparation 没有新字段时仍按原 controlled 执行。每个真实 IJacobian timing 窗口必须有连续 callback ID、JacP（及实际存在的 Jac）、完整 union/no-union 记录；有图增长才允许并要求对应 preflight/commit 通知。窗口数和 source acknowledgement 均不当作 factor 事件或场精度证明。

## 必须分开的三层证据

| 层 | 精确绑定 | 不能替代的后续层 |
|---|---|---|
| generic lifecycle gate | generic 自己的 driver source/bin/build；与 FEM 候选逐字节相同的 wk/shared 两 header；实际 PETSc/profile；P1/2/4 的真实 native/controller/正反例闭包 | 它没有执行生产 FEM、Wk 约束或三个 coarse 方法 |
| 生产 Y30 on/off gate | 同一候选 FEM source/num/bin/build/libs；两个固定 profile；同 geometry/BC；完整 stored CSR 含显式零、值/J/RHS、11 physical exports、4 own/cross 原 target 真残差 | 两个冻结 RAS 系统不能证明完整 TS、3D 产品失效、1D coarse 保留或所有 warm 分支 |
| 新六组真实 TS | 新 source/build/bin + `controlled_rc_graph`；RAS/hand/centerline × Exodus/cache，每个独立新 runid/真实 launch | 不是大规模/性能资格，也不是完整物理场相等证明 |

generic 是独立可执行文件，不能要求它与 FEM 同 binary/build，更不能把它改写成这种身份。新软件源的 BDF/冻结协议登记只表明源控制流已审核，不是上面任一实际门槛通过。

## 最小代码触点

1. `small_transient_validation.py:71 public_argv` 增加显式 profile 参数，旧默认仍 `controlled`；新 RC 模式只允许 `controlled_rc_graph`。`controlled_rc_graph_off` 专供生产 pair，不作为六组 on 资格的替代。所有 children 的 extra 仍只有 `-ts_max_steps 3`。
2. `prepare:82–153` 在任何输出目录/复制/dry-run 前完成：候选精确 source 注册、实际 build/四 pins guard、同候选的 Root 审定两 gate 资格。参数 `--rc-qualification` 不能仅靠文件中的 `passed=true` 被接纳。独立 Root 审阅后，受审 controller 源中登记 **精确资格 JSON 的 bytes/SHA + 最终候选 tuple + 两 header SHA**；调用者 JSON 不能扩展注册集合。资格 JSON 再绑定 generic 独立 envelope 与生产 pair、其原实际 native/source/proof 闭包。本轮只登记上述3924-byte ROOT envelope，其余缺失或不匹配输入拒绝，不存在 null 通过路径。
3. `prepare` 的六个真实公共 dry-run 使用最终 APP 自带 run.py。核 argv 是完整原 controlled 加一个 `-wk_rc_preallocate_graph true`，而非从 extra 注入；核 profile、E3、P4、validation、multiplicative、weight1、所有原 dt/tol/caps/ILU/basis/边界参数。manifest 的 profile `construction_policy` 应为 `rc_graph_preallocation_on`，以被冻结 manifest 的字段作证，不能臆造原 run.json 不含的顶层字段。
4. `execute:157–265` 从 prep 读 profile/资格引用，重核其原 FP；使用同 public argv 及 expected.profile 生成两个 storage audit plan。老 prep 没有新字段时仍走原 controlled 路径，不能给历史 prep 回填新资格。所有六行失败也收尾，其余方法照常保留；不能遇 unsupported 就关 flag、换 profile 或提高容差。
5. `large_run_audit.py:29 REVIEWED_SOURCE_CONTRACTS` 在最终源冻结和实际软件构建后，由独立审阅添加唯一新 numerical hash，以及 main、centerline、两个新 header 等关键文件的 exact SHA。保留旧 558/f623 原条目。禁止“任意 caller cohort 都被当 reviewed”，也禁止沿 f3fd 的后缀、父提交或同 PETSc 推认后继源。
6. 新 source 的 RC 诊断是显式 opt-in scope。普通 SNES/KSP/TS 全部原规则继续验；新检查再读取 raw 的 `rc_graph_preallocation / rc_graph_pattern_change / rc_graph_solver_notification`，与 receipt 同名原 record 逐条比对。旧 source/profile 不硬要求新记录；新 on 缺失记录不能因为 legacy 数值通过而标为 RC 资格。

Root 已提供固定 profile 的独立 commit `1a7a6188b74c183a7c4e5995441d4babe2fb7dec`。它保护 flag 的所有 extra/等号写法，完整保持 controlled 原 argv；本文不改 run.py 或 manifest，也不修改活 source。

## 实际 callback 覆盖必须据日志核

每个真实 TS 必须列出 callback ID/Mat role、union 次数和 added entries、通知 outer/inner/post 的 matched/invalidated、3D 产品 matched/dropped/pending、粗 KSP/vec 保留与 physical1D retained。区分以下情形：

- `added=0 / union=0` 不触发 graph-change handler，不能算 warm 失效功能实测。
- frozen 新建 J 没有关联已存在 PC 的情况下，unset/unassociated 是合理观测，却不能证明已绑定 ASM 的 cold/warm 能力。
- 当前 shared 合同严格拒绝 associated 但未 setup 的 ASM。真实 TS 若触发，应完整失败并定位；不得为了六 TS 通过隐式初始化或放宽。
- 生产 stencil 的 clique 固定，后续 FEM 数值更新若保图，后续 callback 可能不再新增图；这不能替代 generic 人为 warm-growth 分支。
- 正常 `coarse_factor` 时间窗、union 记录、通知统计不是独立 symbolic/numeric factor 事件。不能把窗口数当 factor 次数，也不把重叠窗口相加当全成本。
- 当前 `SolveNS` 先 `TSSetFromOptions`，随后 attach coarse shell，再进入 TSSolve。PETSc NewtonLS 的 `SNESComputeJacobian` 与 `KSPSetOperators` 存在明确先后；SNES/TS setup 是否已给 outer 绑定 Jac 必须由最终实际 callback 记录/所审源码确认，不能按 Frozen 路径猜。

具体 count 关系先从最终审核 source 和实际时间行闭合：每个完整 IJac 调用必须有对应的 JacP callback 记录，若存在独立 Jac 则另列它的真实角色；不得盲假设恰等于 accepted=3。BDF2 startup 仍按现已审协议要求至少四条合法 SNES norm reason；每个 KSP 原真残差门槛、SNES Newton 总数、外 KSP 总迭代数与 BENCH transient 逐项一致。

## 有界新实验与审核顺序

在最终 generic/production pair 真 gate 和最终软件 tuple 就绪后，Root 冻结独立 controller SDK、候选 expected-cohort、两 gate 资格 JSON，再运行新 prepare。保留六条独立 child argv/preview、所有 imports 和原生 submission preview，Root 唯一提交。继续用小 Y30 8477 tet/4432 free DOF 与同 bytes 的 C6 HDF5/admission；3D hand 是 packaged coarse-on，CL 是物理 1D graph，不是 Steiner tetra 消融。

ROOT 审定的新预算：P4/core1/2048 MiB/exclusive/TCP，固定 NEON profile；child120s、public wait145s不变，六 children 失败不短路。outer controller 全程 alarm1500s、native2100s：startup/prerequisite120 + 六组(145+最坏本地 cleanup15)=960 + 两 storage 审计/六 raw callback/输入收口300 + final60 =1440，另留 controller60及native600。这是有限门槛，不是完成时间预测；超时仍按原失败保留、不热加。实际 allocation wrapper 对本地 descendants 的 cleanup 允许原 helper 的有限退出宽限，不声称独立终止所有远端 rank。禁止在这一步导出大 J 或运行37M。

命令形状（实际 prepare/public preview 与唯一 native 提交仍需 ROOT 审核；本页不表示已执行）：

```text
small_transient_validation.py prepare --project NEW_CLEAN_APP --expected-cohort EXACT_NEW_COHORT.json --cache C6_SAME_BYTES.h5 --admission C6_SAME_BYTES.json --campaign FRESH_RC_TS_CAMPAIGN --profile controlled_rc_graph --rc-qualification ROOT_REVIEWED_EXACT_QUALIFICATION.json --output NEW_IGNORED_PREP
small_transient_validation.py run --preparation NEW_IGNORED_PREP/preparation.json --output NEW_IGNORED_EXECUTION
```

首轮资格只接受六组严格数值成功与真实 RC 覆盖所证明的范围，保留所有 unsupported/失败。原小 TS 的末 norm 只能诊断；即使 on/off 或 Exo/cache norm 接近，也不替代 J/RHS/stored CSR 证明或完整物理场等价。P128/P256 后续还需新的同 P 容量、同 allocation 严格硬件/库/CPU 覆盖与独立正式 linear/TS，不能把本小资格推广成大 PDE 或 speedup。
