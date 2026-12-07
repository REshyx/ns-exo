# ns-exo 新实验实现记录

本记录保存本轮新研究与实现事实，不计入正式性能结果。正式数值证据须来自新的 `runs/ddconf/` 运行。

## 外部四面体生成依赖

本轮代码研究发现，已安装 PETSc 的 ctetgen C 头文件暴露 `edgelist`，但其当前实现不读取 `in->numberofedges`。因此不能通过填写该字段就宣称中心线约束生效。

E1 使用 VESPA 仓库已经保存的、未修改的 TetGen 1.6 源码建立独立实验依赖，并实际检查输出边。未修改 VESPA SHYX 节点或其 XML。

| 文件 | SHA256 |
|---|---|
| 原始源码压缩包 | `49fb473cfad813f8c0969a67203e74495bc08a27cf930451bcabb696612938c9` |
| tetgen.cxx | `622d043ed2fb20f3807ce78bc524c5ddc7f12425990cd3eccfcc8f97ddb87bea` |
| predicates.cxx | `ee3d87b61c915109f44ff66d7809da3504c0159309242ecad104a703754d2a69` |
| tetgen.h | `50afcf03c480629284548b6f137caa7fc1839b5fa06657649ced6231f14ef32e` |

依赖构建采用 `-DTETLIBRARY`；tetgen 使用 `-O2 -fPIC`，几何谓词使用 `-O0 -fPIC`。源码、LICENSE、构建日志和库校验和保存在：

- Dawn：`/work1/siat_crl_2/SHYX/SoftWare/petsc/ddconf-deps-20261119/TetGen-1.6.0`
- szcs：`/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-deps-20261119/TetGen-1.6.0`

生成 driver 及其参数、版本与源码身份进入 ns-exo；依赖绝对安装路径通过环境配置传入，不写死在公共数值代码中。

## 大规模实验前的内存检查

当前 `src/common/bc_data.cxx` 的 `BcDataReadExodus` 在 rank zero 读取全体体网格节点的坐标和边界字段，并广播、复制到每个 MPI rank。坐标、法向、幅值与压力共八个 double 数组量，另有查找网格及临时存储，不能按局部自由度估算这部分内存。

按该实现，单 rank 的八个字段约需 `64 * N_nodes` 字节。正式扩大网格和进程数前，须测量实际每 rank/每节点内存并评估其复制成本。压缩边界数据、分布式采样或并行输入应单独研究、验证，不在 E0–E2 首轮中无验证地切换默认语义。

## 分支与运行身份

Windows 三个 agent 使用独立 clone checkout，分别在 `codex/ddconf-entry`、`codex/ddconf-szcs`、`codex/ddconf-numerics` 开发。集成分支为 `codex/ddconf-integration`。受管 worktree 创建未完成，核实没有新增 worktree 后采用独立 clone；各分支提交通过 Git fetch/merge 集成，不复制工作区改动。

两端原 ns-exo 已收到计划提交并切换集成分支；计划同步没有重编或替换原有求解器。实现开发使用独立目录，正式合并后的计算再冻结新的二进制运行。
