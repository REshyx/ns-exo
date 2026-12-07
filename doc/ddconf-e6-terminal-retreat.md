# Y65-K64 P 的端部退距诊断

原始构造 2192519 的 P 网格保留原字节，`coarse.e` SHA 为
`2229604b61e5cc5f77be9b853b2f4bfe4200eabf5e627882c477bbbc72dc3dab`。
原 .25 半径方案的三臂配额实测为 **22、22、19**，另有一个 junction，共 64 个内点。
旧函数 `e6_plc.centerline_points` 不改；新函数以旧 recipe 和原有序点表校准，
在同一图上仅将末端退距改为半径的 .50 或 1.00 倍，固定每臂配额，再按弧长均布。
不是重新按新长度分配配额，也不改变表面、点数、背景尺寸或加入 E 边约束。

入口端的三个位置预声明为 −2.395、−2.29、−2.08 cm。后两者是算法计算值，
尚不是已运行的生成或 FE 结果。原 .25 的空列事实及原失败继续保留；不重跑 V 对照。
`verify/fixtures/e6-retreat-y65-quarter.json` 仅从 2192519 原 graph、recipe、点表提取小控，
附三份原始文件指纹；它不伪装成一次新的几何构造。

统一入口 `experiments/ddconf/e6_retreat_execution.py prepare/run` 固定：

| 阶段 | 固定来源 / 内容 |
| --- | --- |
| 几何 | 原 cb270 E6 constructor 和原 TetGen driver `c2ada390…`；.25 复制原网格，仅 .50/1.00 新生成 |
| PLC / BC | 原 Y65 fine `4af69be5…`、graph `89b27bab…`、全部原 SideSets/法向字段/入口波形与 RC 文件 |
| 实际 FE | SZ APP `9d1c360…` / NUM `183999c…` / binary `21498cfc…` / build `231a00aa…`，同一 P1 单秩 E2 分支 |
| 导出 | 原 `-ddconf_transfer_export_prefix` 的完整 CSR 与细/粗坐标、分量 Vec；逐点逐分量统计非零列支撑 |
| 环境 | 同一单核共享 allocation，NEON `a0c1b98…`，TCP/SM/SELF，单线程 |

APP9d1 没有后继 8256 源的 `-mesh_transfer_point_export_dir` 和
`-mesh_transfer_owner_rows`，因此不能复制 Dawn 24-MPI 的整条 argv。
本诊断仅单秩，直接读取真实完整 E 和物理 DOF；没有 owned-row 分片歧义，
也不声称观测了新 point stream 的 remote repair 标志。
原 E2 常数/仿射压力检查及原非零退出保留，不修改生产代码或容差。

每个变体都保留生成失败、实际 TetGen stdout/stderr/cleanup、完整质量行、
精确点双射/表面 marker 和 Exodus `(elem,side)` 回读，以及真实 FE argv、launch、CSR/Vec、
列支撑和所有源、输入、库的前后身份。两次新生成使用与 .25 相同的 ARM TetGen 二进制，
避免另造跨架构后端干预。原 .25 实际 FE 也在同一 APP 下重测，并要求仍是点 22 的四个空列。

独立终态后审还须将 .25 的物理 E 与已封 Dawn 23295499 的原 E 对齐比较
（原 `rtol=1e-11/atol=1e-12`）；内层控制器明确不冒称已经完成这项校准。
若不符，保留新观察，拒绝把变体解释为纯退距效应。每点的四个分量及相应支撑列必须来自
真实 PETSc 导出；粗网格有该点、定位无投影或角度改善均不能代替列支撑。

原 SDK001 的实际 prepare/预览仍保留0提交。提交前源审发现普通 allocation leader 不承诺父进程
已单核绑定；旧2192519是由 drun 运行 Python，不能将其单核 affinity 套给普通 leader。
后继 SDK002 增加一次独立30 s、单rank的实际资源观察，worker 的 job/rank/PID/host/CPU/cgroup
须逐项等于原 pre-exec 见证，结束后仅用这次同job实际CPU执行公开 `sched_setaffinity`，
再运行几何和三条顺序 E2。不是猜第一个 CPU，也不是嵌套 drun；父进程绑定不扩展到其他作业。
该过程不证明 CPU 类或 kernel cpuset 隔离，不授予性能资格。

预算为共享 1 节点、1 真实核、2048 MiB；原生 900 s、外层 840 s、控制器 780 s，
资源观察1次30 s、两次 TetGen 各60 s、三次 P1 E2 各120 s，保留后审余量。没有 PDE 求解、
大矩阵导出或性能资格。支撑、质量改善也不证明粗算子可逆、原方程收敛或取得加速。
将来若另做冻结求解，必须单独用原目标真残差验收，不能用估计残差替代。

