# SZCS 大网格分阶段控制草案

本稿只给出待资源复核后提交的命令与门槛，不提交作业，也不修改 v9、B61、A37 或 C5。适用冻结程序为 `campaigns/ddconf-large-stream-v9-20261120/ns-exo`（551559f），工具为 C5 门槛验证过的 B61 EVP/A37 EVP。预算全部显式传入，不能从小 Y30 的启动时间推算 37M 完成时间。

## 已证明与仍需证明的范围

小 Y30 exact-layout 作业 2183444、2183445 已分别在 1×128、2×128 上完成真实 HDF5 load→owned E/I/L→外排序→与独立 raw/prewrite 全字节比较。两次均为 `drun-pmix`、`UCX_TLS=tcp,sm,self`、每 rank 单核，实际各节点 128 个互异核心，controller leader 实际 affinity 池含 128 核；未扩大 affinity。联合 metadata-only comparison 又对预先已有的两份 reader 输出进行 60,699,552 B 比较，最终 admission 的 expected/actual reader ranks 均为 `[128,256]`。隔离小 project 的公共入口实际接受 P128/P256，拒绝无 proof 的 P512。原生终态和 compact 位于 `experiments/ddconf/evidence/20261120/small-cache-*`。

这些证据只证明当前工具、精确 layout、传输配置和小输入的正确性。它们不替代 37M 的 reader proof、主程序 mesh/BC/DOF、矩阵、局部分解、粗空间或 PDE 门槛。主网格实际 free DOF 仍须由新的 `BENCH ready` 测得；输入推算值不能改标为实测。

## 固定资源与运行身份

| P | 节点 | 每节点 rank | 每 rank core | 每 rank 内存 | 每节点请求内存 |
|---|---:|---:|---:|---:|---:|
| 128 | 1 | 128 | 1 | 3072 MiB | 393216 MiB |
| 256 | 2 | 128 | 1 | 3072 MiB | 393216 MiB |

两种 P 都使用 exclusive、`q_hpcapp`、`UCX_TLS=tcp,sm,self`。393216 小于保守 ordinary-memory ceiling 450000 MiB，差额 56784 MiB 仅为请求层面的余量，不证明任一阶段能装入内存。reader 的 `--requested-memory-mib 393216` 是 leader 节点快照门槛；现 controller 不能把它说成所有节点的内存证明。cache reader 的每 rank manifest 记录 stream 结束时 HWM，driver report 另记录 DM 销毁前的 complete HWM；主求解程序现有记录则是 MPI stage 的 max/sum HWM，不能替换为逐 rank 最终或逐节点快照。结合实际已有的 leader snapshot、MPI stage max/sum、reader rank manifests 与 native scheduler totalMaxMem/exit reason 评审风险；没有采集的范围明确标为未知。

同一个 P 内的方法计时按实际 process manager、逐 rank transport environment、host-count/ranks-per-host 形状分组。跨 P 的强扩展比较将 P/layout 明确列为计划自变量，其余身份固定；两个 P 的 runtime identity hash 本来就不同，不能声称通过了“相同 layout”验收。P128 也显式配置 TCP/SM/self；旧 `sm,self` only 数据单列。这里记录的是实际环境配置，不声称每个消息都走 TCP。`CCS_ALLOC_FILE`、allocation-entry、launcher initial affinity、逐 rank 单核/分配 cgroup、实际 PETSc/libcrypto 和 build/source/input 前后身份均应保留。不得凭申请的 P 或 replica 数替代实际分布。

## Reader：沿用公共 campaign controller

以下是在登录节点准备控制脚本所用的固定路径；生成目录必须 fresh，不能重用失败尝试。`PREPARED` 只有 v9 prepare 全部成功并写出后才可用。它位于 campaign 外层，而缓存位于 APP/runs 内。

```bash
BASE=/home/share/nsls_chenrl/ns-exo-port-20261119
APP=$BASE/campaigns/ddconf-large-stream-v9-20261120/ns-exo
CAMPAIGN=${APP%/ns-exo}
PY=/usr/bin/python3.9
A=$BASE/ddconf-stream-validator-perf-dev-20261120/ns-exo
B=$BASE/ddconf-cache-evp-path-dev-20261120/ns-exo
PREPARED=$CAMPAIGN/stream-proof/prepare-001/prepared.json
P128OUT=$APP/runs/ddconf/stream-proof/fine1-reader-p128-tcp-001
P256OUT=$APP/runs/ddconf/stream-proof/fine1-reader-p256-tcp-001
CONTROLS=$APP/runs/ddconf/controls/large-v9-tcp-001
# 预算由真实大 prepare 及 scratch 余量审查后填写；未填写就停止。
: "${READER_TOTAL_SECONDS:?}" "${READER_SECONDS:?}" "${SORT_SECONDS:?}"
: "${COMPARISON_SECONDS:?}" "${READER_ALLOCATION_SECONDS:?}"
test "$READER_ALLOCATION_SECONDS" -ge "$((READER_TOTAL_SECONDS+60))"
```

