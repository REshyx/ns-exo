# Handoff — wrap 并行化 + 子通信域合并（2026-12-13）

> 用途：下一个接手这段工作的会话，按这个文件就能继续，不必翻会话日志。
> 断言规则：每条"已完成"都必须带可复核的证据（SHA / 哈希 / 命令输出）；没有证据的一律写在"未完成"。

## 0. 一句话

`14da155`（szcs 上的实验提交）**内容**已进入 `main`，但**提交本身没有**——代码是用文本补丁重建的，git 里没有祖先关系。现在 `main` = `6c07903`，四台同步完成，**但新代码只编译过，从未运行**。

## 1. 基线

| 位置 | 位置的值 |
|---|---|
| 本地 `main` | `6c079031fb472f2568a86ea736af58192f5f393e` |
| t6 | `6c07903`（main，干净） |
| dawn | `6c07903`（main，干净） |
| szcs | `6c07903`（12-12 16:xx 同步时确认）——**当前网络不可达，未复验** |
| 归档 tag | `archive/szcs-wrap-parallel-20261212` → `14da155` |

`main` 上的三个提交（fast-forward，无 merge）：

```
6c07903  Factor the coarse matrix on a subcommunicator      centerline_pc.cxx       +331/−2
15c7b65  Locate the coarse-wrap interface points in parallel ns_exo_overlap_test.cxx +614/−5
91b16b1  Fix the coarse-wrap vote hash, degenerated to…      ns_exo_overlap_test.cxx  +24/−2
```

合计 **+969 / −9**，与 `14da155` 的 diff 反向 `git apply -R --check` 退出码 0（`14da155` 未随快照发布，本地 tag `archive/szcs-wrap-parallel-20261212`）。

## 2. 已完成的断言（都带证据）

| 断言 | 证据 |
|---|---|
| 合并进来的内容 = szcs 上那批实验的源码（只差 4 条调试打印） | `src/fem/ns_exo_overlap_test.cxx` sha256 `2b8894c9…6015`、`centerline_pc.cxx` `de0acc…f986`，与 t6/t6 验证脚本 `_stage_verify.py` 的 `want` 字典一致 |
| 这份代码编译通过 | `BUILD_RC=0` 2026-12-12 01:41，cn00227；产物 `ns_fem` 858224 B，sha256 `dbabbdab204256d7f65c…` |
| 两个新开关默认关闭 | `PetscBool parLocate = PETSC_FALSE;`；`coarseSubcommSize` 由 `PetscNew` 零初始化 → 0 |
| 收编了 4 条调试打印 | diff 里无 `[w1]` `[w2a]` `[w2]` `[w3]` `[subc]` |
| 四台同步到同一 SHA | 各自 `git rev-parse main` = `6c07903`；szcs/t6/dawn 均 fast-forward |
| 悬空提交已归档 | `git for-each-ref --points-at 14da155` → `archive/szcs-wrap-parallel-20261212` |
| 本地僵尸分支已清 | 71 条已合并分支删除；剩 `main`、`github/snapshot`(874ab98)、`szcs/wrap-fix-a4base`(d95a19e) |
| t6 的 `incoming-*` 已清 | 剩 `main`、`codex/ddconf-rc-integration`(017871b) |

**性能数字（来自 `experiments/ddconf/evidence/20261211/wrap-parallel-locate.json`，不是本轮测的）**：

| 指标 | 默认 | 开启后 |
|---|---:|---:|
| 8192 `majority owners` | 1949.7 s | 68.3 s（29×）|
| 8192 `setup_s` | 2704.5 s | 789.3 s |
| 1024 `majority owners` | 690.9 s | 12.4 s（56×）|
| 1024 `setup_s` | 927 s | 682 s |
| 8192 `coarse_factor` | 1183 s | 32 s（配 `-coarse_subcomm 1024`）|

一致性：粗单元归属与默认路径差 **0.011%**，`owned min/max` 逐位一致，`newton 2 / linear 44` 与基线相同。

## 3. 未完成 / 未决（按阻塞顺序）

