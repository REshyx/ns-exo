# RC 候选：首次 TS 顺序与固定准入设计

本记录只核源码并设计准入。审定候选为 `0076dd957d7ef1f40cf4e5c7c400a57f6d765478`；未修改其两个头文件，未执行新 MPI、作业查询、prepare 或提交。它不替代 A 的实际 generic 生命周期门槛、生产 on/off pair 或 C 的六组小 TS 门槛。

## 默认首次 TS 不等于 associated-unsetup

当前受控 `newtonls` 路径的源码预测：第一次 RC 图并集时，RAS outer ASM、CL 保存的 inner ASM、新 outer shell 都仍是 **known-unset**，所以不会进入 `0076` 的 associated-unsetup 拒绝分支。该判断依赖下列确切顺序，并非从 Frozen 成功推导，也不是实际 TS 已通过的结论。

| 顺序 | 源码位置 | 此时的 operators / setup 行为 |
|---|---|---|
| 1 | APP `src/fem/ns_exo_overlap_test.cxx:4917` `SolveNS`；4939 `TSSetFromOptions` | 只注册 DMTS local callbacks；没有 `TSSetIJacobian(J,J)` 或提前 `KSPSetOperators(J,J)`。 |
| 2 | PETSc `src/ts/interface/ts.c:435–441` → `src/snes/interface/snes.c:1187–1190` | `SNESSetFromOptions` 把当时尚为 NULL 的 SNES Jacobian 传给 KSP。不是把以后才创建的 Jacobian 提前绑定。 |
| 3 | APP `src/fem/ns_exo_overlap_test.cxx:4963–4968`；`src/fem/centerline_pc.cxx:1489–1524` | CL Attach 保存原 unset ASM 为 `cl->inner`，创建另一个 unset shell；可选 post 也是新对象。没有 PCSetUp。 |
| 4 | PETSc `src/ts/interface/ts.c:4147`、`2527–2609`；`src/ts/impls/bdf/bdf.c:433–460` | TSSolve/TSSetUp/BDF setup 建 Vec、DM hooks 和 SNES callback；没有提前绑定该 fine Jacobian 或 setup ASM。 |
| 5 | PETSc `src/snes/interface/snes.c:4910` → `src/snes/impls/ls/ls.c:292–297` → `src/snes/interface/snes.c:776–824` | 首次 SNESSolve 的 setup 创建 SNES Jacobian、装 KSPComputeOperators；`SNESSetJacobian:3261–3291` 只保存 SNES 矩阵引用，不绑定 KSP。 |
| 6 | PETSc `src/snes/impls/ls/ls.c:217` → BDF `:385–402` → `src/ts/utils/dmlocalts.c:130–154` → APP `LoggedIJacobian:4523` | 真正进入首个 RC 图变更回调；outer 与 inner 尚未由本次 Newton solve 绑定 Jacobian。 |
| 7 | PETSc `src/snes/impls/ls/ls.c:219–220` | 回调完成之后才 KSPSetOperators → KSPSolve。首次 PCSetUp 自然消费已经完成图并集/数值组装的新矩阵。 |

`SNESSetDM:5746–5774` 只关联 KSP 的 DM 并关闭其自动 operators/rhs，不生成或绑定 Mat。全局源码中 `SNESSetFromOptions` 的那次 KSPSetOperators 与 NewtonLS 回调之后的绑定不能混为同一时刻。受控 profile 没有 matrix-free、NPC、用户 update hook 或显式预绑定，这些不在本结论范围。

首个回调的 shared plan 对 known-unset/unassociated 是 no-op，但仍检查整个 registry 类型白名单。它不调用 GetOperators 制造 Mat，不调用 SetUp，也不把未知 shell 当无依赖对象。原 callback 后的首次 PCSetUp 才创建 DM-based ASM 域/子 KSP。CL 的物理 1D coarse 本身可以已有独立对象；它与 fine 图首次 setup 的关系不同，通知不因 fine 图变化丢弃它。

## 哪些路径仍明确拒绝

