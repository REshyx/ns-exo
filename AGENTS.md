# AGENTS.md — ns-exo 多会话 / 多任务协作规范

> 适用范围：所有在本仓库、szcs、Dawn 上动手的会话（人或 agent）。
> 事实源：本文件 + [`doc/ddconf-protocol-v1.md`](doc/ddconf-protocol-v1.md)。
> 版本：v1，2026-11-25。改规则要改这份文件并说明影响了哪些历史结果。

---

## 0. 三份代码，一个事实源

| 位置 | 角色 | 规则 |
|---|---|---|
| 本机 `C:\Users\18490\Documents\Codex\2026-11-17\dan\ns-exo` | **唯一权威**：编辑、提交、文档 | 只有这里的 commit 算数 |
| szcs `/home/share/nsls_chenrl/ns-exo-port-20261119/ns-exo` | 执行端 | 只允许 fast-forward；**任何时候都必须干净** |
| Dawn `/work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo` | 执行端 | 同上；当前非交互不可达，见 §8 |

**超算上的任何改动都不是成果，除非回到本机提交再同步下去。**
`/work1/.../work7-coarse-benchmark` 已退役（2026-11-25）：不得再用它的数字出表。

---

## 1. 一任务 = 一分支 = 一工作区

- 分支命名：`codex/ddconf-<task>`（小写、连字符、能看出任务）。
- **唯一集成分支是 `codex/ddconf-rc-integration`**；本机与两台超算上的分支名必须一致。
  历史上的 `codex/ddconf-integration` 已重命名并入（2026-11-25），不要在超算上再建同名分支。
- `incoming-*` 只是 bundle 中转 ref，合并后立刻删除，不许当分支用。
- **每个并行会话开自己的 worktree**，不要共用一个目录：

  ```powershell
  git worktree add ..\ns-exo-act2 codex/ddconf-rc-integration  # 新目录，独立 HEAD
  ```

- 一个会话只在自己的 worktree 里提交；合并回 `codex/ddconf-rc-integration` 由主线一次完成。
- 禁止两个会话在同一工作区里 `git checkout` / `merge` / `stash`。

## 2. 提交纪律

- **只 add 自己的路径**。`git add -A` / `git add .` 在仓库根目录禁用。
- 提交前必须看 `git status --porcelain`：出现不属于本次任务的 `M`/`??`，停下，先问。
- 提交信息：祈使句、首字母大写、不加前缀、**不加 BOM**（PowerShell `Set-Content -Encoding utf8`
  会写 BOM，用 `[IO.File]::WriteAllText(..., UTF8Encoding($false))`）。
- 一次提交一件事；实验数据（`experiments/ddconf/evidence/*`、`doc/*.md`）可以和代码同分支，
  但**不要和无关的源码改动混在一次提交里**。
- 不在实验运行期间提交（见 §5 的 `source_unchanged`）。

## 3. 同步纪律（bundle，不走 GitHub）

```powershell
# 1) 本机：只打包对方缺的部分
git bundle create $env:TEMP\ns-exo-<task>.bundle <remote-HEAD>..HEAD

# 2) 送到超算（先传，再在校验里 fetch 到临时 ref）
scp $env:TEMP\ns-exo-<task>.bundle szcs:/tmp/

# 3) 超算：先确认干净，再快进
cd <repo> && git status --porcelain      # 必须为空
git fetch /tmp/ns-exo-<task>.bundle HEAD:refs/heads/incoming-<task>
git merge --ff-only incoming-<task>
```

- **fast-forward 失败 = 立即中止**，不许继续提交作业（历史上这条没做，12 个作业跑在旧清单上）。
- 提交作业前校验：目标 case 在 `experiments/ddconf/manifest.json` 里存在，且 `git rev-parse HEAD` 与预期一致。
- 大网格（>10 MiB，`.gitignore` 规则）**bundle 带不过去**：单独 `scp` + `sha256sum` 比对，别信"fetch 成功了"。

## 4. 构建与二进制身份

- 构建只走 `python3 experiments/ddconf/build.py -j <n>`：它会写
  `build/ddconf-builds/<id>/receipt.json`（源码 sha、工具链、可执行文件 sha）。
- 正式作业前把 `build/ddconf-build.json` 的 `executable.sha256` 抄进提交记录。
- **树脏时不许正式构建**（`build.py` 会拒绝），也不许 `--allow-dirty` 的产物进正式表。

## 5. 实验口径

