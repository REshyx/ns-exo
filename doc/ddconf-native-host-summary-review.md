# 两节点原生主机摘要的独立消费者修复

正式 P256 的 RAS2187551、hand2187571、centerline2187583 均在 public main 前
FAILED10001/job1。SDK004 原始探针完成256 rank、两主机与两个真实当选者，
但 SDK002 的 native_allocation 把 taskExecNodes 当作逗号/空白分隔的平铺列表。
原生真实摘要 cn[12162,12172] 因此被拆成两个错误字符串。旧 SDK002、
三个 FAILED、原 final=false、没有 public main/canonical 的事实全部保留。

新 native_task_hosts 只展开明确且有上界的语法，不调用 shell、不按集合吞掉重复：

- 原来的完整 hostname 平铺列表继续支持；
- 一个前缀后接方括号中的十进制 suffix 列表，保留前导零；
- 同宽、非递减整数区间可有界展开，展开数不得超出实际节点数；
- 非字符串、空/缺/多成员、重复、嵌套、混合压缩表达式、非数字 suffix、
  不同宽度/反向/超大区间与未知格式均拒绝。

真实冷重放覆盖方括号枚举；区间语法只有明确标为 synthetic 的控制，
不声称本次调度器实际输出过区间。

摘要展开后仍必须与实际 probe host 列表完全相同，taskExecNodesCount 必须为
真正整数且等于请求节点数。原来的逐主机 nodeResUsages、P/N/每节点rank、
唯一 CPU/core/PID、资源亲和/内存、allocation 文件、主程序覆盖和原生终态检查
全部继续执行。不能只信摘要、producer 的 passed 或调度器型号字段。
任何已知主机/资源矛盾仍拒绝，不改 kernel unknown 的解释。

verify/check-native-host-summary.py 的47个有界控制包含平铺/压缩/前导零/区间，
以及缺失、重复、额外、错误主机、错误资源、错误 job 和失败状态等反例。
可选六个实际小文件只验证原 RUNNING native allocation 可以被正确解释；
原 FAILED terminal 必须继续拒绝，不产生任何 PDE 或性能资格。

ROOT 另逐 SHA 重核1757份36,166,948B原件，并以新消费者对三个真实探针的
所有256 rank、全部 runtime window、七库记录、RUNNING原生记录和外部握手
完整冷重放。RAS有384份runtime envelope，另外两例各256，全部逐条检查，
没有按rank丢弃窗口。共享 profile/source 小元数据从独立核验过的同路径同SHA
副本解析；首次缺共享profile映射的冷回放失败另留，不修改原件。

冷重放只重建硬件和原生观察。三个原作业仍 FAILED、原controller/final仍false，
main_attempted=false，PDE=null，performance_qualified=false。真实小P4完整
numeric/runtime/native冷回归通过，原hand多窗口硬件回放及旧协议控制继续通过。
新代码须发布到独立 SDK003，后续 P256 三方法各使用显式004新计划/新prepare/
新提交；002/003保留为达标后的计时重复，失败时间不能进入扩展比分母。
