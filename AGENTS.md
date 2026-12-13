# AGENTS.md — ns-exo 多会话 / 多任务协作规范

> 适用范围：所有在本仓库、T6、szcs、Dawn 上动手的会话（人或 agent）。
> 事实源：本文件 + [`doc/ddconf-protocol-v1.md`](doc/ddconf-protocol-v1.md)。
> 版本：v2，2026-12-07。v1 → v2 只改协作规则，不改历史结果；旧分支名保留在历史文档里。

---

## 0. 四份代码，一个事实源

| 位置 | 角色 | 规则 |
|---|---|---|
| 本机 `C:\Users\18490\Documents\Github\ns-exo` | **唯一权威**：编辑、提交、文档 | 只有这里的 commit 算数 |
| T6 `/public1/home/sch2579/ns-exo` | 执行端 | 只允许 fast-forward；**任何时候都必须干净** |
| szcs `/home/share/nsls_chenrl/ns-exo-port-20261119/ns-exo` | 执行端 | 同上 |
| Dawn `/work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo` | 执行端 | 同上；靠 ControlMaster 访问 |

所有机器日常检出 **`main`**。**超算上的任何改动都不是成果，除非回到本机提交再同步下去。**
`/work1/.../work7-coarse-benchmark` 已退役（2026-11-25）：不得再用它的数字出表。

---

## 1. 一个集成分支，按主题开分支

- **唯一集成分支 / 发布线：`main`**，每台机器同名、同 SHA。`codex/ddconf-rc-integration`
  是 2026-12-07 前的历史名，已并入 `main`，不再使用。
- **会话 / 功能分支：`<agent>/<topic>`**。`<agent>` 是会话或工具的短标识（例如 `dsh`、`codex`、
  人名缩写），**不强制某个固定值**；人类会话可以省略，直接用 `<topic>`。分支名只要求能看出主题。
- **对照实验分支：`exp/<topic>`**。必须从显式 base 拉出，并在第一条提交或租约表里记录 base SHA；
  不参与日常同步，合并前必须 rebase 到 `main` 并跑 A/B。
- `incoming-*` 只做 bundle 中转，合并后立即删除，不许当分支用。
- 同一分支若要跨机使用，名字必须完全一致；日常只同步 `main`。
- **每个并行会话开自己的 worktree**，不要共用一个目录：

  ```powershell
  git worktree add ..\ns-exo-act2 main  # 新目录，独立 HEAD
  ```

- 一个会话只在自己的 worktree 里提交；合并回 `main` 由主线一次完成。
- 禁止两个会话在同一工作区里 `git checkout` / `merge` / `stash`。

## 2. 提交纪律

- **只 add 自己的路径**。`git add -A` / `git add .` 在仓库根目录禁用。
- 提交前必须看 `git status --porcelain`：出现不属于本次任务的 `M`/`??`，停下，先问。
- 提交信息：祈使句、首字母大写、不加前缀、**不加 BOM**（PowerShell `Set-Content -Encoding utf8`
  会写 BOM，用 `[IO.File]::WriteAllText(..., UTF8Encoding($false))`）。
- 一次提交一件事；实验数据（`experiments/ddconf/evidence/*`、`doc/*.md`）可以和代码同分支，
  但**不要和无关的源码改动混在一次提交里**。
- 不在实验运行期间提交（见 §5 的 `source_unchanged`）。
- 提交前跑 `python3 verify/check-repo-hygiene.py`：它拒绝“被 `.gitignore` 忽略却仍被跟踪”的文件
  和超过 8 MiB 的 tracked blob；失败先修，不绕过。
- 提交前跑 `python3 verify/check-doc-boundary.py`：仓库文档不得引用仓外路径（`C:\Agent\…`、`_reports/`、
  `_recover/`、`_split/`、`_probe/`）；要引用就写 commit/tag 或 `experiments/ddconf/evidence/*.json`。
- 不 force-add 被 `.gitignore` 忽略的文件。需要外部输入时，更新 `.gitignore` 和
  `geometry/wholebody/EXTERNAL_INPUTS.md` 这类清单，并在集群上按 sha256 分发。

## 3. 同步纪律（bundle；GitHub 只做镜像）

四台：本机、T6、szcs、Dawn。

```powershell
# 1) 发送端：只打包对方缺的部分，记录 tip 与 sha256
git bundle create $env:TEMP\ns-exo-<topic>-<日期>.bundle <target-HEAD>..main

# 2) 送到目标机
scp $env:TEMP\ns-exo-<topic>-<日期>.bundle <host>:/tmp/

# 3) 接收端：先确认干净，再快进
cd <repo> && git status --porcelain      # 必须为空（忽略文件除外）
git bundle verify /tmp/ns-exo-<topic>-<日期>.bundle
git fetch /tmp/ns-exo-<topic>-<日期>.bundle HEAD:refs/heads/incoming-<topic>
git merge --ff-only incoming-<topic>
git update-ref -d refs/heads/incoming-<topic>
```

- **同步前必须干净**（含未跟踪文件，忽略文件除外）。有未提交工作：提交到 `wip/<topic>`，
  或生成 patch + `git stash push -u -m "<日期> <主题>"`，并在租约表记录 stash SHA 和 patch 路径。
  **禁止“stash 完就走”**：12-04 的读取补丁就是因为只留在 stash，源码被 reset 后只能靠恢复。
