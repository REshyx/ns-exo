# 小 backend gate 的独立数值 APP 入口

`stream_cache_validation.py` 增加显式成对选项 `--project` 与
`--expected-cohort`。四项 cohort 必须独立审定；共享 guard 核实 clean frozen
实际 Git source、数值源码 inventory、完整 build receipt、执行 binary 与
loader-selected PETSc。utility SDK 和数值 APP 的来源分别记录，不把工具
改动当作数学源码更新。未给这两个选项时保留历史本项目行为。

`--transport` 可明确选择 `sm,self` 或 `tcp,sm,self`；默认仍为历史
`sm,self`，实际每个 rank 必须与所声明的环境一致。它只描述所记录环境，
不声称 UCX 最终 wire transport。

新候选完整 gate 仍包含 raw oracle、同 binary indexed baseline/reuse、
1/2/4 reader 的穷尽 E/I/L 与几何比较、五类 negative、原 native reference、
完整 raw inlet/两 BC-source-only、一个 mesh consumer 及两种存储的新冻结
J/RHS/原 target 真残差。六个存储/几何与五个 BC/求解 consumer 共十一 MPI child，
旧消费者数值输出不填入新结果。`validation.commands` 保留原
`name/argv/returncode/error/log/expected_failure` 字段，`backend_gate.py`
的 schema 不改变，供独立 resume controller 严格绑定当前 validator。

该入口用于 `40a2be4` 的 64 KiB 输出缓冲候选做 native O2/EVP + NetCDF
完整小 gate。已有 portable 小记录差分只能作为先决条件；在新的真实完整
gate、实际应用源码/库/输入证明和根审查闭合以前，不部署到正在运行的
A37/B61，也不声称大 I/O 提速。预定 consumer 是独立的 APP4c/f623/923；
具体 source/build/driver SHA 以新 SDK 真实 clean build 的 receipt 为准。

本地入口/拒收反例：`python verify/check-stream-consumer-project.py`。
它不运行 MPI、PDE 或大数据。实际完整 CLI、导入、工具身份和原生 submission
预览必须在新 SDK 上另外生成，审查后由根唯一提交。
