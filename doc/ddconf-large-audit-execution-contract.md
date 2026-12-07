# 正式大例的只读批量审计合同

这是 v9 几何证明之后、修复数值 cohort 的实际 run 验收入口；新 [f623 六组真实三步小门槛](ddconf-stabmetric-six-ts-independent-audit.md) 已通过，生产 consumer 仍须新完整 gate，尚无 P128/P256 求解或大例积分成功结论。旧551结果与held计划保持历史身份。工具不调用 scheduler/MPI、不改运行 profile/FEM、不导出大 J，也不重复扫描大型 mesh/library。应在各自 job 终态后调用；运行中的缺文件只表示本次快照未通过，不擅自断言 scheduler 已失败。

```bash
python3 /absolute/fresh-auditor/experiments/ddconf/numerics/large_batch_audit.py \
  --plan /absolute/reviewed-run-plan.json --output /absolute/new-batch-audit.json
```

离线回放可重复加 `--archive-index /absolute/hash-index.json`。原单次入口仍可用 `large_run_audit.py --run-dirs ABS128 ABS256 --scaling-layout 128:1x128 --scaling-layout 256:2x128 --output NEW.json`。

## 最小输入

每个 run 需要实际 `run.json`、`result.json`、`solve.log`、`options.txt`、`launch-evidence.json`；还需其 hash 闭包引用的原 frozen/resolved manifest、build receipt、该计划所选 schema2 admission、当前 P 的真实 cache-reader stream/launch 小 proof。早期 P128 容量门槛可使用当时的 `[128]` 证书；两 P 正式求解统一使用最终 `[128,256]`。hand/graph 大文件本身通过已捕获 before/after 输入指纹识别；不把它们在本次审计重新全读一遍，也不要求大 J 导出。

批量 plan 是**预期清单**。必须显式列出待验的每个 run，正常矩阵是 P128/P256 × RAS/hand/centerline × linear/transient 的 12 行，构造 run 另列。没有列出的组合不在报告范围；缺失、失败和 deadline 行保留，不能删掉后声称全矩阵通过。相同 actual launch 证据被复制到另一个目录时不算新 repeat。

以下仅示范两个线性行，须用真实目录、case 与 final admission SHA 填齐后才能运行；它不是完整 12 行或已完成的执行。

```json
{
  "schema_version": 1,
  "kind": "ns_exo_large_run_audit_plan",
  "expected_cohort": {
    "source_commit": "4c6568e0f26e07753e51864671a60892e298b376",
    "numerical_source_sha256": "f623735c2cf65f4f2ef41fa40f12265afd29e04089b8c041fe6ac945d6f374c6",
    "binary_sha256": "923322974d3cf6a69b560334d68a3c0d6e27a1c1feeb2602b6b8a3af1d6e035b",
    "build_receipt_sha256": "fb1c18f75aae05084990d77c26e7768953dbd6d115a3f7736513781384f974df",
    "actual_libpetsc_sha256": "48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502",
    "mesh_format": "petsc_hdf5",
    "final_admission_sha256": "<fill actual final admission SHA256>"
  },
  "scaling_layouts": ["128:1x128", "256:2x128"],
  "require_transfer_diagnostics": true,
  "runs": [
    {"id": "p128-ras-linear", "directory": "/absolute/p128-ras-linear",
     "expected": {"case": "<actual-case>", "method": "ras", "phase": "linear",
                  "profile": "controlled", "role": "formal", "ranks": 128, "threads_per_rank": 1}},
    {"id": "p256-ras-linear", "directory": "/absolute/p256-ras-linear",
     "expected": {"case": "<actual-case>", "method": "ras", "phase": "linear",
                  "profile": "controlled", "role": "formal", "ranks": 256, "threads_per_rank": 1}}
  ]
}
```

formal 行必须 pin source、数值源码、binary、final cache admission 并声明 actual-layout 设计；可另 pin build-receipt SHA。相应 source 改变后更新 plan，不能沿用 v9 名称猜测。两 P 的 solver 均应引用同一最终 admission（实际 readers 包含 128/256），不能用只含 P128 的旧文件做严格比较。每行分别输出 `independent_run_acceptance` 与 `execution_contract`，后者同时核清单角色、case/method/phase/profile、实际 P、源/binary/library/admission 和所需 transfer 诊断。一个通过的小例即使目录被改名 P128，也不会因此通过清单。

