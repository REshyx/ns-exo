# GitHub 仓库与同步（历史说明，已由 AGENTS.md 取代）

> 2026-12-13 起，四台机器的角色、分支模型、bundle 同步与 GitHub 快照发布以
> [`AGENTS.md`](../AGENTS.md) §0–§3 为准。本文只保留为历史说明：其中的本地路径和
> “从 GitHub 拉取更新”的流程已不再使用。

早期只有本机、Dawn、szcs 三份代码，GitHub 是共享仓库。现在的模型是：

- 权威副本只有本机 `C:\Users\18490\Documents\Github\ns-exo` 的 `main`，只有这里的提交算数；
- T6、szcs、Dawn 是执行端，只允许 fast-forward，任何时候都必须干净；
- GitHub 的 `main` 是快照提交（tree 相同、SHA 不同），本地不设 upstream、不 pull、不 force-push；
- 跨机同步走 bundle，不走 GitHub；大输入（>10 MiB）不进 Git，按 sha256 单独分发。