首个实际作业 2193307 于 13:47:54–13:48:14 UTC 在 cn12038 以
FAILED/native10001/job1 结束。原 `scheduler.log` 显示，控制器在
`libraries_before` 调用原 `construct.libraries` 时，把原 `e6_plc.fingerprint`
的32 MiB小输入上限误用于 APP 动态库，报 `ValueError: E6 small-input bound`。
此时只有空 execution 目录，未创建 resource worker、TetGen 或 FE child；
不能把这次失败解释为退距、几何或 FE 失败。bootstrap 的四份文件前后指纹相同，
但原 run rc1、closure=false、result 缺失，全部原样保留。

后继源只为动态库设置单独的有界流式指纹：每库256 MiB、最多96库、总计1 GiB，
1 MiB块读取，前后核 device/inode/size/mtime；不修改网格/JSON的32 MiB上限。
`ldd` stdout/stderr 在后续校验失败时也落盘；实际库捕获置于结果和780 s控制器边界内。
prepare 另做真实 login 库捕获以提前暴露此类控制器前置错误，但该记录不代替 compute
前后闭包。原APP、构造器、TetGen、物理、配额、三退距、native/child预算保持不变。
ROOT 已授权在独立新目录进行一次同参数重试；该授权不覆盖患者 V/P/E 构造。

`numerics/e6_retreat_transfer_replay.py` 是后处理工具：按细/粗物理 DOF 重排全部
CSR 条目，以 `rtol=1e-11/atol=1e-12` 比较原 .25 E，显式零的存储差异单列；
独立按列累积非零次数、L1/L2及每点四分量，并核原 support.json。
21项小控制覆盖重排、隐藏的单条系数改动、显式零、重复列、NaN、物理键碰撞、
缺分量和伪造支撑统计。原 Dawn23295499 的1,274份/70,155,257 B已逐SHA重读，
其 P1 E 实测5705×2145、15,302存储条目、4空列均在点22（−2.395,0,0）cm；
原整作业因 V1 真残差失败，不因本次 P 支撑重放而被改成通过。
后处理工具本身不验原生终态和源/输入/库闭包，也不授 PDE 或性能资格。

### 实际 2193525：支撑变化与原失败分别保留

同资源重试于 13:58:12–14:05:43 UTC 在 cn12038 结束，原生仍为
FAILED/native10001/job1。四次真实单秩 MPI（一次资源观察、三次 P1 E2）和两次
新 TetGen 都正常退出、owned cleanup 通过；源、全部输入及库前后记录闭合。
整批失败来自原预声明的 .25 **恰四个 exact-zero 空列**校准，不是后两档构造失败。

| 末端退距 / 半径 | 粗 tet | 精确空列 | 入口端点 u/v/w 各非零行 | 入口端点 p 非零行 | 最小二面角 | 小于1°单元 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| .25（原网格字节） | 5230 | 3 | 0 | 2（尾量） | 0.32748° | 8 |
| .50 | 5282 | 0 | 33 | 53 | 0.63240° | 5 |
| 1.00 | 5295 | 0 | 61 | 86 | 0.18499° | 4 |

三档都是64内点、同一1751表面点/3498标记面、5705细 DOF和2145粗 DOF。
原 .25 在新环境下压力列的 L1=6.59493116×10⁻¹⁷、L2=5.53683732×10⁻¹⁷，
三个速度列仍严格为零。它与旧 Dawn .25 的全部15,302个物理 CSR 存储条目、图形逐项
对齐后，最大系数差8.66779652×10⁻¹⁵，原 `1e-11/1e-12` 容差下0失败。
因此独立数值 E 校准通过，原 exact-zero 行校准和整批 native FAILED 仍不改写。
另列的 `|coefficient|>1e-12` 支撑仅为浮点尾量诊断，不是更换门槛；此口径空列为4/0/0。

.50 与1.00入口端点各分量的列 L2分别为1.88883964和2.92549788，全部粗列都实际
获得非尾量支撑。退距同时改变整条分支的等弧长点位置及重新生成的连接，并不是仅移动
一个点。最小角和质量分布没有单调改善；不能从0空列推导粗矩阵可逆、PDE收敛或速度优势。
旧 V1 真残差失败、本次 .25 校准失败均保留，没有新 PDE 求解。

完整324原件/24,241,993 B与旧1,274原件/70,155,257 B都由
`numerics/e6_retreat_closed_replay.py` 固定 index 逐SHA重读。它还复核实际子argv、
P1物理 CSR/Vec、每点四分量支撑、原生失败、源/输入/库记录和 profile闭包。
新原件 index SHA `dca382f6512ac44c59d6c3fc0af0426cd62ebac4f51eb5f2bdbeea00d66ef7f4`；
同目录 `e6-retreat-2193525-summary.json` 保存原始远端路径与 archive 指纹。
