# 最终双并行度计划与独立 runtime 审计

本入口只读小证据，不提交作业、不运行 MPI/PDE、不重扫 cache/Exodus/库文件。`large_final_audit_plan.py` 只在实际最终 manifest、其 provenance、schema2 `[128,256]` admission 和 build 小元数据身份闭合后生成计划。材料化成功只表示计划和小 proof 的绑定成功；未来 12 个 solver 的数值、native 和硬件资格仍为未观测。当前最终证书尚无，不能生成一份已通过的大规模结果。

早期 P128 `phase=mesh` 可引用自己的 `[128]` 证书，交独立容量 controller/计划保存。它不能混入最终 12 行；构造完成也不等于 frozen linear 或三步 TS 完成。旧 551 cohort、失败、重复和未运行行均不删除、不改写。

## 显式的新合同

旧 `large_run_audit.py` / `large_batch_audit.py` 默认验收保持。新最终计划必须另带 `runtime_contract`，且完整 pin `source_commit/numerical_source_sha256/binary_sha256/build_receipt_sha256/manifest_sha256/final_admission_sha256/actual_libpetsc_sha256/mesh_format`。当前正式候选为 APP4c/f623/923/build fb1/PETSc48；实际值来自冻结声明与实际小证据，不能用旧 consumer 输出填入。

`runtime_contract` 是 schema1、kind=`ns_exo_final_runtime_contract`，字段如下：

| 字段 | 要求 |
| --- | --- |
| `mode` | `require_performance` 或显式 `observation_only` |
| `probe_schema_version/witness_protocol` | `2` / `host-exclusive-election-v1` |
| `isolation_policy` | 默认 `kernel_effective_cpuset_v1`；替代路径必须显式 `native_exclusive_allocation_v1` |
| `profile/loader_review` | 小文件的实际 path/bytes/SHA；最终矩阵要求 profile a0c1b98… |
| `expected_cpu_class` | 严格模式必有、预声明 CPU 类别 JSON 的实际指纹；不能用 `72F5`/hostname/PETSc 代替 |
| `probe_source_fingerprints` | SDK002 五个 Python 文件及实际 APP launcher 源的完整指纹映射，与 probe config 相等 |
| `UCX_TLS/threads_per_rank` | `tcp,sm,self` / `1`；这是交付环境，非最终 wire transport 证明 |

独立审计内登记 SDK002 cfd8b7b 五个文件的确切 SHA。caller 不能靠自行填一个 source hash 或重用 protocol 字符串准入另一实现。这里的 source review 不等于实际计算节点资格。SDK001/2186117 的四个 startup 失败已只读回放；它没有 CPU/host 库 witness，继续不合格。

SDK002 的 native policy 还依赖计算节点上的 `djob`。实际 2186228/2186237 在 worker 前因该 CLI 不可用失败，不能把这些尝试称为 CPU/库或 native 资格通过。后续登录侧 observer 是新的独立协议和 source review，必须另行显式登记，不能从本版本自动放行。

CPU 同型和 kernel mask 分开报告。只有可读且一致的 **effective** mask 才标 `observed_consistent`；configured-only、空或 EACCES 保留 `unknown_unreadable`。任何已知 configured/effective mask 矛盾都拒绝。显式 native policy 需要同一真实 job 的提交与实际资源证据：exclusive/core1/P/N/shape、完整原 launcher binding/cgroup/proc 单核、全 rank/PID/物理核唯一及主程序覆盖；即使此 policy 通过，kernel 未知仍保持未知。

每 host 的 O_EXCL election 绑定实际 global rank/PID/config。`local_rank=null` 可以保留，不能猜成 0；host 库 witness 必须属于实际当选进程，每 rank 的 LD_LIBRARY_PATH 必须与该 host witness 一致。逐 host 七个 KML 是探针读取的当前文件身份与 ldd 路径；不是 ns_fem 内部 dladdr 观测。主程序原 public source/build/input/PETSc/ldd 前后闭包另由既有审计验收。

## 每个实际 solver 的证据入口

材料化器自动为各行声明 `runtime-evidence/<run-id>/runtime-execution.json` 的未来路径，不为尚未发生的文件填 hash。实际独立 controller 收尾后写 schema1、kind=`ns_exo_solver_runtime_execution`：

