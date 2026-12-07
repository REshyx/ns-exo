# RC 容量与正式入口的源码发布合同

本工具打包和检查外部 SDK 源码。szcs 已完成四项小规模验证。源码登记了应用提交 `9d1c360`、实际二进制、PETSc 和四份原始作业终态。P128、P256 的新构造和正式求解分别登记。[四项资格与原件](../experiments/ddconf/evidence/20261120/rc-v4-four-gates-qualification-bundle.json)

## 固定源与资格

应用五元组和外部 SDK 的 Git 提交分别登记。策略 `rc_registered_cpu_aij_v1` 固定使用 `controlled_rc_graph`。通用生命周期 2189764、生产矩阵对照 2190280、六组三步积分 2190606、粗缓存生命周期 2190956 均已核对计算结果和调度器双零终态。注册还绑定源代码核查、子进程清理实现及其回归原件。[当前注册常量原件](../experiments/ddconf/evidence/20261120/rc-v4-capacity-outer-registration.json)

构造的执行和终态复核都按该次请求选取来源，核对源码、数值源码摘要、程序、编译记录和实际 PETSc。源码核查发现最初的校验器 `c1498b2` 会用基线身份校验候选。修订后的 `7f5377d` 已用两种正确身份和逐项替换的错误身份作过回归。原容量 SDK002 的作业仍由原 `31efa0b` 复核。发布时另核当前校验器及子进程清理实现的逐文件摘要。[修订与回归](../experiments/ddconf/evidence/20261120/rc-v4-capacity-cohort-revision.json)

候选首次 P128 准备发现，SDK002 硬件验证器和候选外层控制器需要各自版本的公共模块。容量校验器 `01e4466` 现在分进程加载这两个版本。ARM 实机用原 P128/P256 硬件记录重放，逐份核对了配置、发射记录和原始测量，并覆盖误载与子进程失败。该验证的范围为元数据与进程隔离。[实机验证与源码](../experiments/ddconf/evidence/20261120/rc-v4-capacity-outer-revision.json)

同字节几何证书可以引用原始闭包，但新 RC 应用仍须重新完成每个 P 的容量。容量 `phase=mesh` 不执行 RC 图扩展，不证明矩阵/PC 内存或 PDE 成功。后续正式线性/三步仍走新固定 policy 的 public 入口、共同 [128,256] 证书、各自同 P 新容量、同 allocation 严格硬件/runtime，以及真实线性前置，不能因源码发布而省略。

## 打包与安装后核对

`experiments/ddconf/rc_sdk_source.py` 沿用现有 formal SDK 的完整 `git archive` 方式，输出 `source.tar`、`source-index.json`、`package.json`。必须 clean HEAD 与完整 40 位提交一致，实际执行的 publisher 字节也必须在该提交中完全相同。所有 regular 文件逐叶登记 bytes/SHA；所有 tracked symlink 只登记原 link payload 与其 SHA，绝不读取外部几何目标。完整源码保留工具、审计器、入口及其既有依赖；不按一个短名单删减归档。额外检查容量、正式入口、policy、materializer、三种 auditor、run.py、outer helper/common 等必须存在且归档不包含根目录 `ns_fem`。实际链接数量由归档产生，不能写死“60 已验证”。

输出父目录先由 ROOT 明确选择，目标本身必须不存在。SDK 目标限定在新的 `ddconf-rc-main-gates-sdk-YYYYMMDD/sdk-NNN/ns-exo` 命名空间。工具只产生本地包；ROOT 审核后复制归档/index 到新的远端命名空间并检查目标不存在，再解包。归档只允许目录、普通文件、符号链接；重复、绝对/穿越路径、link 后代、hardlink/特殊实体拒绝。小证明每份 16 MiB、聚合 128 MiB；源码 regular 内容 4 GiB、实体 10000 的有限上限是拒绝上限，不是当前实际大小。

以下命令以登记四项原始作业的 SDK 提交为输入。

```bash
python3.9 -B experiments/ddconf/rc_sdk_source.py package \
  --repo "$REVIEWED_SDK_REPO" --source-commit "$REGISTERED_SDK_COMMIT" \
  --installed-root "$BASE/ddconf-rc-main-gates-sdk-20261120/sdk-001/ns-exo" \
  --output "$NEW_LOCAL_PACKAGE_DIRECTORY"

# ROOT 复制并安全解包后，外部 index bytes/SHA 来自已经独立审核的 package。
python3.9 -B "$SDK/experiments/ddconf/rc_sdk_source.py" verify \
  --root "$SDK" --index "$SDK_PARENT/source-index.json" \
  --index-bytes "$REVIEWED_INDEX_BYTES" --index-sha256 "$REVIEWED_INDEX_SHA256"
```

`verify` 重新哈希全部 regular 源文件、核完整集合和每个 symlink 文本，随后从已核源码读取固定注册并重新核全部小证明。新增、缺失、同大小改字节、类型替换、链接目标变化、资格原件变化都拒绝。链接目标始终不跟随。默认实际 root 必须等于 index 的安装路径；离线归档只能显式 `--relocated-source-check`，结果 `installed_path_observed=false`，不能冒称实际远端安装观测。

源码/小证明核对成功不意味着 SDK 回归、容量、PDE 或性能通过。ROOT 仍须在新实际安装目录执行受审且有限的 metadata/入口回归，并独立登记命令、输出和源闭包；publisher 不隐式执行回归。已有 REGNone 源测试、软件编译或旧 cohort 结果不替代此项。新的发布 receipt 应绑定 source-index、package、四门槛 bundle 与独立回归原件；不得仅用 `package.passed` 提升资格。

## 小合成检查

```bash
python3 -B verify/check-rc-sdk-source.py --output "$FRESH_SMALL_FIXTURE_DIRECTORY"
```

该检查只创建独立临时 Git 源和明确标注 synthetic 的小 JSON/字节；不修改真实注册、SDK、证书或应用输入。覆盖空注册提前拒绝、实际执行脚本与 Git blob 一致、完整源码/证明、重复输出保全、旧 namespace/脏源拒绝、missing/same-size/extra 源漂移、证明漂移、外部 index pin、unsafe/duplicate JSON、helper/finalizer 身份，以及外部断链不跟随、link 后代/hardlink 拒绝、失败包保留。Windows 无创建真实 symlink 权限时明确记录未执行该两项；Linux 实际做断链/改链接负例。合成 PASS 不授予实际 SDK 发布或数学资格。
