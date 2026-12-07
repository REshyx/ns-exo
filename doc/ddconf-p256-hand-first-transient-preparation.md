# P256 手工粗空间首轮三步积分准备

冻结正式 SDK003 对 `transient-p256-hand-001` 的 actual prepare、公共入口和原生 dry-run 均通过。prepare 内部实际重放的 `gate_transient` 确认同 P/方法的 `linear-p256-hand-004` 数值、真残差、完整 runtime/native 合同通过；它不是用 ROOT 的 passed 标记替代实际验收。原28行计划 af138806、共同证书/manifest、APP4c/f623/923/buildfb1/PETSc48、NEONa0c 和原 controlled 容差均保持。

唯一额外 PETSc 参数为 `-ts_max_steps 3`。实际资源预览为2×128rank、core1、每rank3072MiB、exclusive、TCP；原审定限额为 prepare1800、probe120/post90/wrapper390、solver14400/public15600、postprocess120、native16800 秒。资源依据绑定 ROOT 实际评审 `08f5f99cb0e3e0a956694040800dd8d0696908a54cef12a05731fc76156e857f`，只是有限首轮上限，不保证三步积分收敛或内存充足。

外围第一次 import 检查额外加入了本 stdlib controller 不使用的 numpy/scipy/netCDF；系统 Python 缺 numpy，使外围检查在 request、准备目录、正式 CLI 创建前停止。该失败原样保留，未安装包、未改冻结源或放宽任何数值 gate。随后只检查真正的冻结依赖图，完整正式 prepare 执行一次成功。

准备包的结构、实际命令和完整指纹见 `experiments/ddconf/evidence/20261120/p256-hand-transient-actual-preparation.json`，同目录保存原字节 linear-prerequisite、ROOT review request 与外围失败记录。129个原件共8652084字节已逐 SHA 下载核对，远端归档根为 `BASE/ddconf-formal-linear-evidence-20261120/transient-p256-hand-preparation-001`，本机副本为 `work/performance-evidence/transient-p256-hand-preparation-001`，保留 Windows/WSL resolver 及两版外围操作脚本。

本准备没有 MPI、调度查询、提交或 observer 执行。ROOT 后续已独立 review、先获得 watcher READY、唯一提交2188282；真实积分结果须另按全部 KSP/SNES reason、原真残差、3 accepted/0 rejected/final t=.003、完整硬件/库/CPU覆盖与 native终态验收。准备成功和既有 linear 成功均不能替代这些实际 TS 证据。
