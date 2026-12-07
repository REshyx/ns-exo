# 拓扑缓存小验证的成本口径与剩余开销

这里记录新的 SZCS 2182987 实测，不是 37M 转换或求解加速结论。完整小验证
已通过 raw/native/indexed 三方记录、P=1/2/4 cache reader、五项负对照、BC/full
inlet、4432 free DOF、冻结 J/RHS 和原 target 真残差门槛。完整 gate 的原始路径
及 fingerprint 在独立 compact 中保存；原失败 pilot 没有删除或改成成功。

生产工具固定为 `afb4954a1ecd01f2957ea89963d41ff9aed464b1`，binary SHA256
`4dd69959598dd18d9d68b2e0442e869e020fb80c4dfb1828102c611ebea17819`；工具
源码与 remote build 均 immutable。实际依赖仍为 pinned PETSc 3.25 development
版，具体 ldd/build/launch 身份以 compact 引用的原始 receipt 为准。

## 同 binary 的顺序小样本

两项均用 indexed backend、一次一 rank 写 y30，按 baseline 然后 reuse 的固定
顺序执行。每组完整 E/I/L 为 41195/33908/96739 records，共 20,233,184 bytes。
三份 exhaustive-bytewise comparison 均通过，同一 physical fingerprint，reader
ranks 为 1/2/4。优化改变原始 L 文件顺序，比较的是外排后的全部字节。

| 阶段，秒 | baseline | builtin key reuse |
| --- | ---: | ---: |
| source load | 0.087827 | 0.088207 |
| 全部 stream，含 preflight/metadata | 1.433411 | 1.256252 |
| preflight/metadata，按不重叠差额计算 | 0.017464 | 0.039028 |
| E/I 阶段；reuse 同时写 2E 个 L | 0.808061 | 1.094872 |
| 剩余 L 及 close | 0.607886 | 0.122352 |
| HDF5 write | 1.288582 | 1.586710 |
| load + 全部 stream + HDF5 write | 2.809820 | 2.931169 |

reuse 的实际 proof 为 41195 个 owned points，depth/celltype 各 41195 个真实
memberships，复用 82390=2E 个 keys。complete HWM 分别为 111718400 和
111222784 bytes。

这个微例的完整 stream 阶段减少约 12.36%，但总转换没有优势。不能把挪走的
L 阶段单独相除作为加速比，也不能把 HDF5 小文件/metadata 的波动归因于 key
复用。这是单次顺序观察，没有随机化、统计显著性或跨机器普适性结论。

证据：`experiments/ddconf/evidence/20261120/stream-pilot-004-cost-audit.json`。
包含 source 前后、cache、producer/build/ldd、实际 ranks/hosts、launch、逐阶段
时间、proof、三个完整比较和整体 PASS 的原始绝对路径与 SHA256。

## 大转换预算与后续可选优化

在新 raw oracle 确认前，82.55GB 是带边界覆盖/Euler 假设的模型，不是已测输出。
它约为小例 payload 的 4080 倍；直接比例外推只适合粗略排预算，不能证明时限。
结合两次独立小 pilot 的波动，可暂把 stream 按约 5–9ks 筹划，另外保留 source
interpolation、HDF5、raw oracle、外排序和逐字节比较的预算。大型实际阶段进度
才决定是否改下一 cohort；不在当前 pinned producer 上热改。

剩余源码成本包括：

- `mesh_cache.cxx::PhysicalKey` 对实体调用 DMPlex closure；`ConeKeys` 对实际
  子实体再调用它。builtin reuse 只省两份 L 的重复 PhysicalKey。
- `mesh_stream_format.hxx::PackLabel` 调用 `ReadKey`，后者再次分配小 vector、
  PackKey 并验证 canonical key；即使 key 已由 PhysicalKey 验过，仍有这项成本。
- 当前 external sorter 使用串行 `std::sort`；预留 16 cores 不代表 16 worker
  吞吐，也没有据此缩短时间估计。

若大型实测确认编码为瓶颈，下一独立候选可以是对“已严格验证的 key”提供 L
编码路径，先做完整 LE fixture、原生/优化前后的全记录穷尽比较和 FEM 门槛。
不能只凭调用次数宣布收益，也不为这些候选延期当前已通过的小 gate。

## 中心线的轻量独立检查

当前 patient graph 的 union-find 审计证实：3773 vertices、3772 edge records、
**1 个连通分量、cycle rank 0**，无 self-loop/重复无向边；degree 1/2/3 分别为
60/3655/58，60 个 listed terminals 恰好覆盖 degree-1 节点。该判断基于逐边
连通性，而非只看 V/E。remote v6 formal input 与当前本地文件 SHA256 相同。

证据：`experiments/ddconf/evidence/20261120/patient-centerline-graph-audit.json`。
它只证明该 1D 输入为连通 tree，不证明 volume Euler characteristic 或解剖。
若新的完整 volume oracle 后续显示不同拓扑，可研究 1D coarse space 是否漏掉
回路模式；固定完整 PLC 的 centerline-Steiner tetrahedral coarse mesh 仍可能
保留 volume 拓扑，不能把两种方法混为一种失真结论。