| 首个变更前的状态 | `0076` 行为 |
|---|---|
| 默认 fresh RAS 或 CL，operators 两侧均 unset | 白名单已知对象；不制造 Mat，不 reset；后继正常首次 setup。 |
| 当前 PC 正在处理另一个 Mat | 已知对象 unassociated no-op；未知类型无论是否关联均拒绝。 |
| 已 setup 的 associated 单域 RESTRICT ASM，PREONLY+ILU/LU、reuse/in-place 均 false | 现有受审 warm handler 路径；实际因子刷新仍由 generic gate 验证。 |
| RAS 在首次回调前显式预绑定 J，但尚未 setup ASM | `CheckASM` 无已物化域/子 KSP，`RC_PATTERN_PC_UNSUPPORTED`。不能制造 SetUp 规避。 |
| `TSSetIJacobian(J,J)` 在 FromOptions/CL Attach 之前，原 ASM 因而已绑定 J | CL 保存的 inner 是 associated-unsetup，同样拒绝；outer 是 shell 不会替它补资格。 |
| Attach 之后只给已审 outer shell 绑定 J，inner 仍 unset | shell 身份与 context 确认后通知；inner 不存在旧 factor，无须触发其 Setup。该预绑定变体仍未实际验证。 |
| 未知/private/in-place/multi-domain，或已知 mask/layout/IS 矛盾 | 拒绝，不作为 cold 的宽松例外。 |

`PCASMGetSubKSP` 的文档要求先 setup。pinned 实现 `asm.c:884–899` 在 n_local 未确定时给 ORDER，但显式 n_local 已设置而尚无 sub-KSP 时也可能返回成功和 NULL 数组；因此 **“没有 ORDER”不等于已 setup，“仅 ORDER”也不是可推广的 public cold 证明**。`PCReset_ASM:645–680` 会移除域而保留/重置已有子 KSP，所以不能单凭域指针为空推断对象从未用过。当前严格路径拒绝这类不完整状态，保持不变。

## 不触发 Setup 的最小后继方案

当前默认顺序已无需扩功能。下一实际六 TS 门槛应首先证明这一 known-unset 顺序；若失败，保留真实 callback/PC state witness 后再决定新源码。

若以后必须支持显式预绑定的 fresh ASM，最小候选应是新的、仅限项目拥有的 **first-use 生命周期合同**：创建/配置时登记 borrowed PC ObjectId、固定 DM/domain policy 和尚未执行 apply/setup 的项目生命周期；首个通知只使用公开 type/OperatorsSet/GetLocalSubdomains/config getter，不创建 Mat、域或子 KSP。对确属 virgin 且无旧因子的对象，NULL→持有 A/P 的公开 roundtrip 加 SingleIS setter 即可让原本计划中的首次 PCSetUp 消费新图；无需在通知中先执行 Setup。它必须与现有 warm plan 分成明确状态，Commit 再核所有初始内容，并留真实首次 setup 之后的域/因子见证。

此 first-use 合同不能由 caller 传 `cold=true`，不能从 RC callback count==1、空域、GetSubKSP 的错误码或“没有日志”单独推导。若缺少可审的 owner 生命周期，继续拒绝；不建议为此修改 PETSc、访问 private setupcalled，或 PCReset_ASM 重造对照域。未来小反例须含 virgin、预绑定但已用过、PCReset 后、外部替换 PC/DM、显式 multi-domain、in-place/private options；失败前后 CSR/metadata/refcounts 不变。

## 新 formal / capacity 入口的最小固定增量

旧 APP4c、容量 SDK001/002、formal SDK001/002/003 及所有原结果保持原字节。新版本只能在新的 immutable SDK 中登记一个确切审定快照，不能开放 `--cohort-json`、接受任意 caller cohort，或在 import 后 monkeypatch 旧 `cap.COHORT`。