每次 reader 作业的内层 argv 如下，外层使用后文 `submit.py` 的相同资源参数。reader 与主求解 wrapper 都先 source `szcs-env.sh`，锁定该 PETSc 路径后 source `"$APP/dawn-env.sh"`，显式设置 `BENCH_PYTHON=/usr/bin/python3.9` 和单线程变量，unset 两个 PETSc 隐式 options 环境变量，最后显式 `export UCX_TLS=tcp,sm,self`。公共 Python 入口自身的前置依赖采集先于 launcher，不能只依赖 launch.sh 再 source。P256 必须在 P128 完成后加入 `--previous-reader "$P128OUT/reader-sorted/sorted.json"`，因此生成最终 `[128,256]` admission；不要为新增 P256 再跑 raw 或转换。`--allocation-receipt` 指向本次独立 submission 的实际 receipt。

```bash
# P=128, OUT=$P128OUT；之后 P=256, OUT=$P256OUT，额外带 previous-reader。
"$PY" "$APP/experiments/ddconf/mesh_stream_campaign.py" reader \
  --prepared "$PREPARED" --output "$OUT" \
  --oracle-script "$A/experiments/ddconf/mesh_stream.py" \
  --oracle-driver "$A/build/validator-evp-o2-001/mesh_stream_tool" \
  --cache-script "$B/experiments/ddconf/mesh_cache.py" \
  --cache-driver "$B/build/cache-evp-002/mesh_cache" \
  --scratch-root "$CAMPAIGN" --disk-limit-bytes 1099511627776 \
  --reader-rank-max-bytes 8589934592 --buffer-mib 256 \
  --ranks "$P" --requested-memory-mib 393216 \
  --total-seconds "$READER_TOTAL_SECONDS" --reader-seconds "$READER_SECONDS" \
  --sort-seconds "$SORT_SECONDS" --comparison-seconds "$COMPARISON_SECONDS" \
  --allocation-receipt "$SUBMISSION/submission.json" --run
```

8 GiB/rank 是 reader 二进制落盘上限，不是内存申请；全 campaign 1 TiB 是监控预算，不是文件系统硬配额。检查 retained raw/prewrite/sorted/HDF5、P128/P256 两套 reader 和所有中间 merge 文件后，才能决定剩余 scratch 是否足够。既有 proof 不删除、不原地改写；失败保留。sort 当前为一个 worker，不因分配 128/256 核而声称多线程加速。

大 reader 的 native 成功、所有 rank 记录完整、正几何、无 ghost 重复、全部 E/I/L 相等、独立 raw 身份、源/cache 前后不变、producer/current library/child 身份、最终精确 reader 集合全部通过后，才生成下面的求解 manifest。P-specific reader proof 仍不等于主程序 mesh 或 PDE 准入。

## 生成求解 manifest：保留 controlled 物理配置

只在新 ignored controls 目录保存 manifest；不改冻结的 manifest-large-v4.json。使用已有公共 `cache_case.py` 从 `fine1-red1` 新增 `fine1-red1-cache`，同时保存原 case 和 provenance receipt。它会通过公共准入验证、哈希真实 source/cache/输入及 proof 闭包；这是实际数据扫描成本，不能声称只读 metadata 或文件大小。正式 `run.py` 还会再次验证输入及前后身份。

```bash
export APP PREPARED CONTROLS P256OUT
"$PY" - "$PREPARED" "$P256OUT/admission.json" <<'PY'
import json,sys
prepared,admission=[json.load(open(p)) for p in sys.argv[1:]]
assert prepared['passed'] is True and admission['passed'] is True
assert admission['schema_version']==2
assert admission['verification']['expected_reader_ranks']==[128,256]
assert admission['verification']['reader_ranks']==[128,256]
for key in ['cache','source_exodus']:
    assert all(prepared[key][x]==admission[key][x] for x in ['bytes','sha256'])
PY
mkdir -p "${CONTROLS%/*}"
mkdir "$CONTROLS"
MANIFEST=$CONTROLS/manifest-cache.json
"$PY" "$APP/experiments/ddconf/cache_case.py" --root "$APP" \
  --base-manifest experiments/ddconf/manifest-large-v4.json \
  --case fine1-red1 --new-case fine1-red1-cache \
  --admission "$P256OUT/admission.json" --output "$MANIFEST"
```

这保留原 boundary/波形/Windkessel 参数、图、粗网格、单位、profile controlled、P1-P1、ParMETIS/overlap、物理参数、右预条件、GMRES restart/maxit、ILU 和原残差门槛。HDF5 只替换 topology 输入，BC source 仍为原始 Exodus；原有全节点 BC 数据复制成本未被消除。

