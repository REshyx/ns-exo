# 已封存患者入口与出口流量对照

`experiments/ddconf/numerics/patient_mass_balance.py`只生成派生对照，既不运行求解器，
也不重新授予 PDE、性能或质量守恒资格。输入是原入口积分作业的闭合归档、
`large_outlet_trajectories.py`生成并已核验的56出口轨迹，以及各轨迹的原始严格终态和归档索引。
原始作业、收据、surface、日志和先前失败都不修改；结果由正式发布者另行审阅。

## 调用和输入映射

入口原件和各次求解必须使用相同的物理网格、边界文件、波形和出口参数。两份拓扑缓存可以存放在各自构建目录中。程序对这两份 HDF5 文件逐一核对记录中的字节数和 SHA-256，并在输出中保存两条原始路径。其余物理输入按相同的相对路径逐一核对内容。

```text
python -B experiments/ddconf/numerics/patient_mass_balance.py --config INPUTS.json --output FRESH.json --points-output FRESH-points.jsonl.gz
```

两个输出都必须不存在。默认本地派生预算300s，`--timeout-seconds`只能为30..600；
单原件最多64MiB，gzip展开最多128MiB，累计读取最多512MiB/8192次。只读取明确映射的
本地封存文件和六个小物理输入，不打开原大型 Exodus/HDF5、可执行文件、调度器或远端活动路径。
结束时重新核对所有已消费输入。失败写出`passed=false`、错误和已读指纹；部分点级输出也保留。

输入清单的形状为：

```json
{
  "schema_version": 1,
  "kind": "ns_exo_patient_mass_balance_inputs",
  "inlet": {
    "receipt": {"path": "LOCAL/observe-012/receipt.json", "bytes": null, "sha256": null},
    "raw_root": "LOCAL/observe-012/raw",
    "terminal_native_member": "observations/native-0012.stdout"
  },
  "outlet_evidence": {"path": "LOCAL/verified-outlets.json", "bytes": null, "sha256": null},
  "solver_runs": [{
    "job": "2188282",
    "receipt": {"path": "LOCAL/2188282/receipt.json", "bytes": null, "sha256": null},
    "indices": [{"path": "LOCAL/2188282/index.json", "bytes": null, "sha256": null}]
  }],
  "physical_files": [{
    "original_path": "cases/boundary/cl-paper/boundary.json",
    "file": {"path": "LOCAL/boundary.json", "bytes": null, "sha256": null}
  }]
}
```

示意中的null必须替换为真实描述符，否则工具硬拒。`physical_files`完整列出boundary、
四个入口wave和`cases/boundary/outlets.csv`；每个`original_path`须为实际公共run的输入名，
本地文件必须同bytes/SHA。入口receipt沿`root-patient-inlet-operator.py`原格式：包含成员到
原指纹的`index`，原字节在`raw/`；显式指定同job的原native终态成员。工具核入口native双零、
worker/job/host/单核、原launcher、两child及五个producer source。出口原索引支持平铺列表或
`{"files": [...]}`，每条有`remote_path/archive_path/bytes/sha256`，没有活动路径回退。

每个出口轨迹重新绑定其原final、native、preparation、plan cohort、公共run/log和物理输入。
原final的严格通过字段必须齐全；公共记录不能来自另一目录，选中执行也必须通过。
这是一致性复核，不重新计算离散RC方程或代替原正式审计。

## 入口积分与有符号rim界

对每个三角面`(a,b,c)`，由其第四个incident tetrahedron顶点`d`决定外法向面积向量。
若`((b-a)×(c-a))·(d-a)>0`即翻转。每个顶点的P1权重为该面积向量的1/3；按node ID
累加后与导出的节点速度逐分量相乘。所有乘积和加和以导出binary64值的精确有理数计算，
最终区间端点向外舍入，面积平方根仅作binary64诊断。重新核producer的面/点/rim计数、
面积和unit/full/zero-rim积分；浮点producer复放容差另有固定记录，不作为质量守恒容差。

