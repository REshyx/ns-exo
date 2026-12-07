# Pattern 通知 registry 的单 ASM 范围

本候选 shared Prepare 去除重复 PC 指针后最多支持一个 ASM 对象。计数在 OperatorsSet/关联分类之前发生，未绑定或关联其他矩阵的 ASM 也计入；相同指针的 alias 只算一次。factor 和已授权 project shell 不计入 ASM 数量，其原检查保持。

超过一个时，在预检阶段集体返回 `PETSC_ERR_SUP`，精确标记 `RC_PATTERN_PC_MULTIPLE_ASM_UNSUPPORTED`。没有 MatHeaderReplace、PC setter、额外 SetUp 或 per-owner 消费 hook；失败不发布 Plan。动机是 MPIAIJ 的 `MAT_SUBMAT_SINGLEIS` 是一次消费的 hint，单个 Mat 上一次重声明不能保证多个独立 ASM 后续按相同提取策略消费。

这是一项明确收窄的源码合同。旧 shared `5a486a...`、其冻结目录、SDK008/2189313 失败与其他既有记录均不改变。WK472 的字节保持 `eda03ce6...`。项目默认 inner/shared-post/alias/physical 路径只有一个独立 ASM，范围不变；distinct-post 与通用两个独立 ASM 都不获得支持。下一 generic 必须在新 tuple 实测原 alias 正例与两个独立 ASM（含 unset）拒绝反例。本提交本身没有 MPI、作业提交或 PDE 资格。