## Mesh、linear、transient：每个方法独立公共 run.py 作业

所有阶段使用公共 `run.py`；不使用 E5 campaign 的串行 batch，不修改其 phase 限制。一个 job 内只有一个方法和一个阶段。下面的函数**只写 fresh 控制脚本与 submit 命令，并生成原生 dry-run 预览**，不提交调度。审查完成后执行单个 `*-submit-command.json` 中的 argv，仍由公共 `submit.py` 生成正式 native receipt。参数 ID 应全新，timeout 是此次审定的秒数。

```bash
export BASE APP PY CONTROLS MANIFEST
make_solver_control() {
  # ID P PHASE METHOD CHILD_SECONDS ALLOCATION_SECONDS
  "$PY" - "$@" <<'PY'
import json,os,re,shlex,subprocess,sys
from pathlib import Path
ident,p,phase,method,child,outer=sys.argv[1:]
p,child,outer=map(int,[p,child,outer])
assert p in [128,256] and child>0 and outer>=child+120
assert phase in ['mesh','linear','transient'] and method in ['ras','hand','centerline']
assert phase!='mesh' or method=='ras'
assert re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,100}',ident)
app=Path(os.environ['APP']); controls=Path(os.environ['CONTROLS'])
script=controls/(ident+'.sh'); submission=app/'runs/ddconf/submissions'/ident
assert not script.exists() and not submission.exists()
command=[os.environ['PY'],str(app/'experiments/ddconf/run.py'),'--root',str(app),
         '--manifest',os.environ['MANIFEST'],'run','--experiment','E5','--case','fine1-red1-cache',
         '--method',method,'--phase',phase,'--composition','multiplicative','--profile','controlled',
         '--platform','szcs','--ranks',str(p),'--threads','1','--campaign','large-v9-tcp-001',
         '--run-id',ident,'--role','formal','--timeout',str(child)]
if phase=='transient': command+=['--','-ts_max_steps','3']
text='#!/usr/bin/env bash\nset -euo pipefail\n. '+shlex.quote(os.environ['BASE']+'/jobs/szcs-env.sh')
text+='\nexport NS_EXO_PETSC_DIR="$PETSC_DIR" NS_EXO_PETSC_ARCH="${PETSC_ARCH:-}"\n. '+shlex.quote(str(app/'dawn-env.sh'))
text+='\nexport BENCH_PYTHON='+shlex.quote(os.environ['PY'])
text+='\nexport OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1'
text+='\nunset PETSC_OPTIONS PETSC_OPTIONS_YAML\nexport UCX_TLS=tcp,sm,self\nexec '+shlex.join(command)+'\n'
with script.open('x') as f: f.write(text)
script.chmod(0o750)
submit=[os.environ['PY'],str(app/'experiments/ddconf/platforms/submit.py'),'--platform','szcs',
        '--ranks',str(p),'--nodes',str(p//128),'--ranks-per-node','128','--cores-per-rank','1',
        '--memory-mb-per-rank','3072','--node-memory-mb','450000','--cores-per-node','592',
        '--timeout-seconds',str(outer),'--queue','q_hpcapp','--exclusive','--project',str(app),
        '--platform-env',os.environ['BASE']+'/jobs/szcs-env.sh','--submission-dir',str(submission),
        '--name',ident]
actual=submit+['--','bash',str(script)]
with (controls/(ident+'-submit-command.json')).open('x') as f:
    json.dump(actual,f,indent=2);f.write('\n')
with (controls/(ident+'-submit-preview.json')).open('x') as f:
    subprocess.run(submit+['--dry-run','--','bash',str(script)],stdout=f,check=True)
print(script)
PY
}
# 实测大 mesh 后才填入下一阶段预算；这里没有预设完成预测。
# make_solver_control mesh-p128-001 128 mesh ras "$MESH_CHILD" "$MESH_OUTER"
# make_solver_control mesh-p256-001 256 mesh ras "$MESH_CHILD" "$MESH_OUTER"
# make_solver_control linear-p128-ras-001 128 linear ras "$LINEAR_CHILD" "$LINEAR_OUTER"
# make_solver_control linear-p128-hand-001 128 linear hand "$LINEAR_CHILD" "$LINEAR_OUTER"
# make_solver_control linear-p128-cl-001 128 linear centerline "$LINEAR_CHILD" "$LINEAR_OUTER"
# P256 各方法使用相同配置的独立新 ID；transient 同理。
```

这几个代码块需要在同一 shell 中使用；manifest 生成后 `export MANIFEST`。allocation 比 child 至少多 120 秒只是模板的最低检查，输入哈希、snapshot 与 launcher 启动的实际耗时仍须另留足预算；它不是必定充足的余量。只在门槛通过且预算已批准时逐个提交：

