# 三次候选P256物理1D冻结求解的封存窗口

本报告将新关闭的2192799加入2192384、2192797。三次原严格native/数值/runtime
终态均通过，都是2×128、48次GMRES、同2s启动采样政策、9d1/NUM1839、
binary2149/build231a/PETSc48。这里只重读本地封存原件，无新MPI、队列查询或资格。
前两次报告、数据和命令保持原字节；新报告中它们的完整run对象也逐字段等于旧报告。

## 全部原值与描述统计

| 窗口 | 2192384 / s | 2192797 / s | 2192799 / s |
| --- | ---: | ---: | ---: |
| 完整`BENCH frozen` KSPSolve调用 | 142.113041684 | 257.251112434 | 241.286241588 |
| `BENCH linear` pre/post hook内 | 97.190040926 | 216.752887170 | 202.413785890 |
| 完整减hook，多区段外差 | 44.923000758 | 40.498225264 | 38.872455698 |
| frozen系统装配 | 59.487742293 | 62.531104776 | 60.834655149 |
| mesh/FE/transfer就绪 | 1422.273261925 | 1611.436116551 | 1544.118603039 |
| public进程墙钟 | 1768.571109633 | 1985.762590436 | 1899.653987844 |
| 粗层`coarse_factor`设置子窗口 | 2.307356907 | 2.583245827 | 2.972699328 |

完整调用的三值中位数为**241.286241588s**，范围142.113041684–257.251112434s。
第三次相对首个完整增加99.173199904s，hook增加105.223744964s，外差减少6.050545060s。
与第二次相比，第三次完整少15.964870846s、hook少14.339101280s、外差少1.625769566s。
三点统计仅为描述，不构成运行条件的因果控制或分布估计，不丢弃最快或最慢样本。

独立首次完整PC设置计时仍为null。实际源中的KSPSetUp/SetUpOnBlocks在pre hook前，
post hook结束计时后还有真残差/报告，因此外差不能称首次PC设置。
coarse_factor也不含此前inner ASM的设置。第三次coarse_factor反而最长，完整求解
比第二次更短，不能用这个单一子窗口解释整个差异。

## PETSc MainStage事件

全部79个事件名称及count(max)三次一致，下表保留原打印的累计最大秩时间。

| 事件 | count(max) | 2192384 / s | 2192797 / s | 2192799 / s |
| --- | ---: | ---: | ---: | ---: |
| KSPSolve内部事件 | 1 | 97.205 | 217.42 | 202.41 |
| PCSetUp | 2 | 57.601 | 82.187 | 70.867 |
| PCApply | 50 | 94.047 | 211.38 | 197.94 |
| PCApplyOnBlocks | 100 | 30.485 | 121.70 | 107.42 |
| MatSolve | 150 | 73.483 | 151.03 | 138.20 |
| MatILUFactorSym | 1 | 9.1127 | 35.086 | 22.285 |
| MatLUFactorNum，未分owner | 2 | 6.6166 | 21.393 | 19.939 |
| KSPGMRESOrthog | 48 | 7.3086 | 50.735 | 51.681 |
| VecMDot | 48 | 6.8408 | 49.621 | 51.276 |
| BuildTwoSided，整个MainStage | 466 | 91.616 | 196.05 | 189.49 |

第三次部分PC/因子事件短于第二次，但Orthog/VecMDot略长。第三次VecMDot的
time max:min打印为306.4。这些事件的rank极值、打印舍入及累计嵌套范围不同，可能含
等待；不能相加作互斥分解，也不能把VecMDot或BuildTwoSided直接命名为网络耗时。
相同迭代数和事件count排除了“多做若干次所记录迭代/事件”这种简单解释，并没有
测得CPU频率、内存带宽、NUMA、系统负载或独占通信成本。

## 秩、采样文件和内存

| job | 两个实际host | raw文件 / envelope / sample | 已采样不同秩 | launcher后sample范围 / s |
| --- | --- | --- | ---: | --- |
| 2192384 | cn19568 / cn19569 | 4 / 512 / 653 | 256 | 1.072675442–4.974110488 |
| 2192797 | cn12120 / cn12130 | 2 / 256 / 384 | 256 | 1.534166204–4.721741311 |
| 2192799 | cn12100 / cn12120 | 2 / 256 / 376 | 256 | 1.634713732–4.332521599 |

每次每host实际128个互不重复的物理核。完整原采样文件与launcher合并envelope的
多重集相同；重复envelope没有计成更多进程。每个原file的metadata、host、SHA、
sample范围均单列，未从文件名补造连续窗口。三次同2s组可描述汇总，原1–5s的有限
启动期观测不等于整个数百秒求解期间的持续CPU测量。未来不同配置时长仍分别分组。

主机集合在后两次有cn12120重合；原件没有同一时间点逐物理核计算或节点负载测量，
不能仅凭这个重合定位慢节点。三次CPU class70156668…、实际每host七个KML文件、
NEON profile、MPI输出、输入、规范化参数、细布局和ASM签名均相同。
kernel cpuset仍是原unknown_unreadable，原严格合同采用native_exclusive_allocation_v1，
没有被本报告改成内核已读或新的性能资格。

| complete阶段原字段 / B | 2192384 | 2192797 | 2192799 |
| --- | ---: | ---: | ---: |
| max_rank_hwm_bytes | 1692430336 | 1694146560 | 1687646208 |
| sum_rank_hwm_bytes | 406759673856 | 408258682880 | 408097853440 |

HWM是进程从启动以来的高水位，sum不是同步节点RSS；没有将native总账内存改写为
真实rank峰值。37563960细tet、23151328自由DOF、fine layout807af72d70e48512、
ASM436d9eb0221d8ac2、7665个1D粗DOF及5929110个新增RC唯一槽均保持原值。

## 复放与原件

同一`compare_closed_centerline_p256_windows.py`已支持两或三份固定job，无须改解析器。
精确三份参数在新目录`work/performance-evidence/rc-cl256-three-closed-timing-comparison-001/`
的replay-command.json。另存完整JSON、时间CSV、79事件CSV、原件解析索引、FEM/PETSc
源快照，以及offline-code中的实际比较器/原解析器字节。

```text
python -B experiments/ddconf/numerics/compare_closed_centerline_p256_windows.py \
  --closed CLOSED-2192384 --closed CLOSED-2192797 --closed CLOSED-2192799 \
  --source-repository LOCAL-GIT-WITH-9d1 --petsc-itfunc ARCHIVED-itfunc.c \
  --output FRESH-DIRECTORY
python -B verify/check-closed-centerline-p256-windows.py \
  --actual-report FRESH-DIRECTORY/comparison.json \
  --previous-report ORIGINAL-TWO-REPORT/comparison.json --output FRESH-controls.json
```

本次核验3642份/70574174B原件。新检查可选`--previous-report`，独立核旧报告SHA、
两份run对象完全保留、三列CSV/79事件列顺序及三值中位数。未提供该选项时旧控制
调用方式和42项范围不变。原P128工具、数据及命令也保持原字节。
Windows/WSL的新三样本检查各49项通过；旧两样本调用方式各42项通过。