```json
{
  "schema_version": 1,
  "kind": "ns_exo_solver_runtime_execution",
  "scheduler_job_id": "实际 job ID",
  "main_run_directory": "原 public run.output 的绝对路径",
  "main_launch": {"path": "实际小文件", "bytes": 1, "sha256": "完整实测 SHA"},
  "probe_result": {}, "probe_config": {}, "probe_launch": {},
  "native_submission": {}, "native_terminal": {}, "profile_closure": {}
}
```

空对象只是字段示意，真实输入必须是完整指纹。审计重读 result.artifacts 中的原 rank/host/election JSON，不信通用 passed 标记。它核同 job、相同实际 hosts/P/shape、probe 已在 main 前完成、主程序 **所有 runtime affinity samples** 的 CPU/socket/core 稳定且被同 host probe 覆盖、所有 rank 完整和物理核不重用。native terminal 必须实际 SUCCEEDED/0/0；native policy 的 RUNNING 快照、原 dsub 资源、allocation file、query command/cleanup 也独立核对。

新的正式 profile closure 使用旧 kind=`ns_exo_runtime_profile_bootstrap_closure` 的 **schema2**，保留 profile_before/profile_after、rc/error，并新增 `scheduler_job_id/main_launch/probe_result` 指纹关联。旧 consumer004/C6 的 schema1 closure 仍是原始小资格证据，不能当作未来大 solver 的同 job closure。这里定义的是后续 collector 合同，没有修改旧 bootstrap 或 APP。

每个小 proof 读取限 16 MiB，整个 runtime 元数据限 256 MiB；只读审计结束再核原文件不变。主问题、cache/source、数学参数和真实数值门槛均由原 public/数值审计检查。

## 待实际最终输入就绪后使用的命令

以下路径和 SHA 需来自真实最终产物；现在不填虚构值。

```bash
python3 experiments/ddconf/numerics/large_final_audit_plan.py create \
  --declaration experiments/ddconf/plans/large-stabmetric-v1-first-pass.json \
  --manifest "$FINAL_MANIFEST" --manifest-sha256 "$FINAL_MANIFEST_SHA256" \
  --admission-sha256 "$FINAL_ADMISSION_SHA256" \
  --runtime-contract "$RUNTIME_CONTRACT" --runtime-contract-sha256 "$RUNTIME_CONTRACT_SHA256" \
  --output "$NEW_FINAL_PLAN"

python3 experiments/ddconf/numerics/large_batch_audit.py \
  --plan "$NEW_FINAL_PLAN" --output "$NEW_BATCH_SNAPSHOT"

python3 experiments/ddconf/numerics/large_final_audit_plan.py gate-transient \
  --plan "$NEW_FINAL_PLAN" --linear-id linear-p128-hand-001 \
  --transient-id transient-p128-hand-001 --output "$NEW_LINEAR_PREREQUISITE"
```

`gate-transient` 要求同 P/method/case/profile/threads、同 source/build/binary/manifest/admission 的实际 linear 严格通过，并有相同严格 runtime 合同和实际性能资格。未来 transient 尚未运行不会阻塞该条件；其他失败/缺失行仍保留在 batch snapshot。`--linear-repeats 002 003` 仅预声明更多缺失行，不授权执行；同一实际 launch 的复制不能算新 repeat。

观察模式保留原 numerical/evidence acceptance；`timing_qualified=false`，所有 time ratio 和 pooling 必须为空/false。严格模式 runtime 失败单列 `runtime_hardware_or_library_contract_failure`，保留 `numerical_and_original_evidence_acceptance`，不能称为 PDE 数学失败。失败用时从不作速度比分母。完整 frozen KSPSolve 仍是主计时窗口；monitor window 仅诊断。相同 CPU 字段不证明相同频率/cache/NUMA；相同粗几何与维数也不证明相同 transfer/RAP 算子。

`BcDataVerifyMeshCoords` 仍只是 rank0 最多 20 个 local vertices 的打印采样。审计可选记录 checked/mismatches/rank；观测到 mismatch 则拒绝并要求定位，未出现不造缺失错误，0 也不推广为全局 BC/inlet 证明。全几何 E/I/L、原始入口检查和小 J/RHS/BC 是独立层次。

