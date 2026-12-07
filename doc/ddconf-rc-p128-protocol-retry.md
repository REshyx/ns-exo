# RC-v4 P128 的独立004前瞻重试

固定旧native2191858(hand)、2191876(centerline)均在硬件命令成功后、main启动前，由consumer的 `Host PETSc loader path differs` 检查拒绝。原001/native FAILED/one-shot final false永久保留，不记成数值不收敛，也不用失败时间作性能分母。

`numerics/large_rc_p128_retry_plan.py` 仅复用既有32MiB有界JSON/指纹/新文件写入工具，严格接受ROOT已发布SDK004 source2281a7c、consumer1704f3ad、source-index f509ee10与publication0c454ebd的完整精确指纹。核实际publication28步、installed前后、registered/legacy/无B导入、原RC注册/容量finalizer/形式controller字节未变。不是一个允许任意cohort注册的新入口。

输入为父plan、SDK index/publication、两方法各自原execution/native JSON/finalization stdout，共9个小文件的完整path/bytes/SHA。源严格限定已注册9d1/NUM183999/bin21498/build231a/PETSc48，父plan原24行、物理profile controlled_rc_graph、strict CPU/NEON/TCP与1×128/2×128布局均保持。两份原preparation还必须绑定同父plan、manifest/admission、P128/方法、multiplicative/weight1/无extra和同formal controller。

输出仅append `linear-p128-hand-004` 与 `linear-p128-centerline-004`：原24行及runtime/materialization所有字段逐结构不变，既有002/003计时编号不占用，原失败不覆盖，新增行的PDE/performance均未接受。保留原同cohort/P128 capacity-final引用，**不重做也不在此重新授予容量资格**；实际新prepare仍由原finalizer重新核原件。尚未执行的P256等原行可以使用新同cohort SDK，但各自P的实际容量、每job probe/main覆盖与独立终态门槛一项不免除。

ROOT实际生成一次fresh plan后，重试线性request从原对应request改 `run_id=plan_id=linear-p128-<method>-004`、fresh submission/control/runtime目录，以及 `files.final_plan` 为新26行plan的真实FP；数学/profile/输入/CPU/时间预算保持原审定，resource basis注明protocol retry。源码APP和旧SDK不改。

只有004真实通过原numeric/runtime/native完整独立审计后，才可作为本方法TS及后续重复的baseline。TS request必须显式设置 `linear_prerequisite_id=linear-p128-<method>-004`，并引用新plan；既有 `gate_transient` 已允许该显式同P/方法ID并重审actual strict batch，无需放宽代码。未执行TS和其他失败行仍保留。

线性002/003的request在当前schema下 `linear_prerequisite_id` 必须仍为null；不能发明一个flag声称自动实现重复前置。ROOT须在每次重复启动前独立核本方法004的strict passed审计，并把该proof留进operator review。重复必须是新的真实native/public launch，不能复制同一次输出。

测试命令显式提供真实SDK004两JSON作为cold format输入；失败/父plan都明确synthetic，不冒充真实重试。实际生成CLI对9个输入均要求 `--<name>-sha256`，输出必须全新。生成器不查询/提交/启动MPI，不hash大payload；ROOT另授权后才可物化一个新metadata计划。
