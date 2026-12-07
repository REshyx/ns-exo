# checked-stack canonical validator 的独立小门槛

这是格式校验兼容性 review，不是大例、PDE 或性能成功证据。只新增独立 verify fixture；不修改 producer/validator 源码，不触碰冻结 B007/A003/v8，也不启动 MPI。

旧基线取自 A003 `fbf03e250a353a039a7c0d06073c2f542863b710` 的完整 header 和 tool。旧 `Require(bool,const std::string&)` 保持在独立 namespace，不混入新 literal overload。新实现初次 pin 为 `bc5c2d6aa063384bcb51a75812ad571736d19aad`。runner 从 Git 原始字节冻结两侧完整源码，并精确提取真实 `Validate` 模板；只用最小 Registry.names 容器提供原模板的长度边界。

```bash
python3 verify/check-fast-validator-differential.py \
  --old-ref fbf03e250a353a039a7c0d06073c2f542863b710 \
  --new-ref bc5c2d6aa063384bcb51a75812ad571736d19aad \
  --count 24000 --output build/new-differential-result
```

Windows 可加 `--wsl --sanitize`；实际检查使用 ASan、UBSan、`-fstrict-aliasing`。SZ 以裸 C++ `-O2` 复核，没有 PETSc/MPI 或大数据扫描。

覆盖 E/I/L 的接受/拒绝和所有有效解码字段的 double 位、depth、label index/int64 值；同时比较旧 vector、保留的新 vector、initializer-list writer。样本包括 ±0、正负 subnormal/normal 极值、NaN/Inf、depth/保留位/unused slots、重复点、数值 lex 顺序、label 边界与保留位、opposite 等于面顶点。未对齐输入通过 byte decoder 与真实对象拷贝，不把 byte buffer reinterpret 成 double/record 引用。

独立反例明确区分两个排序合同：一个 key 内的顶点按 **numeric lex** 规范排序；完整 record 的外排序按 **全部 unsigned bytes** 比较，负数/正数的 LE double 字节序不能代替 numeric 点序。还保留原来的分层语义：opposite 等于面顶点必须拒绝，但共面且不等于面顶点的点由旧格式层接受，体积/拓扑属于后续几何门槛；新格式层不能暗自改变这一策略。

初次结果：WSL sanitizer 与 SZ 均为 26,048 records、21,849 接受、4,199 拒绝、1,066 writer 对照、120 未对齐输入，接受/拒绝及有效字段位差均为 0。旧 header/tool SHA 已与实际冻结 A003 文件逐字节核对。源 review 未发现保留位、padding、有限数/+0、严格顺序、重复、index 或 opposite 检查遗漏；`GetDouble` 逐 byte 还原整数位后 memcpy，不存在观察到的 double alias/alignment 违规。

错误消息及“首先命中哪个拒绝条件”可能变化，本门槛不要求文本相同。结果绑定完整 old/new header、tool、真实 Validate snippet、fixture、compiler 命令和 binary SHA。最终 EVP utility 必须再绑定最终源码 hash，且仍需完整小例 raw/native/indexed、读入、BC/J/RHS/原真残差门槛；本小测试不能单独批准替换大例工具。

最终 A37 `37b6b6d3fa888d850ec05a76becc6dc657f7274a` 的完整 tool SHA 为 `c07fe7874dd2ca0503608865cae82ea0df0c90bbf60c8fe25ca081e8abe02700`；header 仍为 `5673d48f2c0d41c8a85dbddbc66ed17b00f33c9f61d852fa7002065d60a27479`，真实 Validate 模板仍为 `a2ad5458b5cc4fafb345a3c3ff480697a32ddb5b5b8d29c2c11452ebd5952c3c`。这绑定了已检查的格式逻辑；新增 crypto parse/identity/resource 路径由独立 build/child 验收覆盖。两平台结果和完整源身份见 `experiments/ddconf/evidence/20261120/fast-validator-independent-review.json`。

新 C5 控制器只接受明确的 openssl-evp/O2。`numerics/crypto_receipts.py` 对实际 binary、reviewed header、当前 libcrypto 文件、build ldd、实际子进程 dladdr、resolved path、bytes/SHA、provider version 分别核对；每个成功 producer rank 和成功 oracle/sort 操作必须完整记录。失败 negative 子进程没有成功 completion identity，不把其缺失字段伪装成已观察身份；原生错误码另验。旧 portable 数据仍由原冻结控制器保留，不能靠缺字段默认升格为 EVP 证据。

C5 真实小门槛 `2183332` 已 SUCCEEDED：consumer `07c0a05` 干净 fresh build，固定 A37 EVP/O2 `0e01d623...` 和 B61 EVP/O2 `76730a56...`。11 次启动均为单节点 `cn12052`、实际 `sm,self`；indexed baseline/reuse、raw/native/indexed 三方逐字节、1/2/4 cache readers、schema2、五类 negative、完整 BC、8477 tet/4432 free DOF、J/RHS 和原 own/cross 真残差全过。5 组 cache 的 9 个实际 MPI children、6 个成功 oracle/sort 操作的 libcrypto 均与 build ldd 一致。native 旧参考不冒称 EVP。

新 backend gate SHA `c40ae7108b40e43c646838b9ad8360ba42959c10a437258d237eb697e4602ed5`，对应 `stream-cache-evp-small-backend-summary.json`。276 份小原始证据和冻结系统二进制已本地归档，独立从归档重读 CSR/向量仍通过；原三次失败及 C4 成功原样保留。本门槛没有 37M 输入准入、P128/P256 PDE 或速度结论。
