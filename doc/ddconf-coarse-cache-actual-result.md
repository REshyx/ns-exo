# Tiny coarse-cache 实际闭合结果

2190956 于 2026-11-20 09:10:29–09:11:30 UTC 在 cn19540 原生 SUCCEEDED/0/0。原冻结 SDK004 的 outer、batch、三布局 child/independent checker 与 source/library/profile 闭包均通过。随后用归档中 exact checker 字节离线重放，cases/preflight 与原件完全一致。

| P | rank/case 完整行 | 原目标 fine/coarse 真残差 | 精准 SUP 拒绝 | 独立 unset preflight | 实际 PtAP algorithm |
| --- | ---: | ---: | ---: | ---: | --- |
| 1 | 4 | 26 | 3 | 1 | scalable |
| 2 | 8 | 52 | 6 | 2 | nonscalable |
| 4 | 16 | 104 | 12 | 4 | nonscalable |

三个正例为 PtAP shared、PtAP alias 和独立固定 physical coarse；第四例只证明 distinct-post 精准拒绝。全部28行在KSP→cl→fine销毁后，六metadata owner引用回各自creation baseline并清空句柄。完整small fine/coarse stored CSR与值通过独立closed模型，也在P/各rank间按原浮点门槛匹配。

两个真实graph growth采用原自然Commit；没有外部hold延长旧产品生命周期。独立同backend产品校准建/毁位于正式factor stage之外，本次各P实际fine依赖数均为1，首次matched-drop减量与之相同；pending factor字段明确null/unobserved，后续原INITIAL warm setup重新取得实际factor及原symbolic/numeric事件。两段numeric-only均没有补Ensure或SingleIS setter，真实子矩阵/因子state、完整CSR与原目标真残差均通过。

`MatLUFactorNum` 是每rank当前stage内fine ILU/coarse LU的汇总事件，不能拆成各自独立factor次数。physical例使用独立对角粗矩阵，未验证实际1D Stokes装配。全局3行粗系统在P4的分布式路径意味着至少一个空粗rank，但本fixture未单独导出每rank coarse owned-row数，不把推导写成额外计数观测。

生产实现仍是冻结v4 source9d1c360 / NUM183999c8 / FEM21498cfc；独立验证器source10031f8 / binary86c8778c，并非FEM同一个binary。SDK004实际编译411个依赖，112+29软件controls通过只构成软件证据。实际native与全部原raw闭合才支撑本次指定缓存API轨迹；geometry/BC/FEM/PDE、任意post配置、任意矩阵后端或性能资格均不由本结果推出。

原2190199（event初始化）、2190314（metadata工厂）与2190856（pending因子getter）全部FAILED保留。成功后独立登录侧postcheck001因未source固定PETSc/NEON环境而在loader检查前置拒绝，诊断亦保留；fresh002只补原环境，原gate/raw和所有阈值未改。

紧凑结果为 `experiments/ddconf/evidence/20261120/coarse-cache-2190956-closed-result.json` 与同名CSV。完整1156原path、17,287,605字节原件逐SHA归档到 `work/performance-evidence/coarse-cache-2190956-passed-001`；index SHA6c2a4c78…，tar SHA c0c36572…。其中保存原batch/outer/native JSON、三P全部产品/launch/checker、精确源/编译依赖与前述独立诊断，不覆盖历史失败。

可注册原contract是 SDK004 `preparation-004/execution/batch/validation.json`（kind `ns_exo_coarse_cache_lifecycle_validation`，scope `synthetic_centerline_cache_api_lifecycle_only`），配同job原生终态 `independent-observation-2190956/native-002.stdout`。Root独立重审与固定总资格登记仍是另一步；本说明不自行登记新大规模cohort。
