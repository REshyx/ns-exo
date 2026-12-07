# PETSc 原生拓扑缓存工具

本工具独立于 `ns_fem`，不更改 FEM 或原 Exodus 文件。目标是避免每次从 Exodus
重建/插值大型 DMPlex 拓扑；是否节省大规模运行时间必须另测。BC nodal fields
仍从原 Exodus 读取并复制到各 rank，因此这部分时间和内存没有消失。

固定合同：DM 名 `ns_exo_topology`，PETSc HDF5 storage `3.0.0`，
`PETSC_VIEWER_HDF5_PETSC`，完整已插值拓扑、float64 坐标、全部命名 label，
不保存 named distribution。只用公开 PETSc API，不修改 PETSc。写入限定一个
rank，读取支持不同 rank 数；source/read 小 probe 验证 TET4。`depth` 是 PETSc
从拓扑重建的内置 label，probe 仍将它纳入比较。未能保留的 label/default value
会被独立 probe 拒收，而不是忽略。

## 构建

先 source 选定 PETSc/MPI 环境，再从干净源码构建独立工具：

```bash
source /home/share/nsls_chenrl/ns-exo-port-20261119/jobs/szcs-env.sh
"${BENCH_PYTHON:-python3}" experiments/ddconf/mesh_cache.py build \
  --output "$PWD/build/mesh-cache-unique"
```

同义入口为 `build-mesh-cache.sh --output ...`。通过选定 PETSc 的 `variables`
使用 `CXXLINKER/PETSC_CC_INCLUDES/PETSC_LIB`，保存 build log、源码/驱动哈希、
实际 `ldd` PETSc 库与配置身份。不会写 `ns_fem` 或 `build/ddconf-build.json`。
`--allow-dirty` 仅供开发；receipt 明确保留 dirty source。工具源码或 build 依赖
变更后应使用新构建目录，不能复用旧二进制 receipt。

## 转换与小型等价性准入

以下计算命令必须由一个已获分配的 controller 执行；脚本通过公共 `launch.sh`
启动 MPI，不提交调度作业。每个 `--output` 目录必须不存在。示例中 `$TOOL`
指 build 产物，`$MESH` 指小型带完整 Face Sets/BC 标签的 Exodus。

```bash
export UCX_TLS=sm,self   # 仅限已验证的 SZ 单节点配置
python3 experiments/ddconf/mesh_cache.py generate --driver "$TOOL" \
  --source "$MESH" --output "$NEW/gen" --platform szcs --timeout 180
python3 experiments/ddconf/mesh_cache.py probe --driver "$TOOL" \
  --input "$MESH" --format exodus --ranks 1 --output "$NEW/source" \
  --platform szcs --timeout 120
for p in 1 2 4; do
  python3 experiments/ddconf/mesh_cache.py probe --driver "$TOOL" \
    --input "$NEW/gen/topology.h5" --format hdf5 --ranks "$p" \
    --output "$NEW/read-$p" --platform szcs --timeout 120
done
python3 experiments/ddconf/mesh_cache.py admit \
  --generation "$NEW/gen/generation.json" --source-probe "$NEW/source/probe.json" \
  --read-probes "$NEW/read-1/probe.json" "$NEW/read-2/probe.json" "$NEW/read-4/probe.json" \
  --output "$NEW/admission.json"
```

`generate` 默认不导出全量 JSON/Vec/质量统计。先写独占创建的
`topology.unpublished.h5`，PETSc 关闭文件、source 前后哈希一致且 launcher
通过后，用同目录 hard-link 的原子“不覆盖”发布成 `topology.h5`。失败保留
未发布文件、进程日志和 launch evidence；generation receipt 不是准入证明。

probe 是显式小网格检查：默认最多 20000 cells，硬上限 100000，不得为 37M
转换打开它。它仅输出 owned 实体，按 depth 与排序后的物理顶点坐标规范化；
不比较 local/global point ID，不做舍入。不同的 owned 实体若完全同坐标键则
拒收，避免把重合但不相连的拓扑合并。比较全部实体/tet/顶点/命名 label、
label default、全部 exterior faces、Face Sets、物理面积和外向单位法向。
边界从全局 tet incidence 重建，不把 MPI 分区界面误作外边界。

