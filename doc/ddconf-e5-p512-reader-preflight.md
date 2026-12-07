# E5 P512 的分阶段可行预检

这是在已闭合P128/P256数据上生成的下一档预案，没有四节点分配、P512 MPI或新准入。
独立工具`experiments/ddconf/numerics/e5_reader_scale_preflight.py`只读小JSON指纹，
生成资源、成本和未来campaign argv；`ready_to_execute`、`actual_four_node_proof`和
`new_reader_rank_admitted`固定为false，调用者的布尔值不能改变它们。

研究源基线为779920a02c98f9011255e8edbd586c68cc1c2ce1。原APP、B61/A895、SDK和正式
24项审计均不修改。本工具的P128/P256/P512控制只验证元数据与命令构造兼容，不能代替实际秩。

## 三个边界

| 层 | 已有证据和源码 | P512缺少的实际证据 |
| --- | --- | --- |
| 启动器 | submit可渲染512=4×128/core1；launcher按分配解析hosts/replicas，硬件probe支持至1024秩 | 四个真实host、完整0..511秩、每秩单核及每host128个不同物理核、TCP/cgroup/终态 |
| cache reader | campaign、sort、compare、admit和resume用实际正整数P；旧raw/prewrite/sorted可复用 | 新512读H5、完整E/I/L、独立全字节比较、新P-specific admission；打印512没有证明力 |
| 主构造/PDE | 现有main capacity、final solver、final plan明确只收128/256 | 单独审定的新P512计划/manifest/cert/source合同、实际主mesh及严格runtime/linear/3步门槛 |

正式源码中的`RANKS=[128,256]`、attempt regex、exact final-reader set和layout是已冻结
设计，不把它们简单改成512。原计划和已有时间组不回写。以后若扩展，需新的不可变版本和
新行；同P实际cache准入、主mesh、硬件/运行库/CPU覆盖和求解前置都不省略。

## 可复用的几何基线

小Y30 C5 cache为1487636B、8477 tet；P128/2183444和P256/2183445均真实通过
读出、sort、全字节compare/admit。每套canonical R为20233184B，P256 reader54.444s，
maxrank HWM141877248B。这些只说明旧1/2节点的小例；不外推4节点启动时间或37M吞吐。

37M的独立raw/prewrite已由2183395准备并闭合。P128/2186080复用原reader完成排序/准入，
P256/2186458形成[128,256]共同证书，原bytes/SHA保留。物理计数：

| 项 | 真实全局计数 |
| --- | ---: |
| vertices/edges/faces/tets | 7183990 / 46615570 / 76995540 / 37563960 |
| E / I / L | 168359060 / 150255840 / 381752560 |
| R=104E+128I+120L | 82552396960B |
| HDF5 / Exodus文件 | 5650099066 / 975748264B |

新增P512可继续引用同一generation、独立raw、prewrite及两个已闭合reader的sorted元数据和
canonical文件；无需再转换Exodus或重跑P128/P256 H5 reader。旧[128,256]证书不会因此
自动涵盖512。新证书另写[128,256,512]，旧证书原字节不动。

## 每次新增P的逻辑I/O与峰值

以下是完整成功数据路径模型，不是物理盘计数、ETA或页缓存命中率。若新512物理数据确与
旧canonical相等，则每个hash bucket的条数也相同；用旧逐bucket长度和256MiB记录buffer
可核初始run数均不超过32，故没有额外中间merge pass。

| 新动作 | 已知逻辑量 |
| --- | ---: |
| reader写raw E/I/L | R = 82.55GB，1536个二进制shard |
| sort读raw/partitions/runs及最终geometry检查 | 4R = 330.21GB |
| sort写partitions/runs/canonical | 3R = 247.66GB |
| union compare四pair，计数器只计一侧 | counter4R = 330.21GB；真实双侧读8R = 660.42GB |
| campaign前置+admit的S/H全hash、probe两次H全hash | 2S+4H = 24.55GB |
| 上述已知core合计 | 16R+2S+4H = 1345390244152B |

