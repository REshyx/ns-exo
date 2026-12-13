# evidence/ — 结论回执

> 一条结论一个 JSON：文档写“是什么”，这里写“凭什么”——关键数字、跑它的 commit、
> 二进制、协议口径、run/job 编号，以及事后有没有回读日志核对过。

## 命名与位置

```
experiments/ddconf/evidence/<YYYYMMDD>/<topic>.json
```

日期取结论成立的日期（通常是最后一次运行），`topic` 用英文短名。例：
`20261211/wrap-parallel-locate.json`、`20261210/rcr-scalability.json`。

## 通用字段

| 字段 | 必填 | 含义 |
|---|---|---|
| `schema_version` | 是 | 目前为 `1` |
| `kind` | 是 | `ns_exo_<topic>`，与文件名一致 |
| `date` | 是 | `YYYY-MM-DD` |
| `platform` | 是 | `t6` / `szcs` / `dawn` / `t6+szcs` |
| `source_commit` | 是 | 跑这份数据时的源码提交（或内容等价的提交） |
| `binaries` | 建议 | 名称 + `sha256`，拿不到全量哈希时写 `sha256_prefix` 并注明 |
| `protocol` | 是 | ranks / nodes / steps / partitioner / cache 等可复现口径 |
| `question` | 建议 | 这份回执回答什么问题 |
| `conclusion` | 建议 | 关键数字与判定（不是叙述） |
| `runs` | 是 | run id / job id / 目录，让读者能找回原始日志 |
| `provenance` | 是 | `source` / `report` / `raw_receipt` / `hash_completeness` |
| `receipt_check` | 建议 | 事后回读日志的核对结果，见下 |

## `receipt_check`：回执的“二次核对”

第一次写回执时数字往往来自报告；等集群可达后应回读 run 日志核对，把结果写进：

```json
"receipt_check": {
  "host": "szcs",
  "campaign": "campaigns/coarse2x2-20261210",
  "checked": "2026-12-13",
  "observed": {"8192_default": {"dir": "wb8k-def3", "majority_owners_s": 1949.7}},
  "note": "报告里的 68.3 s 来自 wb8k-step；后续 run 已到 24–25 s"
}
```

`observed` 只放从日志里直接读到的值；与报告不一致时写在 `note` 里，**不要静默改叙述**。

## 规则

- 数字必须能追到 `runs` 里的日志；报告里的数字不能不加说明地直接抄进来。
- 拿不到完整 `sha256` 时不要编：写 `sha256_prefix` 或 `hash_completeness`。
- 不写仓库外路径；`raw_receipt` 用集群上的相对路径。
- 回执是“结论”不是“日志”：大日志留在 `runs/`，这里只留可复算的数字与出处。
- 推翻旧结论时：新增回执 + 在旧文档顶部加 `superseded` 横幅，不覆盖旧回执。

## 校验

```bash
python3 -c "import json,glob; [json.load(open(p,encoding='utf-8')) for p in glob.glob('experiments/ddconf/evidence/**/*.json',recursive=True)]; print('ok')"
```