点级gzip JSONL逐条保存坐标、节点ID、所属入口、rim标记、P1面积权重、速度和有符号分量贡献，
以及该节点full、node-choice和component-choice区间。最多256MiB未压缩输出，不聚集到MPI rank0。
正式患者入口须是`(FaceSet,inlet)=(64,1),(65,2),(66,3),(67,4)`，三角面、节点记录和
边界rim均严格核验。不同入口不能共享待分配节点。重复/缺失面或坐标、越界ID、退化tet、
非流形边、坏列名和非有限数都拒绝。

报告同时保留full-rim与zero-rim两场景。更宽的rim模型让每个rim节点的每个速度分量
独立落在`0..prescribed`之间：若单项通量为`c`，其区间是`[min(0,c),max(0,c)]`，然后相加。
不能仅取full/zero两个总量的min/max：例如微型控制中两者都是-2，但混合符号rim选择区间为
[-3.5,-0.5]。该模型涵盖零值、完整值和分量选择；没有证明真实约束优先级、坐标采样或最终
solver入口trace服从此模型，更不能把它称为任意未知边界条件的误差界。

若逐ID确认全部rim速度分量都是零，报告明确记录这一事实，三个模型的精确有理数值相同。
向外舍入到binary64的两个端点仍可能相差一个浮点单位；这不是观测到的rim不确定性。

## 时间、打印精度和守恒量的含义

boundary/wave字节必须同时匹配入口producer和正式run。按真实时间表作区间内线性插值、
两端钳位，核每个入口在`.001/.002/.003`的scale与积分。原日志必须有恰好0/1/2/3四个
TS marker、dt=.001、三接受/零拒，且run argv为BDF2/adapt none、相同起点/步长和inletScale。
检查额外入口frequency/period选项，不能把时间表误作周期重采样。1000仅是每时间单位的
接受端点采样率，没有推断生理波形的周期频率。

每个接受端点必须紧邻完整56条严格列名和顺序的`WK step`。原始Q文本、FaceSet、序号、
P/dQdt和行号须与已有轨迹相符。对非零六位有效数字Q取保守对称半打印单位
`0.5×10^(floor(log10(abs(Q)))-5)`；在十进制幂附近该界刻意较宽。打印0对应binary64零。
使用原十进制文本的有理数相加，另保留已有轨迹用binary64 fsum得到的原total，避免
消去时把两种加法末位差异误报为换数据。没有读取未打印的精确出口流量。

符号约定是外向为正，负入口通量表示流入。派生余额为`入口外向通量 + 56出口Q之和`。
分别输出full、zero-rim及逐分量rim模型余额区间、是否包含零，并给full场景按入口绝对值
归一化的有符号区间（入口为零则null）。`passed=true`只表示原件绑定和复放通过；余额区间
可能不含零。这既不证明质量守恒，也不证明不可压连续性误差、散度定理或新的PDE验收。
坐标/速度沿原native单位比较，未额外作SI转换。

## 小控制和本地派生预览

```text
python -B verify/check-patient-mass-balance.py --output FRESH-controls.json --small-flux LOCAL/root-small-y30-inlet-flux-001.json --small-surface LOCAL/root-small-y30-inlet-flux-001.json.gz
```

控制包括解析P1、面序翻转、节点和分量两种抵消反例、六位打印/向外舍入、微型闭合归档、
错列/波形/时间/入口编号/cohort/native/原final/指纹/缺归档、全新输出、失败收据和有界读取。
Y30原surface只验证独立积分，不冒充四入口患者或新PDE成功。

同版真实描述符的本地示例已放在
`work/performance-evidence/patient-mass-balance-derived-dev-001/actual-local-preview-config-001.json`。
开发preview001的路径拼写拒绝完整保留；后续预览读回原2193320入口以及
2188282/2189132/2192038闭合出口，仅写该独立work目录。正式结果与另一套数学核验由ROOT发布。