完整HDF5加载的实际数据/元数据I/O、重复库/源hash、JSON/stat和失败文件不含在该合计内。
file size不等于一次HDF5读取量。SHA在partition读取和BinaryWriter写入时更新，不另计
一次相同payload读；成功private cleanup只unlink本次自有文件，不重新hash所有private runs。
`admit`仍hash原S/H，但不再读一次全套canonical。

新sorter自身峰值3R；连同新reader raw，增量峰值4R=330209587840B。成功后仅本次
private sort文件由原工具按已验证cleanup清理，新增raw+canonical仍保留2R；预检本身不删除。
若尚未证明相等，按所有记录集中到一个bucket的计数界，可能多保留R的中间merge，
增量上界5R=412761984800B。故报告同时给出两个模型，不以均匀hash假设冒充事前保证。

P256成功末次历史aggregate为671053059689B。以此历史值算，新成功同桶峰值
1001262647529B，最坏计数峰值1083815044489B；相对1TiB分别余98248980247B和
15696583287B。历史数不是当前库存。未来必须重新核当前保留量、个人quota和监控余量；
任何新增失败/文件都可能吃掉最坏模型仅约14.62GiB的余量。不能删旧失败来让方案看起来可行。

## 下一次有限资源方案

先审小Y30的四真实节点预检，仍用现有B61和已通过C6的A895，不重建原cache：

- P512=4×128、core1、1024MiB/rank、独占、固定NEON a0c、`UCX_TLS=tcp,sm,self`；
- native1800s/controller1500s，reader600/sort300/compare180/admit120s；scratch cap8GiB；
- sort仍单进程/单worker。reader的8MiB/file、32MiB额外buffer/owner-copy上界及512MiB单label index上界不变；
- 同一次真实job需留完整4host、rank0..511、单核唯一绑定、TCP传递、输入前后不变和所有4stage终态。

这次即使通过也仅是小cache四节点几何/启动器证明，不是37M内存或PDE资格。B61的冻结
launcher仍须在新layout实际验证；主线后来的collector修复不会自动进入旧B61 source closure。
不能只因新主线collector有界，就称旧reader在四节点已经可靠。若发生旧collector瞬时JSON失败，
保留原attempt，另审最窄launcher兼容版本，不能热改B61或把后来的读回补成原成功。

之后才审37M reader：4×128/core1/3072MiB、每node393216MiB、独占、同TCP/NEON；
可先沿原P256有限ceilings native13200/controller12600、reader3600/sort5400/compare2400/
admit120s作为待审上限。P128/P256 reader分别观察到557486080/461705216B级maxrank HWM，
不能据平均条数推断P512峰值。3GiB也不是正式矩阵/GMRES/ILU/粗factor的装载保证。

若仅想产生[512]单P证书，可不列previous readers，comparison双侧只读4R；这与完整union
是不同的明确计划，不能静默删掉旧reader来假称已得到三档共同证书。本轮推荐完整union。

## 工具与回归

输入清单kind为`ns_exo_reader_scale_preflight_request`，metadata列出已pin的prepared、
oracle_sorted、prewrite_sorted、generation及previous_readers。每个描述符可另有`local_path`
映射原档，命令仍使用原`path`。tools记录现有campaign/cache/validator/submit/profile完整FP，
paths是将来的独立DTFS输出与submission。只构造新命令，拒绝重复旧P或旧P包含新P，
避免已知元数据错误等到写出82GB后才拒绝。

```text
python -B experiments/ddconf/numerics/e5_reader_scale_preflight.py --request PINNED.json --output FRESH-plan.json
python -B verify/check-e5-reader-scale-preflight.py --output FRESH-controls.json --observed-sorted ORIGINAL-oracle-sorted.json
```

回归覆盖P128/P256/P512的精确layout、expected ranks、记录宽度、双侧比较量、sort几何
检查读量、输入hash读量、duplicate/坏cache/错误profile/工具/资源/预算/路径拒绝，及真实
37M逐bucket元数据的3R/5R模型。没有P512实际执行占位成功。