| 项目 | 必须固定的内容与最小改动 |
|---|---|
| 新 APP 身份 | 最终 integrated commit、完整 numerical source collection SHA、binary SHA/bytes、build receipt SHA、actual PETSc48 的 ldd 路径/bytes/SHA；五元身份全部对应同一 fresh build。`f197` 只是之前 compile-only，不能填作后来 `0076` 的资格。 |
| FEM 受审 source contract | 在新 auditor 的固定 `REVIEWED_SOURCE_CONTRACTS` 中增加精确 main、centerline、core header、shared header 等实际源码；保留原 f623 项。Frozen/BDF2 与 callback 原数学保持必须有独立 source review，不能仅比较 whole-source SHA 是否“相近”。 |
| 两个 solver named profile | `controlled_rc_graph_off` 与 `controlled_rc_graph`；分别严格等于受控 baseline argv 加且仅加 `-wk_rc_preallocate_graph false/true`，construction_policy 必须匹配。禁止 extra argv 注入此 flag。它们不是 NEON platform profile。 |
| capacity | 新固定 cohort；仍只 RAS/mesh、同 P 实际 admission、新实际 cache_case.py provenance。首条新候选容量可以只允许 graph-on 的固定 profile；容量不执行 RC/PC/矩阵，不能把它当 on/off 或 PDE 证明。旧 f623 capacity 只作资源参考，不自动当新 cohort 的 passed 前置。 |
| formal | validate_request、public_command、metadata expected row、actual preview、audit plan/materializer、linear→TS prereq 都必须使用同一个已登记 profile；不能只把一个字符串换成任意 request.profile_name。原 extra=[] / transient 仅 max_steps3 及所有物理/容差保持。 |
| fixed QUAL | 增加精确 generic 生命周期 gate、同一新 APP 的 production pair gate、同一新 APP/profile 的六 TS gate；每份都核原 native terminal、实际执行/cleanup、profile 前后、source/build/header、PETSc 和输入。旧 consumer004/六 TS 的 f623 hashes 不可冒充新资格。 |
| 新策略实际记录 | 新 auditor 必须核 manifest profile、实际 argv、saved effective option 与 raw/result 的 RC 记录相符。linear/transient graph-on 应有每次 Ensure 的 `rc_graph_preallocation`；仅 added_unique>0 时才有同 callback/role 的 `rc_graph_pattern_change` 和 `rc_graph_solver_notification`。零新增不能强要求一次 invalidate。graph-off 不得出现这些 enabled 记录；mesh 即使 profile=on 也不应出现 RC/PC/PDE 成功记录。不能只登记 source tuple 而忽略实际开关/通知。 |
| geometry / cache | 完整 [128,256] schema2 物理证书及 B61/A 几何证明可按既有 validator 实际闭包复用；不能把新 PDE APP commit 填进旧几何 producer 身份。新 manifest 仍由 cache_case.py 生成，不手写换路径或跳过输入 hash。 |
| same-P capacity | 新 formal 只能接纳其已登记 immutable capacity finalizer 对同新 APP/P 的独立 fresh finalize。实际 cells/freeDOF 必须与共同证书及 P128/256 对照一致；3GiB 仍只是有限试验预算，不是新图并集峰值保证。 |
| runtime | 继续固定 SDK004 strict external observer/native policy、同 allocation CPU class701…、NEONa0c、TCP/1core/128rpn/exclusive。kernel unreadable 仍 unknown，完整主 CPU 覆盖与 native 终态保持；不因新代码降低 runtime 门槛。 |

现有代码中的确切接线点：`mesh_capacity_gate.py` 的 COHORT/QUAL_SHA、qualifications、validate_request、verify_build、check_preview、command_for、audit-plan expected profile；`final_solver_gate.py` 的 validate_request、public_command、metadata、prepare preview、capacity_prerequisite；`large_final_audit_plan.py` 的 declaration/create/linear→TS gate 所有固定 profile 条件。若只改 CLI 的 profile，这些前后检查会诚实拒绝，不应跳过。

旧 `cap.qualifications` 明确期待 consumer004 的 kind、7launch、job2185813 与 f623 身份；不能把新 pair SHA 塞进旧 `consumer` 键后宣称等价。新的固定 validator 应直接核这三份新 gate 的实际 kind/scope 与以下内容：

