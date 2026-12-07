# Hand/P128/004：Jacobian 阶段期限失败

原生作业2187523（`linear-p128-hand-004`）最终 FAILED（10001/job1，end05:12:08Z）；公共 solver child 原7200秒期限到期，exit=-15。原SDK002一次性finalize返回false，独立原auditor分类为runtime_deadline；无成功canonical runtime。原hand001的另一项premain协议失败仍独立保留，004不是002/003计时重复。

构造实测37563960 tet、23151328 free DOF，手工粗网格156679 tet、71611 DOF，ready setup929.286602052秒。传递构造已完成，但末尾只有IFunction19.993秒与IJacobian begin；没有system、solve_start、KSP reason或独立真残差。因此线性收敛尚未评估，不能以本次失败归因手工粗空间效果、投影点数或粗分解，也不能用失败耗时作speedup分母。此同P/method的transient前置未满足。

128-rank前置strict probe通过；原kernel cpuset仍unknown。source/input/cache/binary unchanged及profile前后字节相同均保持，但主程序超时后launch/options/PETSc log等终端证据不完整，原profile closure=false不能补成成功。ready最大rankHWM1310998528字节不是完整solve峰值。投影与uncorrected行的精确分类见已审传递统计文档，不把local-nearest失败直接推广为全局域外。

完整949个原件12300786字节已逐SHA下载核对，远端根为`BASE/ddconf-formal-linear-evidence-20261120/hand128-2187523-deadline-001`；本机`work/performance-evidence/formal-hand128-2187523-deadline-001`保留flat及Windows/WSL resolver。19项离线检查仅核原件/失败分类一致性，不接受PDE。冻结摘要、原native、原final和独立audit位于`experiments/ddconf/evidence/20261120/hand128-*`。未重试、扩时或更改任何活源。
