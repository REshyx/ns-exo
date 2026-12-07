# Runtime 多采样窗口的消费者适配

原正式 hand job2187175 在主程序启动前 FAILED10001/jobExit1。
SDK004 probe producer 通过，但正式 SDK001 的独立消费者错误地要求
`len(runtime_rank_records)==P`；P128 实际由两个采样窗口产生256条 envelope，
每个 rank 恰好两条。因此旧 gate 拒绝，未启动 hand PDE。旧 SDK、原生终态、
profile closure、原 SDK fresh finalize 的 false 与缺失 public run 全部保留。

源码路径明确：冻结 APP4c `rank_wrapper.py` 以两秒时间窗分别选取每 host sampler；
`runtime_affinity.py` 每窗口写独立 runtime-affinity 文件；`launch.py` 将这些文件的
`ranks` 列表逐个 extend。一个 MPI rank 有多份 envelope 是原格式允许的表示，
不能由 envelope 数量推断多了 MPI rank。

最小修改仅在 `large_runtime_audit.launch_rows`：

- startup 仍严格恰 P 个整数 rank，PID/host process、CPU 与物理 core 唯一；
- runtime 必须是列表，覆盖恰好0..P-1整数 rank，允许长度大于 P；
- 不转 dict、不挑第一条或最后一条，所有 envelope 和所有非空 sample 都检查；
- 每条 host 与 startup 一致，CPU/socket/core 不迁移，时间位于原 launch 区间；
- 新接纳的多 envelope 表示每条都须有原 context，全部按原 mask/cgroup 规则检查。
  旧单窗口的 context 规则保持原样；已知 mask 矛盾仍一律拒绝，unknown 不改成 observed。

原 runtime envelope 没有 PID 字段，修复不补造 PID。startup 的真实 PID 仍唯一，
已 pin 的 sampler 源码从该 startup PID 读取 `/proc`。实际 cold replay 还独立核两个
原始 window 文件的指纹及其 envelope multiset 与原 launch aggregate 完全一致。
没有改 APP、launcher、probe、runtime合同、CPP数值、profile 或容差。

`verify/check-runtime-multiwindow.py` 提供旧单窗/合法多窗正例及 probe/main 两侧的
隐藏早窗/晚窗坏CPU、坏context、空samples、空context、异host、越界时间、缺rank、
bool rank、重复startup等22控制。任何一个坏窗口仍拒绝；额外窗口不提供擦除错误的途径。

实际 hand 原件为343文件/7,045,179B，归档 tar266809B、SHA
`df5556710d0ba89091ae58d582914b9b6c24247b6704f51bd0381ed59db2c181`。
原 launch1271613B/SHA9a7aae82…，原 producer392196B/SHAfc8c7887…；
两个真实窗口897570901/897570902各128条。冷重放只得出硬件观察与原 RUNNING handshake
可按新消费者重建：原 terminal 仍 FAILED，原 final 仍 false，main未尝试，PDE=null，
performance_qualified=false，不把它重标为正式成功或性能数据。

```bash
python3 verify/check-runtime-multiwindow.py --output FRESH.json \
  --actual-index ACTUAL_HAND_2187175_ARCHIVE_RESOLUTION_INDEX
```

此命令只读冷原件/小合成记录，不查询原生状态、不运行 MPI。新的 SDK/明确 protocol retry
由 ROOT 另行审查，不占用002/003计时重复，也不修改原 hand001 或原24行计划。