仅同 case/method/phase/profile 产生比较；完整 frozen KSPSolve 是线性主时间，TS 使用完整 TSSolve，construction 不混入求解。实际 PM/transport 环境还须一致；跨节点形状只有在 plan 显式声明并与 actual rank records 相符时才允许该扩展设计，仍不作为同布局 repeat。失败用时不作比值分母。

## 早期容量门槛与最终求解分开

实际 P128 reader/exhaustive/admission `[128]` 通过后，可立即使用这份旧证书创建独立 case manifest，执行 P128 `phase=mesh` 容量门槛；P256 reader 可同时独立排程，均只读同一个冻结 cache。早期容量 plan 只列这一个 mesh run，`scaling_layouts=["128:1x128"]`，pin 当时 source/binary/build/library 和原 `[128]` admission SHA。字段名 `expected_cohort.final_admission_sha256` 在此表示**该容量计划所选的证书**，实现不据这个名称硬要求 reader 集合为 `[128,256]`。入口和审计仍要求本文件实际 P128 proof，不能拿小 P 证书代用。

容量通过只说明实际构造完成、cells/free DOF 和资源窗口已测。该行的 `linear_applicable=false`、`linear_passed=null`、`three_step_transient_passed=null`；没有 KSP/SNES 记录是这个 scope 的正常行为。它不能改名为线性或积分成功，也不需要为了 reader 集合扩展而重写或重跑这个早期门槛。

新增 P256 reader/exhaustive proof 后写**全新** `[128,256]` final admission、全新 case manifest 和独立 solver plan；12 个两 P linear/transient run 统一 pin 新证书。旧 `[128]` 文件、早期 mesh 的原 `run.json/result.json`、输入闭包、审计及容量结果全部保留，不替换成新证书 hash。早期 mesh 不强塞进最终 solver plan，也不计入其 12 行覆盖或求解成功数；后续容量预算可以引用它的原层级证据。

若把旧 mesh 误列在 pin 新证书的 plan，批量报告会给 `execution_or_diagnostic_contract_mismatch` / admission identity 不同，同时保留其原 `independent_run_acceptance`、构造层级和原证书。这个清单/cohort 错配不能描述为 PDE 不收敛或数值退化。正确做法是分开两个计划和 scope，不删除旧行、不修改原证据，也不放宽 final solver 的共同证书要求。

## 当前数学和完成门槛

`src/fem/ns_exo_overlap_test.cxx:4567` 的 `BenchFrozenSystem` 从零自由向量、零 udot 构造 `rhs=-F(dt/2,initial,0)`，Jacobian shift 为 `2/dt`；它没有接受任何 TS step。审计独立核实际 `t`/`shift`、同次 RHS norm 和 KSP 真残差。原容差取经 hash 验证的 frozen manifest/profile，再与实际 argv、saved options 核对，不能用追加的宽松 `-ksp_rtol` 或伪造显示 target 替换原 profile。

controlled 为 `dt=.001`、BDF2、adapt none、newtonls。应用在 `TSSetFromOptions` 后调用 `TSSetTimeStep(user.dt)`（4796 行），同时写稳定化 constants，并打印实际 dt。transient 必须 accepted=3、rejected=0、正常 TS reason、终点 .003、有限非负解范数；每次 outer KSP 均须合法 norm reason 且满足原 `max(atol,rtol*rhs_norm)`。

另外解析全部 raw `Nonlinear solve ... reason ... iterations ...`。只接受当前默认 norm 收敛 `CONVERGED_FNORM_ABS/RELATIVE`、`CONVERGED_SNORM_RELATIVE`；拒绝任何 DIVERGED、CONVERGED_ITS、USER、未知/坏格式、缺行和未审 nested/prefixed SNES。逐 SNES 迭代和必须等于 BENCH 的 `newton_iterations`，全部 outer KSP 迭代和必须等于 `linear_iterations`。没有真实三步数据时不会用 synthetic 正例冒充执行。