- **fast-forward 失败 = 立即中止**，不许继续提交作业（历史上这条没做，12 个作业跑在旧清单上）。
- 如果这次合并会删除一个被跟踪的外部输入（大网格等），先在盘上备份，合并后恢复并核对 sha256。
- 合并后三项都记录：`git rev-parse HEAD`、`git status --porcelain`、`python3 verify/check-repo-hygiene.py`。
- 提交作业前校验：目标 case 在 `experiments/ddconf/manifest.json` 里存在，且 HEAD 与预期一致。
- 大网格（>10 MiB，`.gitignore` 规则）**bundle 带不过去**：单独 `scp` + `sha256sum` 比对，别信“fetch 成功了”。

### 3.1 GitHub 是镜像，不是事实源

- 本地 `main` 是唯一权威（完整历史）；GitHub 的 `main` 是**快照提交**（tree 相同、SHA 不同），
  只用于浏览/发布。
- 本地 `main` 不设置 `origin/main` upstream，不 `git pull`；远端 `main` 与本地历史不共享祖先，
  pull 会生成混合提交。
- 发布：在 `github/snapshot` 分支上加一个快照提交（tree 取当前 `main`），push 到 `origin main`；
  下一次发布在它上面再加一个 commit。两条都是 fast-forward。
- **永不 force-push、永不改写 `main` 历史**：receipt/证据绑定 commit SHA。
- GitHub 单文件上限 100 MiB；外部输入 >=10 MiB 永不 force-add。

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
- **行为变更默认必须与旧结果逐位一致**；会改变归属/口径的实现只能做成显式开关，默认关闭，
  合并前在 1024 rank 上与基线 A/B，记录 `|W|` / `reassigned` / `owned min/max`。

## 6. 目录与命名

| 内容 | 位置 | 命名 |
|---|---|---|
| 运行目录 | szcs `ns-exo/runs/ddconf/` | `<幕>-<主题>-<日期>/`，例如 `act2-medium-20261125/` |
| campaign | szcs `campaigns/` | 同上；提交脚本放 `<campaign>/submissions/<run-id>/` |
| 证据 | 本机 `experiments/ddconf/evidence/<YYYYMMDD>/` | 一个结论一个 JSON，带原始哈希；字段与 `receipt_check` 见该目录的 `README.md` |
| 文档 | 本机 `doc/ddconf-*.md` | 一个主题一篇，结论+证据链接；新增后在 `doc/INDEX.md` 对应组补一行 |
| 会话脚本 | 工作区（仓外）的会话脚本目录 | 每人自建前缀，别复用别人的；不入库 |

`runs/` 下已有目录**不覆盖、不清空**；失败也保留。

**结论的提升路径**：工作区的日报/过程稿不是账本。结论要进仓库时，写成 `doc/ddconf-execution-log.md` 的一节
（或专题文档），并在 `experiments/ddconf/evidence/<YYYYMMDD>/` 落一个回执；过程稿里标 `promoted: <commit>`。
仓库文档只引用 commit/tag 与 `evidence/`，不引用仓外路径（`verify/check-doc-boundary.py` 会拒）。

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
| （示例）act2-remesaure | 四方案复跑 | `<agent>/ddconf-act2` | szcs 1 节点 | 11-26 12:00 |

- T6、szcs、Dawn 的登录节点会轮换，host key 会变：先核对指纹再更新 `known_hosts`，
  不要长期用 `StrictHostKeyChecking=no` 绕过。
- Dawn 靠遗留 ControlMaster socket 访问；socket 断了需要重新 `dawn up` 输一次验证码，
  不要直接对登录节点做批处理。

## 9. 结果判定

1. 只认**真残差**（`true_relative`），不认 KSP 估计残差。
2. 单样本只能写“观察”，不能写“结论”；写结论要 ≥2 次重复或 ≥2 个独立布局。
3. 跨幕比较必须同 profile / 同分区器 / 同组合；不同就标“不可比”。
4. 失败、发散、超时原样进档，**不许重跑覆盖**。
5. 交付物三件套：文档（`doc/`）+ 证据 JSON（`evidence/`）+ 运行目录（`runs/`）。缺一件不算完成。

## 10. 禁止事项（都是真出过事的）

- ❌ 在超算上直接改源码跑（会留下脏树，`formal` 直接拒跑）。
- ❌ 用旧 harness / 旧 work 目录出数（`work7` 与主干差 7 倍）。
- ❌ 用控制台肉眼判断文件编码（曾把 UTF-8 当 GBK 乱码，删了正确文件）。
- ❌ 运行中提交源码（`source_unchanged` 会把作业判 failed）。
- ❌ `git add -A` 卷进别人的半成品。
- ❌ 同一工作区两个会话同时提交。
- ❌ force-add 大文件，或改 `.gitignore` 绕过 `verify/check-repo-hygiene.py`。
- ❌ 在超算上 `git stash` 后不记录就同步。
- ❌ 在本地 `main` 上 `git pull origin main`（快照链）。
- ❌ force-push / 改写 `main` 历史。
- ❌ 删除被跟踪的外部输入前不备份。