```bash
# 先 review 指定 ID 的 script、submit-preview 和 submit-command，再执行：
"$PY" - "$CONTROLS/$ID-submit-command.json" <<'PY'
import json,subprocess,sys
subprocess.run(json.load(open(sys.argv[1])),check=True)
PY
```

执行前后的次序与验收：

1. 实际 P128 reader 通过后，可先使用原 `[128]` admission 的独立新 manifest 完成 RAS `phase=mesh` 容量门槛，同时独立排程 P256 reader；不必等待联合证书。P256 构造使用其已证明的证书。要求 public `result.json` 正式 passed、实际 P/layout/TLS 正确，取得实际 DOF、BC 覆盖、主程序 mesh/space/ready 时间和现有 MPI stage max/sum HWM；逐 rank 最终 HWM、逐节点 snapshot 若未采集须明确未知。早期 mesh 保留旧证书、manifest 与容量审计，不与最终求解 cohort 合并；见 `ddconf-large-audit-execution-contract.md`。仅 reader 的 partition/overlap 不冒充主求解器 ParMETIS/overlap=1。
2. 两个主 mesh 门槛及内存余量评审完成，最终两 P 求解统一使用新 `[128,256]` admission 和同一最终 manifest，再对每 P 分别提交 RAS、hand、centerline 的独立 `phase=linear`。各方法即使失败也保留；RAS DIVERGED_ITS 不作为停止另一粗空间方法的规则。任何 profile/ILU/容差改动都需新命名整组，不原地修补失败组。
3. 每个方法自己的 linear 通过，再考虑其独立三步 `phase=transient`。只有 `-ts_max_steps 3` 覆盖原 profile 的 1 步；不改 dt/物理/残差，不加 `ts_max_time` 或放宽 SNES/TS 限制。现公共入口 endpoint 检查并不独自保证完整三步实验协议，还须独立审计 **accepted=3、rejected=0、最终时间=0.003**（仅允许 `abs(time-0.003)≤1e-12` 的浮点表示误差）、正常 TS reason、原 SNES 容差/失败限制下每次正常验收、所有 KSP 真残差满足各自原 target、时间/解有限。不能用 accepted≥3 或“提前达到另设 max_time”替代该协议。未获准或前置失败的尝试记为未运行，不能标成数值失败。
4. 每次核 native djob 终态与 elapsed/exit cause，输入/源码/二进制/实际加载库前后身份、完整 rank/runtime evidence、public 数值/运行验收；coarse projection/snapped/unresolved 数和距离必须单列，剩余本地投影和未精确修复的支撑不能改报 exact，也不据此断言全局粗域外。

## 成本口径与失败定位

分别列 offline raw/转换/全字节准入、每 P reader 校验、主程序 BC/import/分布/建空间、矩阵装配、transfer/RAP、coarse setup、PC setup、完整 KSPSolve、TS accepted steps 与端到端墙钟。完整 KSPSolve 已含实际发生的 PC setup 时，不能再把 setup 加一次；详细阶段若重叠，直接标注，不拼成虚假总成本。相同缓存被多个方法使用时，offline 成本同时报告一次性绝对成本与明确次数的摊销成本。旧 Exodus timeout 可说明瓶颈，不能当成功基线计算加速比。

按最后完整阶段定位失败：reader之前的 metadata/guard、HDF5 load、emit、sort/merge、exact comparison、BC source、DMPlex distribute/overlap、space/section、assembly、ILU/factor、coarse support/transfer、KSP、TS 分开记录。调度超时、transport abort、OOM/cgroup kill 与真残差失败分开。新 Y30 P128/P256 不证明 37M 的载入/内存/收敛，也不证明 P256 大 payload 已自动通过。tiny 的 load/sort 总时间不用于预测大任务预算或扩展性。

当前 RAS 与乘性粗空间的 local apply 次数不同；方法比较是既定算法策略的比较，不能解释为只改变粗空间的因果消融。两个 P 的数据即使均通过，也先作为两点观察；方法相同、source/build/input/profile 和实际 runtime 身份符合预定规则后，才能计算对应的扩展指标，失败项不给 speedup。

本稿修订验证：五个 bash block 已作语法检查；三个嵌入 Python block 可编译。另在独立小 Y30 metadata project 中实际调用公共 `cache_case.py` 新建 cache case/provenance，再经公共 `solver_argv` 验证 P128/P256 的 2 个 mesh、6 个 linear、6 个 transient 组合，包括 hand 的真实 coarse input 与 wrap 参数、centerline 的 graph input；原 profile/methods 保持一致。此验证没有新 MPI、调度或 PDE 执行。
