# ns-exo

> 全身动脉树的 P1–P1 稳定化 FEM 瞬态血流求解器（PETSc 3.25.3），配套 4,934 万四面体、
> 715 出口 RCR 的全身算例。代码在四台机器上流转：本机（唯一权威）、BSCC-T6、
> szcs 深超二期、Dawn（曙光）。

## 先读

| 想知道 | 打开 |
|---|---|
| 四台怎么分工、分支怎么开、怎么同步、哪些事禁止 | [`AGENTS.md`](AGENTS.md) |
| 术语（粗层、wrap、`|W|`、R(N)…） | [`GLOSSARY.md`](GLOSSARY.md) |
| 134 篇文档按主题分组 | [`doc/INDEX.md`](doc/INDEX.md) |
| 按时间的实验记录与结论 | [`doc/ddconf-execution-log.md`](doc/ddconf-execution-log.md) |
| 每条结论的回执（JSON） | [`experiments/ddconf/evidence/`](experiments/ddconf/evidence/) |
| 2026-11 的构建与验证全史 | [`doc/history/README-2026-11.md`](doc/history/README-2026-11.md) |

## 快速开始

```bash
# 构建（Dawn 的冻结依赖；其它机器见 AGENTS.md §0/§4）
cd /work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo
source ./dawn-env.sh
make -j2 ns_fem ns_fvm

# 正式实验只走公开入口：它会写 build/ddconf-builds/<id>/receipt.json
python3 experiments/ddconf/build.py -j 8

# 提交前两项检查（AGENTS.md §2 强制）
python3 verify/check-repo-hygiene.py
python3 verify/check-doc-boundary.py
```

## 目录

| 目录 | 内容 |
|---|---|
| `src/` | 求解器源码（FEM/FVM、中心线预条件子、wrap、子通信域） |
| `cases/` | 边界配置与算例清单（`boundary.json`、`inputs.json`） |
| `geometry/` | 网格与中心线；大输入按 `.gitignore` 留在 Git 外，用 `catalog.json` 记哈希 |
| `recipes/` | 可复现的启动配置（work5 / work5-FVM / work6 / work7 …） |
| `experiments/ddconf/` | 启动/提交流程、平台适配、按日期的 `evidence/` 回执 |
| `verify/` | 检查器与回归脚本（`check-*.py`、`*.job`） |
| `tools/` | 可移植工具（Exodus、VTKHDF、坐标缩放、打包） |
| `machines/` | 四台机器的访问声明（3 个键）与 `mx` 命令 |
| `config/` | PETSc 版本与补丁 |
| `doc/` | 协议、设计、结果、审计、交接；入口是 `doc/INDEX.md` |

## 当前流程

- 只有本机 `main` 上的提交算数；T6 / szcs / Dawn 只允许 fast-forward。
- 跨机同步走 bundle，不走 GitHub；GitHub 的 `main` 是快照提交，tree 相同、SHA 不同。
- 大输入（>10 MiB）不进 Git，按 sha256 单独分发；正式作业前树必须干净。
- 规则细节见 [`AGENTS.md`](AGENTS.md) §3；本文不重复。