每个 probe 生成 `probe.json`，原始逐 rank JSON 和实际 host/rank/binding/
PETSc/transport 证据在独立 `launch` 中。坐标、标签相同不代替 FEM 的 BC audit、
mesh/free-DOF 和冻结线性系统验证；这些由统一测试 allocation 继续完成。

## Receipt 与公共入口的字段合同

generation：`kind=ns_exo_mesh_cache_generation`，`passed` 只表示转换成功。
probe：`kind=ns_exo_mesh_cache_probe`，含 format、ranks、input 前后 fingerprint、
`physical` 指纹、逐 rank 原始 receipt 和 producer。

最终 admission：

```text
schema_version: 1
kind: ns_exo_mesh_cache_admission
scope: topology_coordinates_labels_equivalence
passed: true/false
dm_name: ns_exo_topology
storage_version: 3.0.0
distribution_name: null
source_exodus, cache: {path, sha256, bytes}
checks:
  source_unchanged, cache_unchanged,
  physical_topology_coordinates_labels_equal,
  expected_reader_ranks_complete, producer_and_runtime_match
producer:
  source_commit, probe_binary_sha256, actual_libpetsc, build_receipt
verification:
  reader_ranks: [1,2,4]
  generation_receipt: {path,sha256,bytes}
  probe_receipts: [{path,sha256,bytes,ranks,format,passed}, ...] # 1 source + 3 reads
  physical: {sha256,fingerprints,counts,labels,face_sets,...}
```

`actual_libpetsc` 是从实际 launcher 对 snapshot executable 的 `ldd` 解析的
fingerprint，含 `exists/path/resolved_path/sha256/bytes/source=ldd`。
source/cache 路径可因 freeze 复制而变化，内容身份必须一致。case 同时引用
cache、`bc_source_mesh` 和 admission；入口应把三个文件纳入 closure，缺失、
failed、错误 kind 或 source/cache 哈希不一致一律拒收。共享原始 proof 路径
另保留 receipt 哈希；仅一个手填 `checks=true` 不足以替代完整 proof。

本工具初版尚无 37M 转换成功、跨节点缓存扩展或成本改善的测量结论。先完成
一次小型 1-rank 写、1/2/4-rank 读和 FEM 双输入回归，再决定大型转换预算。

## 可选流式生产路径

原 JSON toy probe 与其上限不变。新 `--stream` 路径不在 rank0 汇聚几何，也
不建立全网格 `map<point,string>`：按 point SF 排除 ghosts，逐 owned 实体
导出全部坐标键、实际 simplicial cones 验证、cell-face/opposite 关系，以及
全部 output label 成员。固定记录合同见 `mesh_stream_format.hxx`：E=104B、
I=128B、L=120B；坐标保留完整 binary64，只规范 signed zero，不作舍入。
每个 owned tet 用 PETSc FEM 几何接口检验有限且严格正的 detJ。labels/default
和 UTF8 顺序 registry 完整保留，depth/celltype 不作压缩或特殊豁免。

```bash
python3 experiments/ddconf/mesh_cache.py generate --stream \
  --driver "$TOOL" --source "$MESH" --output "$NEW/gen" \
  --scratch "$NEW/absolute-fresh-source-scratch" --stream-max-bytes 1073741824 \
  --stream-buffer-bytes 65536 --platform szcs --timeout 300
python3 experiments/ddconf/mesh_cache.py probe --stream \
  --driver "$TOOL" --input "$NEW/gen/topology.h5" --format hdf5 --ranks 4 \
  --output "$NEW/read4" --scratch "$NEW/absolute-fresh-reader-scratch" \
  --stream-max-bytes 1073741824 --stream-buffer-bytes 65536 \
  --platform szcs --timeout 300
```

示例 cap 只用于小网格，不是 37M 的资源预算。scratch 必须是绝对且未存在的
目录；binary cap 是**每 rank 的 E+I+L 合计硬上限**，没有无限默认值。默认
全局 cap 是 rank 数乘 per-rank cap；`--stream-total-max-bytes` 可另设更小的
全局硬界（例如 P256 的 per-rank 8GiB、全局 1TiB）。写任何 bulk binary 前先
统计实际 owned 实体/label 数量，以 MPI_Allreduce 精确检验总字节预算；这些
计数只用于资源预检，绝不代替后续完整记录比较。写完再次核实际字节数。
默认
每文件 8MiB buffer（允许 4KiB–64MiB）；只有无序 SF 才额外复制索引，最多
一个 buffer。`--stream-label-index-bytes` 默认 512MiB，约束单个 PETSc label
value/stratum index 的潜在物化，先查 size 再请求 IS。这些界限不包含已有的
DMPlex 拓扑/坐标存储，不使 PETSc 变成 out-of-core reader。