## SDK003 的显式登录侧观测增量

审计另登记 SDK003 `9510a763` 六个原文件（包含最终 observer `9c12b5a` 的原字节），没有改 SDK002 的默认源码或规则。新 contract 必须显式增加：

```json
{
  "native_capture_mode": "external_login_observer_v1",
  "native_wait_seconds": 90,
  "expected_native_user": "nsls_chenrl",
  "observer_source": {"path": "实际小源码", "resolved_path": "同一原路径", "bytes": 17188, "sha256": "0967326146f6fef4c16069128a0c9f1b58c32233cf12d2f0d047205778cd113c"},
  "observer_cli": {"path": "/opt/batch/cli/bin/djob", "resolved_path": "/opt/batch/cli/bin/djob", "bytes": 5805072, "sha256": "0a8a14fdfb418b5917610a57fb1870aa77ff0053c38f00f8f2850dd8daf07af5"}
}
```

这里只示意新增字段，真实 source 路径和其他合同字段仍须完整。该 mode 只允许搭配 `native_exclusive_allocation_v1`；不能给旧 SDK2 填一个新 mode 就继承资格。计算节点不需要 `djob`，也没有 fallback CLI 查询。post-audit 只检查已发生的文件，不调用该登录 CLI。

`config.inputs.native_request` 必须进入每 rank 的 before/after 闭包。独立审计从最终 config 删除审计器内存中的 `config_sha256` 和 inputs 的三项 native 证据，重建完整 pre-native `source_intent`。它按 sort_keys、紧凑 separators、ensure_ascii=False、allow_nan=False 的 UTF-8 JSON 核 SHA，并核 request/response/query 的同一 nonce32hex、created_ns 镜像、原 submission、allocation snapshots、实际 source/CLI、observer host/PID/user/UID、raw own RUNNING job及本机 query/response 时序。只比较同一登录 host 的事件顺序，不假定计算节点与登录节点时钟零偏差。

`worker_python` 是 compute 本地文件。其 descriptor 保留在 intent 中，登录侧 `source_input_scope.compute_local_not_rehashed` 必须明确记录它；不能把登录节点同路径的 Python 当作该节点文件重新核验。其他共享 source/build/profile/review 仍须闭合。七库 witness、CPU 同型、known-mask 矛盾拒绝、同 allocation 主程序 CPU 覆盖及 original numerical gates全部保留。

实际 SDK003/005 在 worker 前因 RUNNING native metadata 缺少 `resReq.affResource` 而失败，不能以 query rc0 洗成资格通过。此版本的 SDK2/3 source 分支继续拒收该表示；SDK004 对这一实际表示的支持须单独登记精确新源码、重算 typed evidence marker及全资源事实，不给旧 source 自动放宽。

SDK004 增量以 `5d706cbc` 的 policy `53aa00e6…` 和五个未变的 SDK3 原文件精确选分支。仅当冗余 `affResource` 键不存在，才核 submitted literal core1、真实 affinityRequest/core1、true hasResourceAffinityReq、actual CPU1、memory/P/N/ppn/exclusive/hosts 和 allocation snapshot 的全部事实；重算 `core_request_evidence_source=running_native_affinity_request_and_actual_allocation`，不补造该键。存在键但 core 为2/空/bool，或任一现存 flag/allocation 矛盾均拒绝。

实际006的成功 terminal 也可省略该冗余键。因此 SDK4 的离线 terminal 规则只在已核同 job 的 RUNNING 完整指纹与 request/probe 链后，联合 terminal 自身全部现存资源事实和 SUCCEEDED/0/0 验收，另列 `same_job_verified_RUNNING_and_terminal_actual_core_allocation`。未给已核 RUNNING proof、proof 换 job、FAILED terminal 或现存冲突仍拒绝；SDK2/3 默认规则保持。

`replay_external_native_probe.py` 只读闭合小原件并复核上述资源链。它需要显式 jobID、expected_native_user、预声明 CPU 类别文件 SHA 和原始 config/result/launch/native-terminal 路径，支持 archive-index。其输出明确 `same_job_main_cpu_coverage_observed=false`、`main_PDE_executions=0`、`performance_scaling_qualified=false`；small probe 的硬件资格不能跨作业套给 P128/P256。
