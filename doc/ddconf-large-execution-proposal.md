# 大例 P128/P256 的冻结线性与三步积分执行建议

这是待执行流程，不是大例成功证据。先通过新 backend 的小例穷尽记录、BC、J/RHS 和原真残差门槛，再冻结实际 backend/source/build/runtime。native 与 indexed producer 必须分别记录，不能由前者的小例证明代替后者。

## 输入与 reader 门槛

1. 独立 raw Exodus oracle 与同次转换 prewrite 只做一次；保持 source、cache、registry、完整 E/I/L 外归并基准和 generation 身份。
2. 对该 cache 实际 P128 stream 读入，外归并比较，产生新的 `admission-p128.json`，再执行 P128 mesh。实际 cells/free DOF、边界、布局、构造阶段与各 rank RSS 均须完成；超时未打印 DOF 仍记 unknown。
3. 只新增同一 cache 的 P256 stream，复用原 oracle/prewrite/P128 sorted 基准，以 `expected_reader_ranks=128,256` 生成**新** final admission，不覆盖 P128 文件、不重新转换。
4. P256 mesh 通过后，P128/P256 的正式求解统一引用同一 final admission、同一 cache/source hashes、同一物理/边界配置。入口逐 P 检查真实 proof；几何准入不替代 PDE 验收。

第 2 步的 P128 mesh 容量门槛可与 P256 reader 独立排程。它保留原 `[128]` admission 和独立 capacity audit plan，只证明构造/DOF/资源，不包含 PDE 求解；第 4 步的最终求解 plan 则统一 pin 新 `[128,256]`，不强行纳入早期 mesh、不改写其旧闭包。批量模板中 `final_admission_sha256` 是各自计划所选证书身份，早期 capacity plan 可填原 `[128]` SHA；不能把跨计划身份错配叫成 PDE 失败。详见 [容量与最终求解 scope](ddconf-large-audit-execution-contract.md#早期容量门槛与最终求解分开)。

每份新 admission 用 `experiments/ddconf/cache_case.py --admission <本项目内新文件>
--output runs/ddconf/mesh-inputs/<新manifest>.json` 创建对应 case。工具通过公共准入检查，
保留原 profile/method/边界/粗空间配置，写新的 manifest 与 provenance，拒绝覆盖。
缓存、原 Exodus 与 admission 均须位于同一 frozen 项目；外部 proof JSON 仍按其指纹只读引用。

先用 mesh 实测的 max/sum RSS 审定后续预算，并计入局部分解与粗解额外峰值。单节点 `sm,self` 只承诺单节点；多节点须通过对应 transport gate，分别记录 actual PM、wrapper 环境与布局。P128 与 P256 是不同并行布局，不混作重复样本。

## 求解矩阵与命令形状

每个 P 各做 RAS、centerline、hand 的独立 frozen-linear 与 transient，首轮共 12 个求解 run。使用独立 allocation/run-id，避免一个方法的 deadline 截断其余方法。先审通过 mesh 的资源信息，再填写预算；本建议不预设大例时限或宣称内存足够。

下列 `$MANIFEST/$CASE` 仅指已冻结并通过双输入闭包的最终 manifest/case；`$P/$METHOD/$RUN_ID/$TIMEOUT` 在每个 reviewed submission 中取具体值。命令由公共 submit 包装，不从登录节点启动 MPI。

```bash
python3 experiments/ddconf/run.py --manifest "$MANIFEST" run \
  --platform szcs --ranks "$P" --threads 1 --role formal \
  --campaign large-final --run-id "$RUN_ID" --experiment E5 \
  --case "$CASE" --method "$METHOD" --profile controlled \
  --phase linear --composition multiplicative --coarse-weight 1 --timeout "$TIMEOUT"

python3 experiments/ddconf/run.py --manifest "$MANIFEST" run \
  --platform szcs --ranks "$P" --threads 1 --role formal \
  --campaign large-final --run-id "$RUN_ID" --experiment E3 \
  --case "$CASE" --method "$METHOD" --profile controlled \
  --phase transient --composition multiplicative --coarse-weight 1 --timeout "$TIMEOUT" \
  -- -ts_max_steps 3
```

不在 37M 首轮启用完整 J/向量导出；小例已按物理 DOF 重排独立验证缓存 J/RHS，正式线性 run 仍对分布式实际 J/RHS 检查真残差。所有容差、restart、maxits、RC 一致 Jacobian、dt、稳定化和 ILU 保持受审 controlled 配置；`-ts_max_steps 3` 是唯一显式时间长度覆盖，并进入实际 argv。

## 成功、失败与可比性

- frozen-linear：必须有完整 ready/mesh/signature，独立 `BENCH linear` 真残差不超过原 target，合法收敛原因、实际 PETSc/输入前后身份/launch 均通过；构造完成不能替代这一层。
- transient：除公共入口检查外，独立审计 `accepted==3`、`rejected==0`、全部 KSP 原 target 通过、TS 正常结束，记录实际终点与有限 solution norm。不能把一条成功冻结线性求解称为三步完成。
- timeout、MPI/transport abort、构造失败、KSP 迭代上限/分解失败、TS 未完成分别分类；保留失败参数和日志。继续其他独立 run，不以调容差、延长 iteration cap 或换 backend 覆盖原失败。
- 跨方法先验物理系统可比性与性能 runtime 可比性分别检查。hand/CL 的粗域外投影、remote support 与最大 snap 必须报告；近似 step 不要求不同分区逐值相同，PDE 真残差门槛保持。
- 总成本主表使用完整阶段和 frozen `KSPSolve`（包含实际 PC/setup-on-blocks），monitor 的 linear 窗口不能跨方法冒称统一纯 iteration 成本。当前 multiplicative 粗校正每次包含 pre/post 两次 local，RAS 每次一次；同 sweep 对照仍属 E7 待实现工作。

仅当相应 run 实际完成，才报告“37M 输入可读”“P128 构造”“P256 冻结求解”“三步时间积分”等各自层级。单节点 P128/P256 结果不代替多节点强扩展曲线。