generate 只进行一次 Exodus→已插值 DMPlex：开启全部 label output 后，先
产出 `prewrite-stream.json`（phase=prewrite），再写 HDF5；generation.json
以 `prewrite_stream` fingerprint 引用该证据。流式 reader 仅接受 HDF5，生成
`stream.json`（phase=reader），不再借一次额外 source DMPlex import 作 oracle。
每 rank 的 E/I/L.bin、registry、manifest 位于 scratch 的 rank-* 目录，元数据
保存 byte/count/width、阶段 walltime、geometry 检查数、峰值 RSS 和实际
launch/PETSc/producer 身份。HDF5 reader 为 direct-layer load、无显式再分区、
overlap 0；该 reader proof 不冒充 solver 的 ParMETIS/overlap 配置。

流文件 SHA256 在实际写出时增量计算，wrapper 不为计算 hash 再完整读几十 GB；
它复核 metadata、实际尺寸和配置 cap。生产 stream 的 passed 只代表完整产出，
**不是等价性准入**。独立 raw Exodus oracle 和外排序工具必须重新读取/校验
所有 payload SHA，并按完整记录逐字节归并比较（包括重复、成员关系及 incidence）。
哈希或仅计数相同都不能代替此步骤。schema2 admission 由独立外排序路径生成，
原 schema1 `admit` 不接受 stream.json 代替 toy probe。

纯 C++ 无 MPI fixture：

```bash
g++ -std=c++17 -O2 verify/check-mesh-stream-producer.cxx -o "$NEW/check-stream"
"$NEW/check-stream"
```

它检查 SHA 标准向量、任意切块、canonical LE 完整记录、signed zero 和 padding。
计算节点端的实际 prewrite/readback/外归并仍需统一 allocation 验证；流式模式
不会自动提交任务、扩大旧 probe 上限或修改 PETSc 库/frozen solver。

## 显式 indexed Exodus 备用入口

`generate --exodus-reader indexed` 是独立待验证的公开 API reader；默认仍为
`native`，任何 indexed 错误都失败保留，绝不自动换回 native。其身份同时写入
generation、prewrite group、execution 和实际 driver receipt；build 的 source
closure 包括 `mesh_cache_exodus_indexed.hxx`。HDF5 reader 固定记为 `petsc_hdf5`。

它严格限于 3D、native 支持名称 `TETRA`/`TET4`、每 cell 四个顶点的网格。
按 Exodus 原 block 顺序读 connectivity，并调用同一个公开 `DMPlexInvertCell`；
公开 `DMPlexBuildFromCellList`/`DMPlexInterpolate` 产生 DAG，坐标仍完整 binary64。
Cell Sets、Vertex Sets、Face Sets 及 SideSet 自定义名称复制 pinned native 的语义。
每个 SideSet 同时取得原始顶点列表和所属 element，只在该 tet 的四个真实 cone
faces 中逐一核对完整顶点集合，必须恰有一个匹配；不使用全局逐面 FullJoin。
cell/vertex 编号若被公开 interpolation 改变，也直接拒绝，不能猜测映射。

```bash
python3 experiments/ddconf/mesh_cache.py generate --stream --exodus-reader indexed \
  --driver "$TOOL" --source "$MESH" --output "$NEW/indexed-gen" \
  --scratch "$NEW/indexed-scratch" --stream-max-bytes 1073741824 \
  --indexed-max-work-bytes 1073741824 --indexed-chunk-entries 65536 \
  --platform szcs --timeout 300
```

工作数组 cap 默认 1GiB，不包含 PETSc DM 存储。connectivity 完成 cell-list
复制后、interpolate 前释放；coords 完成 PETSc 复制后释放；一次只保留一个
SideSet 的 node counts、完整 nodes、element IDs，并在分配前核 cap。37M TET4
的 cell-list 约 0.60GB，7.18M 顶点 coords 约 0.17GB，二者不同时保留。读 block、
建 cell-list、interpolate、coords、局部 side lookup 分阶段输出累计时间和 HWM。
这只绕过 native `plexexodusii2.c:1893` 的逐面 FullJoin；serial interpolation、
全标签 stream、HDF5 写和原始 BC 字段读取仍有成本，尚无大型加速结论。