1. **新代码从未运行过** —— `prove-it-works` 要求跑起来。计划：y30 / 16 rank 冒烟，比 `|W|`、`owned min|max`、Newton+KSP。
2. **szcs 当前不可达** —— `10.44.9.4:22` TCP 超时（VPN 网卡 Up，t6 正常）。因此：
   - szcs 还没加成 remote → 那 9 条分支对本地仍不可见
   - szcs 上的 9 个 worktree（2 个 prunable）、死 stash、`snapshot-0520` 未清
   - 生产 `ns_fem` 仍是 12-10 的 `6aa33909`（不含新功能）
3. **知识账还欠三笔**：
   - `doc/ddconf-act2-fine1.md` 的 ω 结论已被 `2e06bc8` 之后的复测推翻（最优点 0.3→1.0，1D ω=1 由 21 降到 11），正式表还没改
   - `recipes/act2-t6/` 未建：5 个 `act2-*.job` + `conf-geneo.sh`/`conf-parmmg.sh` + `arch-linux-c-opt-geneo` 摘要只在 t6 `$HOME/soft`
   - `-mesh_coarse_refine` 的负结论没有专题文档（记录在 `doc/ddconf-execution-log.md` 的 2026-12-10/11 条；补丁未入库）
4. **流程自动化未做**：`mx sync`、`mx status --git`、`verify/check-workflow.py`、`AGENTS.md` v3。

## 4. 本轮发现的坑（别再踩）

| 坑 | 事实 |
|---|---|
| **"取代"是个危险词** | `14da155` 是"内容进 main、提交没进"。`git merge-base --is-ancestor 14da155 main` = **false**，main 历史里出现 **0** 次 |
| **diff 搬运不产生祖先关系** | `git apply` 吃的是文本；main 的 blob 与 `14da155` 的 blob 全不相同（`7e84d75` vs `4848f7f`）、（`df129c5` vs `2eff68a`）|
| **合并 `14da155` 会冲突** | 冲突点就在那 4 条调试打印（`ns_exo_overlap_test.cxx` 4661–4677），`centerline_pc.cxx` 能自动合 |
| **t6 的 `/tmp` 是每登录节点独立的** | scp 到 `/tmp` 会落到别的节点；bundle 一律放 `$HOME` |
| **git 的 ssh 不带我们的 `-o` 参数** | 脚本里 `StrictHostKeyChecking=no` 能让 ssh 通，但 `git fetch` 会撞 known_hosts |
| **`--all` 不含 reflog 与悬空对象** | `--all` 只枚举 refs；"看不见"≠"不存在" |
| **`14da155` 曾无任何 ref 持有** | fetch 只写 `FETCH_HEAD`（不是 ref），所以它当时在本机是悬空对象 |

## 5. 下一个动作（严格按序）

1. szcs 恢复可达后：`ssh szcs` 首连会以 `accept-new` 记下新 host key（旧条目本轮已删）；然后加成 remote、`git fetch --all --prune`，确认能看见那 9 条分支
2. y30 冒烟（P4）：重编 → 16 rank → 比 `|W|`/`owned`/Newton+KSP → 通过则安装 `ns_fem`，旧版留 `ns_fem.pre-20261213`
3. 清 szcs 死物（worktree / stash / snapshot）
4. `doc/ddconf-act2-fine1.md` 加"2026-12-11 复测"列 + 顶部 superseded 标记
5. `recipes/act2-t6/` 从 t6 `$HOME/soft` 收进来
6. `AGENTS.md` v3 + `verify/check-workflow.py` + `mx sync`

## 6. 相关文件

- 提交：`91b16b1`、`15c7b65`、`6c07903`
- 归档 tag：`archive/szcs-wrap-parallel-20261212` → `14da155`（未随快照发布）
- 回执：`experiments/ddconf/evidence/20261211/wrap-parallel-locate.json`、`experiments/ddconf/evidence/20261211/coarse-subcomm.json`、`experiments/ddconf/evidence/20261210/rcr-scalability.json`
- 术语：`GLOSSARY.md`

本文件不引用仓库外路径；逐日过程稿留在工作区，不作为本文件的依赖。