- 一律按 [`doc/ddconf-protocol-v1.md`](doc/ddconf-protocol-v1.md)；默认 `--profile controlled`，
  分区器是声明轴（`controlled` = ParMETIS，`controlled_scotch` = PT-Scotch），**不许临时传**。
- `--role formal` 要求 `git status --porcelain` 为空（**含未跟踪文件**）；树脏只能用
  `--role validation`，其结果不进正式表。
- 改 `profiles` 之后先跑 `python3 verify/check-profile-derivation.py`：派生 profile 只能在声明位置偏离基线，
  新增派生要在该脚本里登记。
- **profile 装不进 `run.py` 自己追加的参数**：`-bench_coarse_weight` 由 `run.py` 无条件追加且位置
  在 profile 之后，profile 里写权重会被覆盖（`-petscpartitioner_type`、`-centerline_gamma` 则可以）。
  这类参数只能走 `--coarse-weight`。
- 参数只能来自：profile、manifest 的 case、`--composition` / `--coarse-weight`、以及
  记录在 argv 里的旋钮（如 `-centerline_gamma`）。**同一个数必须能复现出同样的六元组。**

## 6. 目录与命名

| 内容 | 位置 | 命名 |
|---|---|---|
| 运行目录 | szcs `ns-exo/runs/ddconf/` | `<幕>-<主题>-<日期>/`，例如 `act2-medium-20261125/` |
| campaign | szcs `campaigns/` | 同上；提交脚本放 `<campaign>/submissions/<run-id>/` |
| 证据 | 本机 `experiments/ddconf/evidence/<YYYYMMDD>/` | 一个结论一个 JSON，带原始哈希 |
| 文档 | 本机 `doc/ddconf-*.md` | 一个主题一篇，结论+证据链接 |
| 会话脚本 | `_probe/`（工作区） | 每人自建前缀，别复用别人的 |

`runs/` 下已有目录**不覆盖、不清空**；失败也保留。

## 7. 资源与队列

- 提交前看队列：`djob -u $USER`。**单作业默认 ≤2 节点**，要 4 节点以上先在租约表登记。
- 长作业（>2 h）必须能被识别：`--name` 带幕名与日期。
- 时间测量必须 `--exclusive`，否则只报迭代数。
- 节点黑名单：`cn19499`、`cn12127`（`/work_ssd` 满过）。
- **多 rank 作业要放宽绑核采样窗口**：`export DDCONF_RECORD_VISIBILITY_SECONDS=60`（默认 15 s，
  128 rank 时收不全，会把已收敛的作业判成 `exit 3` / failed）。
- **超过一次工具调用的远程计算必须走 `djob`/`sbatch`**。这台集群在 ssh 会话结束时会杀掉会话
  进程树，`nohup` 挡不住；曾在登录节点上为此连死三次（后台被杀、前台撞残留锁）。
  「快速试一下」的正确姿势是：提交一个短作业，再用多次短轮询取结果。

## 8. 会话租约表（每个会话开工时填一行，收工删除）

| 会话 | 任务 | 分支/worktree | 超算资源 | 预计释放 |
|---|---|---|---|---|
| （示例）act2-remesaure | 四方案复跑 | `codex/ddconf-act2` | szcs 1 节点 | 11-26 12:00 |

- Dawn 目前**只能靠遗留 ControlMaster 访问**；批处理直连会 `Permission denied`。
  在恢复 key/连接之前，Dawn 相关任务一律标记为阻塞，不排期。

## 9. 结果判定

1. 只认**真残差**（`true_relative`），不认 KSP 估计残差。
2. 单样本只能写"观察"，不能写"结论"；写结论要 ≥2 次重复或 ≥2 个独立布局。
3. 跨幕比较必须同 profile / 同分区器 / 同组合；不同就标"不可比"。
4. 失败、发散、超时原样进档，**不许重跑覆盖**。
5. 交付物三件套：文档（`doc/`）+ 证据 JSON（`evidence/`）+ 运行目录（`runs/`）。缺一件不算完成。

## 10. 禁止事项（都是真出过事的）

- ❌ 在超算上直接改源码跑（会留下脏树，`formal` 直接拒跑）。
- ❌ 用旧 harness / 旧 work 目录出数（`work7` 与主干差 7 倍）。
- ❌ 用控制台肉眼判断文件编码（曾把 UTF-8 当 GBK 乱码，删了正确文件）。
- ❌ 运行中提交源码（`source_unchanged` 会把作业判 failed）。
- ❌ `git add -A` 卷进别人的半成品。
- ❌ 同一工作区两个会话同时提交。
