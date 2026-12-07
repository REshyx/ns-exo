# 通信与启动口径：单节点、跨节点，以及节点本身

> 目的：为全身 256/512 rank 的瞬态求解冻结通信口径。
> 结论：**`UCX_TLS=rc,sm,self` + `UCX_MAX_RNDV_RAILS=1` + `UCX_NET_DEVICES`/`UCX_IB_GID_INDEX`
> 是唯一跨节点可用的组合**；去掉 TLS 后求解器在干净节点上仍慢 5–13 倍。
> 另有一个与配置无关的坑：**cn19685 / cn19686 这两台节点会让任何配置都慢 4 倍**，必须排除。
> 所有数字在 szcs 实测。

---

## 0. 可直接执行的结论

1. **跨节点保留 `UCX_TLS=rc`**。去掉它：干净节点上第 1 步 116 s → **805 s**，第 2 步超过
   900 s 还没完；每 KSP 迭代 0.4–0.5 s → 1.6–2.6 s。
2. **`UCX_NET_DEVICES=roceroh0:1` + `UCX_IB_GID_INDEX=1` 是硬性要求**。没有它们，UCX 会挑
   `roceroh2` + UD，直接 `ep timeout` / `Fatal: UD endpoint`。
3. **排除 `cn19685`、`cn19686`**（连同已知的 cn12127、cn19499、cn12199）。这两台会把
   A 配置也拖到 448/344 s 一步，和 B 的退化数字几乎一样。
4. **不要照抄文档示例的 `UCX_RC_VERBS_ROCE_LOCAL_SUBNET` / `UCX_UD_...` / `UCX_RNDV_THRESH`**：
   4 步总墙钟 1,709 s，是基线的 5.7 倍。

---

## 1. 背景

要决定全身跑 256 还是 512，同时微基准显示：512 rank 下 1-double Allreduce 从 551 µs（强制 rc）
降到 66 µs（不指定 TLS），**8.4 倍**。如果这个收益能落到求解器上，每步能省不少。
于是做了两级验证：微基准 → 求解器 A/B。结论是两者方向相反。

## 2. 方法与载体

### 2.1 微基准

40 行 MPI 程序（`bench/allred_lat.c`）：2000 次 1-double Allreduce、500 次 64-double Allreduce、
一次 Barrier。分别在 512 rank / 8 节点、64 rank / 1 节点上跑，独占。

### 2.2 求解器

`fine1`（4,695,495 单元 / 2,646,221 自由度，4 入口 56 出口）+ hand 三维粗空间
（156,679 单元 / 71,611 自由度），`fine1-ramp0` 零流量起点，BDF2，dt=0.01，4 步，
profile 默认 ILU(1)、GMRES(30)、乘性、ω=1。

只跑 4 步：`fine1-ramp0` 的入口表在 t=0.05 有折点（4 步线性爬到满后拐平），第 5 步
（t=0.05）会在**所有**配置下 `DIVERGED_NONLINEAR_SOLVE`。这是表的问题，不是求解器的问题。

### 2.3 变量

| 代号 | 环境 |
|---|---|
| **A** | `UCX_TLS=rc,sm,self`、`UCX_MAX_RNDV_RAILS=1`、`UCX_NET_DEVICES=roceroh0:1`、`UCX_IB_GID_INDEX=1` |
| **B** | 只留 `UCX_NET_DEVICES`、`UCX_IB_GID_INDEX` |
| opt1 | A + `UCX_RC_VERBS_ROCE_LOCAL_SUBNET=y` + `UCX_UD_VERBS_ROCE_LOCAL_SUBNET=y` + `UCX_RNDV_THRESH=512K` |
| opt2 | A + `BINDPROCNIC_NOSHOW=1` |
| opt3 | A + `OMPI_MCA_coll_ucg_priority=0` |
| opt4 | A + `OMPI_MCA_grpcomm_direct_priority=100` |

---

## 3. 结果

### 3.1 微基准

