# Dawn 单节点采样器的终态所有权

23296292的原始失败全部保留。九条runtime envelope都有4/4真实执行中样本但最终
`publication_completed=false`；其中五条已经输出完整frozen solve。旧rank wrapper
先以`start_new_session=True`创建sampler，再将自身exec为solver。sampler仍继承
rank的Slurm step cgroup，setsid只改变会话，不改变cgroup；没有进程等待其最终写入。
旧stderr/stdout均丢弃，也没有sampler PID/退出码。原件因此支持这一生命周期风险，
不能单凭最终False证明当时具体收到了SIGKILL，亦不能因样本齐全就追授成功。

新路径仅用于**单节点Dawn、分配主机确为当前launcher主机、duration>0**。外层
batch launcher在MPI运行时读取原子rank/window声明，直接托管同一sampler。rank
仍在原PID通过原os.execv进入solver，argv、PMI描述符、绑定和数值进程退出不变。
sampler继承batch父进程的cgroup，由这个父进程条件等待与reap；它不会跟随srun
任务step的孤儿清理退出。新增实际producer PID/PPID/startticks/cgroup和stdout、
stderr、退出码/cleanup记录，可验证所有权，而非依据同名host推定执行进程身份。

新rank记录保存exec前/proc start ticks；采样在读取exe/affinity/context两侧核
同PID的start ticks和原cgroup一致，PID重用不计为样本。新collector仍要求原来
全部实际rank覆盖、每个观测window的最终True和全部绑定/环境验证，没有减少默认
2s、伪造退出后样本或将False改成True。尚未被看到就退出的程序仍须失败。

MPI退出时立即保存原started/finished窗口，随后单列sampler closure额外时间。
join只等实际子进程结束，最多剩余采样窗口(min(duration,10))加2s有限管理余量；
没有为了成功而增加固定sleep。数值程序BENCH计时不改，完整公共进程时间仍包括
行政收口，不能把额外时间并入KSPSolve或与旧失败/不同cohort作速度比。
正常非零MPI退出码仍保持；SIGINT/TERM/HUP转给所持MPI与sampler，停止后按
PID/start identity收尾，不能因已有有效样本隐藏失败/中断。

多节点Dawn、SZ/local和duration=0继续旧路径；旧rank记录和旧windows的读取规则
未变。这个首版没有声称修复所有跨节点采样生命周期，亦不改变已冻结APP/SDK。
新增软件控制覆盖默认2s的短/正常/四rank模拟、正常exit7、sampler失败stderr、
错PID寿命、未知记录cleanup、SIGTERM、显式关闭和原False仍拒绝。它们不用MPI
或scheduler，不取代下一份真实Dawn共享P4小回归。

新增生命周期时刻只按可观测范围命名：每个rank保留最后真实sample时间和首次
`/proc`身份消失/改变的观察时间；它们构成区间，不伪造非子进程的精确wait退出码。
MPI launcher的wait、sampler自身的最终写入时间及父进程reap时间分别保存。采样
窗口结束时仍活着的rank，退出时刻明确未测。一次synthetic SIGTERM控制曾发现
“先给父转信号、再snapshot”可让后代在被记录前成为孤儿；该软件失败保留，后继
仅将handler改成登记，正常循环先snapshot再转发，正常exit7等原判据不变。

真实回归只运行已有`mpi_probe.c`一次：真实MPI_Init/Allreduce/Barrier及原有半秒
测试观察区，默认采样2s；没有给ns_fem新增sleep。单节点4共享核/8GiB、native900s、
controller600s、child180s。新独立SDK发布源码与compile receipt，直接用新launcher，
核真实4rank/每rank1core、transport、PID/startticks、batch sampler与step rank的
不同实际cgroup、最终True及全部exit/cleanup。它只授平台路径回归，不授PDE/性能
资格，也不替代父任务的独立数值回归。

初次probe编译软件预检拒绝了ambient HPCX mpicc：它生成的ELF同时解析OpenMPI40
与MPICH12。该build保留且未MPI/提交。新独立SDK仅使用实际PETSc配置的PCC和
已验MPICH launcher，MPI header及libmpi与原ns_fem解析的库内容核对；计算节点
再核同launcher/实际libmpi指纹。这个工具链纠正不修改任何旧数值APP或库。

实际一次共享P4回归23296599已COMPLETED/0:0，i02r2n05，外层1.86356s。真实
MPI_Init/四rankAllreduce(sum=6)与全部binding/transport通过；默认2s保持，四rank
各有两份真实exe样本，所有window最终True。sampler实际PID/PPID/startticks及
batch cgroup，与四rank的step_0 cgroup分别记录且保持同job。sampler正常退出0、
MPI launcher退出0，所有owned cleanup闭合。MPI窗口1.197367819s，后续条件join
1.5005ms；这些是行政/启动时间，不能当作数值求解性能。

每rank最后样本到首次/proc身份不存在的观察间隔约0.21s，保留全精度纳秒原值；
sampler自身finished与父reap时间另存。106原件/897002B与19个Git源文件独立
重验、原reader重新验证binding与全部最终window通过；同一reader仍拒绝原23296292
的全部九条False，没有放宽历史判据。源scope仅单节点Dawn平台路径，不授PDE或
性能资格，多节点Dawn/SZ路径仍未改变/未新验。首个混合MPI build和软件预检失败
保持独立原件，未自动重投。

紧凑证据：`experiments/ddconf/platforms/evidence/20261120/dawn-sampler-23296599-default2-success.json`。
部分SDK发布时须同时包含新增`local_sampler_owner.py`以及其现有
`runtime_probe_processes.py/runtime_probe_common.py`依赖；应整体采用新源码，不将
新launcher与旧rank/sampler文件混装，也不热改已冻结生产版本。
