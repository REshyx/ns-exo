# CL/P256/005：保留004失败并前置观察者READY

004/job2187849在计算侧发布request并有界等待90s，期间没有有效observation，故probe
在启动worker之前退出，主solver没有运行。登录ROOT003的实际query成功取到了该job
的FAILED状态，冻结SDK004正确拒绝将它当RUNNING/exclusive采证。ROOT已记录pre-request
等待接续空档的操作原因；不把此称SDK003 parser、KML、硬件异型或PDE收敛失败。

`large_centerline005_retry_plan.py` 从既有28行plan追加一行005，原28行与所有旧字段
逐结构保留，原004和原001的失败均不覆盖。绑定以下**原始**小JSON及各自显式SHA：

| CLI参数 | 原始证明 |
| --- | --- |
| parent-plan | `final-inputs-p256004-001/final-audit-plan.json`，af138806… |
| failed-execution | 004原solver-execution，85d39902…；仅一个failed probe command |
| failed-terminal | 004原FAILED终态，8cdc0f55…；不是新query |
| failed-final | 原SDK003一次finalize=false，a8f9e8c1… |
| compute-request | native-allocation/request.json，6bbdf381…，nonce及canonical source intent |
| capture-execution | ROOT003原typed native query执行，397b6240…，CLI exit0/cleanup通过 |
| late-native-raw | 同request目录native.stdout，b09dbe3c…，query时job=FAILED |
| root-observer-execution | ROOT003原调用失败记录，5c9732ab…；链接原not-RUNNING stdout |

每个参数均有对应 `--<参数>-sha256`。helper还沿原execution核preparation、hardware.log
中的内侧wait-deadline/no-child事实；沿ROOT003核原stdout的严格拒绝原因；核request/
capture的nonce、created_ns、canonical hash、同job和冻结observer/CLI身份。query执行
成功与RUNNING资格成功是不同事实，不能把capture.passed=true当整个采证通过。

SDK003保持01804c23…/consumeraf36efbc…，从父plan已有revision中的index/publication
重新核对，不修改或替换其source。APP4c/f623/923、共同证书、manifest、runtime、
数学/profile/资源预算均不在本helper中改变；原compute native_wait_seconds仍必须90。
不读取大payload，不运行MPI、query、observer或submit，也不生成任何future READY。
它只产生新的29行小metadata文件，不能覆盖原输出。

005只有未来独立strict linear数值、runtime/main CPU覆盖、profile/输入/源码/库和
native终态全部通过后，才可作为CL/P256的transient001及linear002/003基线。005不消耗
002/003编号。新 `baseline_prerequisite_override` 明确覆盖该方法原candidate004；旧
conditional mapping仍原样留在28行父结构内，并不被伪改为通过。RAS/hand及P128的候选
基线不变。ROOT需按实际passed行调用gate-transient/保存repeat前置审计，不凭计划许可。

## 新增的未来启动顺序声明

1. 先完成005的实际fresh prepare/public/native previews与ROOT完整审查。
2. ROOT启动独立、source-pinned、正有限期限的文件watcher，验证预期SUB/request路径
   与审定的APP/cohort/prepare身份。必须拿到原始READY并核实际存活进程后，才唯一submit。
3. watcher等未来真正SUB文件和计算侧request，校验实际job/nonce/source intent，随后
   **调用一次冻结SDK004 observer**。计算侧90s规则不变；不使用FAILED、空响应或旧job
   的observation替代。未拿到READY、watcher提前失效或身份改变均不能声称启动链合格。
4. watcher本身实现/receipt由ROOT负责。本helper中的policy是声明，
   `actual_readiness_observed_by_generator=false`；不预填不存在的source/proof FP。
   有限watcher不能覆盖任意长队列；ROOT必须避免其到期后留下无人接续的待启动作业，
   明确管理已提交的自有job，不能在计划层假装无限等待或自动重投。

诊断记录compute请求创建时间与login query时间，但不以跨host零时差作为必要假设。
由同一请求nonce/hash和raw FAILED、内侧wait错误、0worker/0main闭合失败范围；精确
操作接续原因仍按ROOT原日志归档。source Intent含Unicode时使用sort_keys、紧凑分隔、
ensure_ascii=False、allow_nan=False的UTF8 canonical SHA。

控制入口 `verify/check-centerline005-retry-plan.py --output FRESH.json` 只创建明确标为
synthetic的小metadata，核append-only、旧字节不变、005未接受/READY未观察、错nonce/
source/CLI/job/hash、内侧90不可放宽、错误policy/P、被提升的旧终态/finalize、错误
query结果/cleanup/时间，以及不假设跨host零时差。未执行实际29行revision或新作业。