采用该 backend 前，必须用同一个原始 Exodus 做独立 raw oracle、native prewrite、
indexed prewrite 与 indexed cache P=1/2/4 reader 的完整 E/I/L 外排序逐字节相等
验证，再做原始 BC、mesh/free-DOF、冻结 J/RHS 与原容差真残差回归。缺 label、
错 SideSet facet、坐标改动、重复 owned 实体和错误 filehash 仍须拒收。只生成
HDF5、只通过计数或 hash、只读回一个 rank，都不足以通过这些门槛。

## 可选 builtin label key 复用

`--stream-builtin-key-reuse` 默认关闭，且只允许与 `--stream` 同用。它不省略
任何 label/坐标字节：先逐 owned point 检查实际 `DMLabelGetValue` 和显式
`DMLabelStratumHasPoint`，depth 与 simplex key 的 depth 一致、celltype 与实际
POINT/SEGMENT/TRIANGLE/TET 类型一致；再遍历两者的所有真实 strata，分别要求
owned membership 总数恰好为 owned E 数。逐点完整覆盖加上这个相等关系，证明
没有额外或重复 membership 可被吞掉，空 rank 也必须满足计数零。registry 使用
真实 default values，不重写它们。任何检查失败都拒收，不能自动回 baseline。

输出 E 时，复用已取得的完整物理 key 写出 depth/celltype 两个真实值的 L；其余
named labels 仍逐 stratum 使用原路径。L 的原始写入顺序会改变，故比较的是外排
后的完整记录字节，不要求未排序文件 SHA 相同。预检仍读取全部实际 label 索引，
并没有把它们换成推导的计数。proof 和是否启用记入实际 rank manifest、driver、
group 与 generation；E 阶段计时现在包含这 2E 个 L 的写出，应比较完整 stream
时间，不能单凭剩余 label 阶段变短声称收益。

该选项需要同一个 immutable binary 的 indexed baseline/reuse 两组及 native
参考的完整 E/I/L 外归并相等，并通过后续 FEM 验收。编译成功本身不证明优化
正确或更快，大型收益必须另外测量。

## 可选 SHA256 实现与 provider 身份

新 build 入口可显式选 `--sha256-backend openssl-evp`；默认仍为 `portable`。
这只是哈希实现选择，不改变 E/I/L bytes、物理比较、拓扑或 PDE。OpenSSL EVP
是编译期选项，宏为 `DDCONF_SHA256_OPENSSL=1`，并链接 `-lcrypto -ldl`；没有
OpenSSL headers/library 时直接 build failed，不能偷偷回退。

```bash
python3 experiments/ddconf/mesh_cache.py build --output "$NEW/build" \
  --sha256-backend openssl-evp
```

build 保存实际 compiler `-MD` 的 OpenSSL header fingerprints、ldd 解析的
libcrypto 路径/realpath/SHA/bytes 和 provider version。运行中由实际子进程通过
`dlsym`/`dladdr` 找到 loaded provider，并对这个小库文件取 SHA；每进程只做一次，
不把配置 prefix 当加载证据。wrapper 要求每个实际 rank 的 backend、version
和 provider SHA/bytes 都与 build 匹配；不匹配或缺失即失败。portable 不声称
使用 EVP provider。旧 B007 继续使用自己的 immutable wrapper/build receipt；
新 wrapper 拒绝把缺这些新字段的旧 driver 伪装成新 backend。

`verify/check-sha256-backends.cxx` 保留 empty/abc/million-a FIPS、padding 边界、
跨块更新、deep copy、自赋值、move 和 non-destructive final 后继续 update 的
回归；分别编译 portable 和 EVP 两份。actual provider 的 runtime JSON 也必须
与 build 的 ldd identity 相符。它是无 mesh、无 MPI 调用的 bounded 测试。
独立 validator 可先使用 EVP；production cache producer 是否切换由新的完整
bytes gate 和 cohort 决定，不能热改 B007 或正在运行的 preparation。