- Generic：P1/2/4 的实际登记 handler、preflight/commit/dedup、完整 stored CSR/值、域 IS 内容、metadata/refcounts、真实 symbolic/numeric 事件、四个原目标残差、精确拒绝负例及 source/两 header/driver/lib 身份；不是 state-refusal partial-check。
- Pair：同一新 binary 的明确 off/on named profiles，完整存储结构和值、J/RHS、约束/BC、原 KSP/真残差；HWM/counter 范围明确，不能单凭数值相同或仅 `passed:true`。RAS pair 不独自授 hand/CL warm/coarse 生命周期资格。
- 六 TS：声明的 storage×method 六个组合、exact3/rejected0/t=.003、正常 TS、每次原 KSP target 与 SNES 验收、cold 首回调以及真实生产 coarse 路径。必须记录其实际 qualified profile；graph-on 的 TS 不能被默认为 graph-off 的实际 TS 证据。若首轮只完成 graph-on，formal 首轮也只开放该固定 profile；off 资格是否可依专门 source-equivalence 合同授予，必须另经 ROOT 审定，不能默许。

覆盖限制要单列：generic 的 direct ASM 0→非零/持久 PC 事件，不等于项目 shell 的 3D PtAP warm graph-change 已实际执行。静态 WK 首回调一次并图之后，后续 TS 可能完全不再进入 graph-change handler；六 TS 即使全过，也可能只验证初次 known-unset 后的正常 coarse setup/numeric 更新。当前固定静态 outlet 支持可按实际覆盖范围评审；若要宣称新增 outlet 在 coarse 已 factor 之后激活、PtAP 丢旧 product→INITIAL 的普遍支持，必须另有明确触发该分支的生产生命周期测试，不能从未执行的分支或 source review 伪造成功。

Generic 独立 driver 的 commit/源码集合与最终 APP 不同是正常事实：其资格应硬匹配实际编入的两个 header bytes/SHA、driver/checker/build 来源、PETSc48 与审定调用合同，再与最终 APP source inventory 的同名两头逐 byte 身份闭合。不能仅因 candidate_root 的 Git commit 不同而丢弃同字节证据，也不能仅因 commit 名相同就容许不同头文件。生产 pair 与六 TS 则必须绑定真正受测的完整 APP source/binary/build tuple；generic 的独立 tool build 不替代它。

最小的待填固定 registry 形态如下。此处所有 null 都表示 **未观测并硬拒绝**，不能将准备/编译 receipt 填作成功 gate：

```json
{
  "kind": "ns_exo_rc_fixed_gate_registry_draft",
  "schema_version": 1,
  "candidate_id": "rc-registered-cpu-aij-v1",
  "cohort": null,
  "source_contract": null,
  "capacity_finalizer_sha256": null,
  "qualified_profiles": {
    "controlled_rc_graph": null,
    "controlled_rc_graph_off": null
  },
  "QUAL": {
    "generic_lifecycle": null,
    "production_pair": null,
    "six_ts": null
  },
  "ready_to_execute": false
}
```

填常量前的 validator 应先拒绝 missing/None、不完整 tuple、错误 gate kind/scope、只有 preparation 的 gate、source/profile/header 漂移、native 非成功或缺 terminal。此阶段不应读取大 S/H、物化新目录、调用 MPI/native observer 或生成提交。发布后还须用真实新 APP 做实际 public/native dry-run 与 ROOT 独立最终审查；代码 ready 不等于实际 preview ready。

原 RC 数值插入循环、线性 rhs/shift、BDF2 启动、local/coarse composition 与原验收阈值不变。runtime/profile/cohort、几何准入、容量、frozen linear、三步 TS 仍分层记录；失败与旧统计都保留，不回写为成功或当 speedup 分母。

## 原始源码证据

只读归档含 10 个 pinned PETSc primary files，总计 854022B，全部逐 SHA 验证。位于本机 `work/performance-evidence/rc-cold-ts-primary-source-001/raw.tar.gz`，170283B，SHA256 `b7a320702b3084bf38404ff202bd894c93403c511b7e852dc796f4cf72cdba28`。同目录 `raw/hash-index.json` 保存完整绝对源路径、bytes/SHA。只读取源码，未重新读取大网格或运行库 payload；附属 tracked JSON 给出源码身份及本次非计算范围。