这套至少四条 reason 的下界只用于已核 FEM 数值源码 `558806...` 或独立重审后的 `f623735c...`、实际 PETSc `48cd...` 的新起点 BDF2/dt=.001/none/t0=0 协议；两段实现的数值结果不能混池。新源码与实际 PETSc 的逐函数/BDF2阶段依据见 [协议独立源核](ddconf-f623-protocol-independent-review.md)，四次SNES调用的条件和实际迭代累计分开检查。PETSc startup 先做半步 SNESSolve，再对每个完整 step 求解；因此三步不能硬等三次 SNES。负 SNES reason 会拒绝 stage，max_snes_failures=1 的非 FUNCTION_DOMAIN 首次失败即置 TS 失败，FUNCTION_DOMAIN 仍拒绝 stage。仍显式验全部 raw reason，不靠 TS 最终状态推断。其他 dt/order/TS/source/library 不外推这条下界，而按 scope 拒绝；冻结 linear 不要求 SNES 记录。

## 实际配置与默认值分开

- `actual_observed`：BENCH 的 active composition、实际 dt、ASM 子域计数、coarse setup 窗口和可见 smoother 记录。RAS 实际 composition 为 none；hand/CL 必须匹配请求的 additive/multiplicative。
- `options_intent`：原 options DB 中的 outer/local/coarse/post 参数；它不等于完整 object introspection。
- `source_inferred`：经实际 build inventory 绑定的源流程。`centerline_pc.cxx:269` 默认 coarse preonly+LU/MUMPS、coarse_ prefix，随后读取选项；multiplicative 每 apply 两次 local，默认 pre/post 复用 inner，显式 bench_post_ilu_levels 才创建独立 post。未知源码不猜测。BENCH coarse_factor 是报告窗口，不当作独立 factorization 次数或全部粗层更新时间。

正式 controlled 保持不加 view。实际 PETSc `itcl.c:546` 读取带 prefix 的 ksp_view，`itfunc.c:982` 在每个 KSPSolve 尾调用 view；因此 coarse_ksp_view 每次粗 apply 都输出，并进入求解窗口。`asm.c:39–49` 默认只显示 rank0 首个 block，ascii_info_detail 才显示全部；`shellpc.c:284` 只有注册自定义 view 才递归，当前 ns-exo Shell 没有这个 callback，outer view 看不到 inner ASM。默认因子提供者没有完整实际 view 时继续标 source-inferred，不把选项或源码默认写成已观测。这里没有为诊断新增计算作业。

## 3D hand 与 1D CL

hand/coarse-on/off 的 `transfer_remote`、`transfer_assembly`、`transfer` 逐字段与 raw/result 核对。验证 moved=repaired+unresolved、logical bytes=request+response、actual bbox ranks、finite timings/weights，以及剩余 snap 与 unresolved 一致，报告 query/repair、max snap、零传递行和 wrap centroid exact/nearest 计数。unresolved 可保留本地 nearest projection；它不等于独立证明点在全局粗域外，这种 fallback 仍可能依赖 partition。非零投影没有被改成零门槛。

CL 是读取 graph 的 1D 粗空间，不是 Steiner 四面体生成。实际 segments 与 transfer coarse_dofs、graph/radii/terminal 字节身份、运行的 operator/basis/search/pressure support 保持上一版严格审计；mesh coarse=0/0 只表示无 3D coarse DM。主输出名称为 `same_coarse_geometry_and_counts_time_ratio`；旧 `strict_same_coarse_work_time_ratio` 保留为 deprecated 别名，其 scope 仅指粗几何与全局维数/计数相同，不能称相同粗校正算子。transfer/RAP identity 未测时保持 unmeasured；hand snap>0 同时标 possible partition-dependent fallback。两 P 粗大小或几何身份变化时仍可列 policy 时间，但该几何/计数比值为空。

本轮只读回放：C5 两份真实 mesh/linear 小 run、28 类 synthetic 数值/SNES 失败、15 类批量/transfer 反例、16 类 CL 身份与 8 类布局控制通过；另重读旧 v6 y30 独立 3D 粗网格 raw 诊断（1291 moved、0 repaired、1291 snapped），源码模块与当前字节相同。这些不构成新临床 hand、大例或三步积分成果。
