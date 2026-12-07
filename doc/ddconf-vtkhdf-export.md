# VTKHDF 时间序列导出（ns-exo）

把每一步写出的 PETSc checkpoint（只有解向量、没有网格）合成**一个** VTKHDF 时间序列：
网格只存一份，每步只追加 `PointData`。两条路径，求解器内置导出为主，串行转换器为回退。

## 一、求解器内置导出（主路径）

```bash
srun ... ns_fem <常规参数> -checkpoint_dir <ckpt 目录> -vtkhdf_file <out.vtkhdf>
```

- 一次运行把 `-checkpoint_dir` 下所有 `ckpt_*.bin` 按步号排序导出，写完即返回，不进入时间推进；
  导出本身是 MPI 并行的，网格与每帧数据都按 checkpoint 的分布式布局拼接。
- 每帧取数前对该 checkpoint 做一次 `DMGlobalToLocal` + `DMPlexInsertBoundaryValues`
  （时间取该步 `.json` 里的 `time`）：checkpoint 里没有 Dirichlet 值，不插入这一步，
  导出的就是"没有入口型面、没有壁面零值"的裸解向量。
- 实测代价（全身 Fine、1024 进程 / 11 节点、96 核/节点）：480 帧 84.57 GB，导出本身约
  15 分钟（作业 39310872 的 04:54–05:15 含两帧自检，整车 21 分 37 秒）。

## 二、文件结构（VTKHDF 2.0）

```
/VTKHDF                        Type=UnstructuredGrid, Version=[2,0]
  NumberOfPoints               int64[NSteps]      每步一项，常量
  NumberOfCells                int64[NSteps]
  NumberOfConnectivityIds      int64[NSteps]
  Points                       float32[Nv][3]     只写一次
  Connectivity                 int32[4*Nc]
  Offsets                      int32[Nc+1]        必须与 Connectivity 同型
  Types                        uint8[Nc] = 10 (VTK_TETRA)
  PointData/velocity           float32[NSteps*Nv][3]
  PointData/pressure           float32[NSteps*Nv]
  Steps/                       NSteps 属性（int64，长度 1 的 dataspace）+ Values float64[NSteps]
    PointDataOffsets/velocity  int64[NSteps]
    PointDataOffsets/pressure  int64[NSteps]
    PointOffsets               int64[NSteps] = 0
    CellOffsets                int64[NSteps] = 0
    ConnectivityIdOffsets      int64[NSteps] = 0
    PartOffsets                int64[NSteps] = 0
```

需要 ParaView ≥ 5.12；本机 ParaView 6.0.1 在 12-03 用 pvpython 验证过 30 帧文件
（`POINTS 10834774 CELLS 49346093`）。

## 三、2026-12-05 的格式修复（提交 `1f1ff1d`）

12-03 的文件是"点能读、单元读不出"的状态，ParaView 6.0.1 报：

```
ERROR: vtkCellArray: Offsets and Connectivity arrays must have the same type.
```

原因与修复：

| 项 | 修复前 | 修复后 |
|---|---|---|
| `Offsets` | int64（与 int32 的 `Connectivity` 不同型） | int32，超 2^31 时整表退 int64 |
| `NumberOfPoints/Cells/ConnectivityIds` | 缺失 | 每步一项的 int64 数组 |
| `Steps/{Point,Cell,ConnectivityId,Part}Offsets` | 只有 `PointDataOffsets` | 四个零偏移数组补齐 |
| `PointData/pressure` | 用 `(nv,1)` 二维选择写一维数据 | 一维 `(nv,)` 选择 |
| `Version` | `[1,0]` | `[2,0]` |
| 每帧速度 | 裸解向量（无边界值） | 先插 Dirichlet 再取数 |

⚠️ **现存产物是修复前的**：T6 上
`runs/rcr-3cyc-20261204/vtkhdf6/wholebody-6cycle.vtkhdf`（84,574,754,197 B，
2026-12-05 05:14 生成）实测为 `Version [1,0]`、`Offsets int64(49,346,094)`、无
`NumberOf*` 数组，即上表"修复前"那一列。要进报告/进 ParaView，必须用当前二进制
重导一次（同样的 checkpoint 目录，约 20 分钟），文件名建议加 `-v2`。

## 四、串行回退（`tools/ckpt2vtkhdf_serial.py`）

不需要 MPI，只读 checkpoint 与布局 dump：

```bash
python tools/ckpt2vtkhdf_serial.py -layout <layout 目录> -ckpt <ckpt 目录> -o out.vtkhdf
```

- 布局由求解器 `-dump_layout <dir>` 生成：`rank_NNNN.vert.bin`（全局点号 + 坐标）、
  `rank_NNNN.cell.bin`（四个点号打包成 int64）、`meta.txt`。
- 每帧的入口值优先读 `ckpt_NNNNNN.json` 的 `inlet` sidecar；没有 sidecar 才退回
  `tools/inlet_profile_wholebody.npz`（80 相位型面表，0.04% 流量误差）。
- 这条路径的分辨率受 checkpoint 决定，不重算 PDE；它的定位是"没有 1024 进程时也能出序列"。

## 五、入口 sidecar（提交 `881ffc8`）

checkpoint 只有解向量，入口 Dirichlet 型面无法从它恢复。现在每个 checkpoint 额外把
该步求解器实际插入的入口顶点值写进 `ckpt_NNNNNN.json`：

```json
{"step": 534, "time": 5.34, "fine_layout": "c8bd...", "inlet": "<base64>"}
```

blob 结构：

```
int32 nranks | int32 count[nranks] | per rank: count * (pid, vx, vy, vz) doubles
```

体积约 35 KB/步（582 个入口顶点 × 32 B ≈ 21 KB 原始，base64 后 34.6 KB），720 步约 25 MB。
数值验证（用 step 520 的 dump 真值写成同样格式再跑转换器）：

```
inlet: max|serial - dump| = 2.27e-07      （用型面表时是 0.686）
非入口顶点差 >1e-6 的：5,838 个（float32 量级）
```

## 六、实现位置

| 文件 | 作用 |
|---|---|
| `src/fem/vtkhdf_export.h` | 内置导出：`VtkhdfOpen/WriteSlab/Close/ExportCheckpoints` |
| `src/fem/dump_layout.h` | 只保留 `DumpMeshLayout`（串行回退的输入） |
| `tools/ckpt2vtkhdf_serial.py` | 串行回退转换器（读 sidecar，缺省用 npz 型面表） |
| `tools/inlet_profile_wholebody.npz` | 80 相位入口型面表（回退用） |
| `tools/ckpt2vtkhdf.cxx` | **已删除**（12-05，见提交 `db78e18`） |

`-dump_values` / `-dump_list` 与 `DumpStepValues` / `DumpListCheckpoints` / `DumpLoadList`
随 C++ 转换器一并退役，`-vtkhdf_file` 是唯一的内置导出入口。