| 场景 | A | B | 谁快 |
|---|---:|---:|---|
| **512 rank / 8 节点**：Allreduce 1-double | 551 µs | **66 µs** | B 快 8.4× |
| 同上：64-double | 59 µs | 67 µs | 相同 |
| 同上：Barrier | 40 µs | 52 µs | 相同 |
| **64 rank / 1 节点**：Allreduce 1-double | **24.3 µs** | 28.4 µs | A 快 17%（噪声） |

→ 8.4 倍是**纯跨节点**现象；单节点上两者走同一套 `sm`/`self`，没有区别。

### 3.2 求解器 A/B（256 rank / 4 节点，同 4 步，数值完全相同）

所有变体的收敛路径一致：**Newton 36 次、KSP 591 次、`solution_norm=87004394.469753951`**。
所以差异纯粹来自通信。

| run | 配置 | 节点 | 第 1 步 | 稳态（2–4 步） |
|---|---|---|---:|---|
| `sc-256-A` | A | cn12287/19542/19548/19549 | 116 s | **62 / 56 / 67 s** |
| `sc-opt2` | A+旗标 | cn19540/19541/19542/19552 | 104 s | 56 / 50 / 61 s |
| `sc-opt3` | A+旗标 | 同上 | 107 s | 57 / 52 / 63 s |
| `sc-opt4` | A+旗标 | 同上 | 105 s | 56 / 51 / 62 s |
| **`sc-B-clean`** | **B** | **cn19675/19688/19689/19694（干净）** | **805 s** | **> 900 s（未跑完）** |
| `sc-256-B` | B | cn19486/19510/**cn19685/19686** | 448 s | 344 / 374 / 543 s |
| `sc-base2` | **A（同基线）** | cn12287/19495/**cn19685/19686** | 448 s | 344 s |

### 3.3 两个独立效应

**效应一：配置 B 慢，与节点无关。** 在完全干净的四台节点上，B 的第 1 步 805 s、第 2 步超过
900 s；同类 A 只要 104–116 s / 56–67 s。**5–13 倍。**

**效应二：cn19685 / cn19686 让任何配置都慢。** `sc-base2` 用的是 A 配置，只因分到这两台，
4 步 1,709 s（448/344），与 B 的数字几乎一致。推测是这两台的 RoCE 端点异常，`rc` 走不通后
回退到与 B 相同的慢路径——这也解释了两边出现一模一样的 448 / 344。

**因此：口径保持 A，同时把这两台加进 `-nl` 排除列表。**

### 3.4 单节点与跨节点

| rank / 节点 | 主要通路 | A | B | 谁快 |
|---|---|---|---:|---:|---|
| 128 / 1（求解器，每步） | 共享内存 | 147 s | **117 s** | B 快 12–26%（噪声） |
| 128 / 1（allreduce） | 共享内存 | **24.3 µs** | 28.4 µs | A 快 17%（噪声） |
| 256 / 4（求解器，每步） | RoCE | **62 s** | > 900 s | A 快 5–13 倍 |

单节点内 rc 用不上，放宽 TLS 无实质影响；跨节点必须 rc。

### 3.5 强扩展（A 口径，fine1）

| rank | 每步（第 2–4 步均值） |
|---:|---:|
| 128 | 147 s |
| 256 | 62 s |

rank 翻倍、时间降到 42%，**超线性**（理想 50%）。子域变小后 cache 更友好，是合理解释方向。

### 3.6 文档示例旗标（256 rank / 4 节点，4 步）

| 变体 | 4 步总墙钟 | 判定 |
|---|---:|---|
| A 基线 | ~301 s | — |
| opt1 | **1,709 s** | **+467%，禁用** |
| opt2 | 272 s | 同级 |
| opt3 | 278 s | 同级 |
| opt4 | 274 s | 同级 |

opt2/3/4 的 8–10% 在节点差异面前不可分辨，**不构成收益**。

---

## 4. 机制（假设，附证据）

- 求解器每步的主体是 **halo 交换的成百上千个小点对点消息**，不是 GMRES 的几次 Allreduce。
  A 的一次迭代 0.4–0.5 s，标量 Allreduce 只占约 1 ms（按每迭代 2–3 次算）。
- 去掉 `UCX_TLS=rc` 后，集合通信变快（微基准 551→66 µs），但点对点退化，净亏 5–13 倍。
  **微基准只测 Allreduce，测不到这一点。**
- opt1 的 `..._LOCAL_SUBNET=y` 按 GID 前缀匹配端点；`roceroh0:1` 的 GID 前缀匹配不到，
  端点落到慢路径，每步 5.7 倍。

---

## 5. 冻结口径

```bash
export UCX_TLS=rc,sm,self
export UCX_MAX_RNDV_RAILS=1
export UCX_NET_DEVICES=roceroh0:1
export UCX_IB_GID_INDEX=1
export DDCONF_RECORD_VISIBILITY_SECONDS=60   # 256/512 rank，默认 15 s 采样窗收不全
```

提交：

```bash
dsub -N 256 -nn 4 -rpn 64 -R core=1,mem=5500MB \
     -nl '!cn12127,!cn19499,!cn12199,!cn19685,!cn19686' ...
```

`launch.py` 已补两处（提交 `54b3e13`、`f611755`）：
把 `UCX_*` 与 `OMPI_MCA_*` 环境转发到 rank；允许用 `DDCONF_DRUN_DISTRIBUTION` 覆盖
rank 分布（默认 `block:cyclic`，drun 只接受带冒号的两段式，写 `cyclic` 会被拒）。

---

## 6. 平台事实（来自《深超二期新用户使用流程》）

| 项 | 内容 |
|---|---|
| 核隔离 | 16 NUMA × 38 核 = 608；系统核 37/75/113/…/607。实测 rank 落在 8–31、56–74、76–106，已避开系统核 |
| 大页 | `performance_tune/root_proxy hugepage.sh`，按 NUMA 设（DDR 0–15、HBM 16–31），未启用 |
| 缓存清理 | `drop_cache.sh`、`clean_shm.sh` |
| UCX_TLS 告诫 | 原文前提是"≥4096 节点、ppn=16、alltoall"，本算例（8 节点、ppn=64、点对点为主）**不适用** |

---

## 7. 坑

1. **微基准不能代替求解器**：8.4 倍的假象来自只测 Allreduce。
2. **同一配置在不同节点上会差 4 倍**：没有节点对照的 A/B 会得出错误结论。
3. **act2 的 128 rank 基线是旧通信口径**（当时用 A），拿它和 B 的新数比会混两个变量。
4. **`fine1-ramp0` 第 5 步必挂**，探针最多跑 4 步。
5. **128 rank 单节点不能按 5.5 GB/rank 预留**：704 GB > 450 GB 上限，会被 submit.py 拒绝；用 3.0 GB。
6. **`OMPI_MCA_*` 不会被 launch.py 自动转发**（现已补）。

---

## 8. 证据位置

| 内容 | 位置 |
|---|---|
| 微基准源码与日志 | `bench/allred_lat.c`、`bench/bench.nsls_chenrl_2267021_rg0_0.out`、`bench/log_*.txt`、`bench/log64_*.txt` |
| 求解器 A/B（256，干净节点） | `runs/ddconf/act4-wholebody-20261125/sc-256-A`、`sc-B-clean` |
| 求解器 A/B（256，含坏节点） | `runs/ddconf/act4-wholebody-20261125/sc-256-B`、`sc-base2` |
| 求解器 A/B（128） | `runs/ddconf/act4-wholebody-20261125/sc-128-{A,B}` |
| 文档旗标四组 | `runs/ddconf/act4-wholebody-20261125/sc-opt{1,2,3,4}` |
| 启动器补丁 | `experiments/ddconf/platforms/launch.py`（`54b3e13`、`f611755`） |

---

## 9. 下一步

1. 用排除列表 + A 口径跑全身 256 的一拍（`cache-fine-256` 已就绪，80 步，15–18 h）；
2. 512 值得不值得，需要在同一口径、同一批节点上测 256→512；此前 fine1 只到 256（超线性 2.37×）。
