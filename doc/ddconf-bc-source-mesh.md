# 显式 BC 源与 PETSc 拓扑缓存

`ns_fem -bc_source_mesh original.e` 指定 Exodus nodal fields、SideSets 名称和 ID 的来源；省略时仍使用 `-mesh`，保留默认 Exodus 路径。`-mesh` 只决定求解拓扑的加载文件。两路径会在实际日志中分别打印，`-bc_audit_only` 也必须打开 BC source，不能误把 PETSc HDF5 当作 Exodus。

BC 审计在 CreateMesh 前早退，只说明 BC source 已读取并审计，不说明 HDF5 cache 几何/labels 正确。当前没有增加一个含糊的 `-audit_mesh` 别名。

## 公共入口合同

原 case 不需要改动。Exodus 双输入可单独增加 `bc_source_mesh`，不会自动改变场采样策略。PETSc cache case 必须显式声明：

```json
{
  "mesh": "geometry/cache/y30/topology.h5",
  "mesh_format": "petsc_hdf5",
  "mesh_name": "ns_exo_topology",
  "bc_source_mesh": "geometry/y30/fine.e",
  "mesh_cache_admission": "geometry/cache/y30/admission.json",
  "boundary": "cases/boundary/y30/boundary.json"
}
```

`mesh_format` 默认为 `exodus`；cache 固定名 `ns_exo_topology`、PETSc storage `3.0.0`、无 named distribution。入口不自动降到 legacy format、不自动重建/补写 SideSets，也不接受将 generation receipt 改名作为 admission。

`selected_inputs` 将 topology、显式 BC source、admission、boundary JSON 和其时间表/出口参数纳入同一输入 closure，全部记录 SHA/大小并在执行后重查。metadata 的 `mesh_inputs` 单独记录格式、两个实际路径、是否默认回退、mesh_name 和 admission 身份；argv 中显式传递 source 和 HDF5 DM 名。新结构参数禁止从未建模的 `--` override 或 profile 文件藏入。

第一层 admission 为 `schema_version=1`、`kind=ns_exo_mesh_cache_admission`、`scope=topology_coordinates_labels_equivalence`，要求包括 producer/runtime 一致性在内的五项 checks 全真，当前 source/cache SHA 与大小匹配、固定 storage/name/distribution，且存在完整 producer、actual ldd PETSc、probe binary/build、source probe 与 1/2/4-rank cache probes 身份。它只证明固定 cache 的拓扑/坐标/全部 label 物理等价，不要求公共求解器先成功，避免循环依赖。原始 probe/launch 证据由缓存工具保留，admission 固定其文件指纹。

第二层再用 ns_fem 检查 BC、free DOF、冻结 J/RHS 与真实残差；这一层失败不能被第一层 passed 覆盖。HDF magic 只是文件粗检，不能替代 admission。

## 显式冻结系统诊断

公共 `run.py run ... --phase linear --frozen-export` 生成该 run 下固定的 `frozen-*` 文件。它只支持单一冻结求解，不支持 composition compare。CLI 负责固定导出前缀，禁止 raw `-bench_frozen_export_prefix` override；请求后缺少任一文件即 evidence fail。

- `frozen-jacobian.bin`：PETSc binary J。
- `frozen-rhs-{solution,x,y,z,component}.bin`：RHS 以及按同一全局顺序排列的物理 DOF key。
- `frozen-solution-{solution,x,y,z,component}.bin`：Krylov step 与对应 key。

导出复用已有的物理 DOF helper，在 `BENCH frozen` 的完整 KSPSolve 时间窗口之后执行，默认没有导出。诊断开关进入配置身份，输出文件另行哈希；不能把含导出的 process 时间与普通性能运行合并。

冻结 J 的行、列都按 `(component,x,y,z)` 重新对应；编号、layout 或 ASM 分区不同不等于物理系统不同。预声明比较容差为 J/RHS `rtol=1e-11, atol=1e-12`。不同 ASM 下近似 Krylov step 不作 1e-10 逐值相等要求；两者及物理重排后的交叉真残差必须满足原 solver target。坐标 key 采用已有 compare_dofs 的 12 位小数合同，重复物理 key 拒绝。

## 验证边界

控制器 fixtures 检查默认回退、双输入闭包、generation/缺 reader proof/错误存储格式/文件变更拒绝及显式导出留证。Linux entry/build/runtime/campaign 和独立 CSR negative controls 均通过。

已在唯一 SZ 作业 `2182312` 完成上述小 y30 矩阵：4-rank、单节点 `cn12067`、显式 `sm,self`、900s 预算，实际 10 个子 launch 依次通过，调度和顶层 validation 均通过。没有 MMS、37M 转换、扩大 P 或额外作业，也未修改 v6。

- 几何/存储层：2176 vertices、8477 tetrahedra，1/2/4-rank cache 与 source 的全部实体/全部 8 种 label 指纹一致；Face Sets 与 inlet/wall/outlet 命名标签保留，2936 boundary faces 按 ID 唯一覆盖，面积和外法向指纹一致。
- BC/FE 层：默认与显式 BC source 的审计签名完全一致；两拓扑路径均为 4432 free DOF。layout 从 `211bf4a4a3dbf023` 变为 `bf43b5e2d05bd6df`，没有把分区/编号变化误判为物理差异。
- 冻结系统层：按物理 DOF 同时重排行列后 J 最大差 `1.33227e-15`，RHS 差为零；预声明 J/RHS 容差全部通过。own/cross 真残差约 `2.73337e-5` 与 `1.84900e-5`，均低于原 target `3.41287e-5`。近似 Krylov step 最大差 `0.07127` 只作报告，没有声称逐值一致。

求解器 fresh build 的编译源为 `e2aa3d0`，执行控制器源为 `4a41a2b`，数值源码集合相同；binary SHA256 `df6b27f7426718b447794a7ffef25f65bd970e7e8c45fdbfeeb73bfe8235f8ce`。缓存工具使用 B 的独立 pinned build `8aed08a2` / `6362bead...`，两套 source/build/实际 PETSc 与原始文件身份分别留存。

紧凑证据：[mesh-cache-y30-validation-summary.json](../experiments/ddconf/evidence/20261119/mesh-cache-y30-validation-summary.json)。完整原始数据在 `/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-bc-source-dev-20261119/ns-exo/runs/ddconf/cache-y30-p4-pilot` 及同目录旁 `cache-y30-p4-pilot-solvers`。这些结果只支持 toy 缓存可行性和正确性，不支持加速结论，也不能作为 37M cache admission。
