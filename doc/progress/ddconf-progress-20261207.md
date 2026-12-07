# ns-exo 版本控制进度报告（2026-12-07）

> 数据源：本地 `main` @ `49f973a`（完整历史，890 个提交）。
> GitHub 的 `main` 是同树的快照提交，只用于浏览；下面的图都由本地历史生成。
>
> 说明：890 个提交中有 **769 个集中在 11-19/20**（仓库历史导入/筑基），
> **11-22 之后的活跃窗口是 121 个提交、19 次合并**。三张图分开呈现，避免把导入量当成近期产出。

## 总览

| 指标 | 数值 |
|---|---:|
| 提交总数 | **890** |
| merge commit | **183** |
| 分支（已合并） | **70** |
| 活跃窗口提交（11-22 起） | 121 |
| 活跃窗口合并（11-22 起） | 19 |
| 相对 11-19 主线的变更 | **1,048 files**，+346,164 / −201 |

![提交强度](figures/ddconf-commit-timeline-20261207.png)

![提交 DAG](figures/ddconf-branches-20261207.png)

![工作领域热力图](figures/ddconf-areas-20261207.png)

## 提交强度（按 committer date）

| 日期 | 提交 | 合并 |
|---|---:|---:|
| 2026-11-19 | 111 | 25 |
| 2026-11-20 | 658 | 139 |
| 2026-11-21 | 0 | 0 |
| 2026-11-22 | 4 | 0 |
| 2026-11-23 | 15 | 4 |
| 2026-11-24 | 28 | 0 |
| 2026-11-25 | 35 | 12 |
| 2026-11-26 | 6 | 0 |
| 2026-11-27 | 1 | 0 |
| 2026-11-28 | 1 | 0 |
| 2026-11-29 | 6 | 2 |
| 2026-11-30 | 0 | 0 |
| 2026-12-01 | 3 | 0 |
| 2026-12-02 | 2 | 1 |
| 2026-12-03 | 2 | 0 |
| 2026-12-04 | 1 | 0 |
| 2026-12-05 | 7 | 0 |
| 2026-12-06 | 0 | 0 |
| 2026-12-07 | 10 | 0 |

## 提交 DAG 与并行分支

上图是活跃窗口的 DAG；下表记录 70 个已合并分支的 tip（起始/天数在合并后无法从 Git 恢复，故不列）。

| 分支 | tip 日期 | tip SHA | tip 主题 |
|---|---|---|---|
| `backup/local-20261202` | 2026-11-29 | `3b58312` | Merge branch 'szcs-ckpt' into codex/ddconf-rc-integration |
| `codex/ddconf-act2-fine1` | 2026-11-25 | `ed4a124` | Record the fine1 comparison and retire the two disposable geometries |
| `codex/ddconf-act3` | 2026-11-25 | `0738f41` | Tighten the act 3 experiment C reading |
| `codex/ddconf-bdf2-startup` | 2026-11-25 | `9e7ede3` | Record the BDF2 startup condition and its cost |
| `codex/ddconf-branch-hygiene` | 2026-11-25 | `d003527` | Name one integration branch on every host |
| `codex/ddconf-cache-cost-evidence-review` | 2026-11-20 | `7443a1d` | Record completed cache gate costs and actual patient graph connectivity |
| `codex/ddconf-campaigns` | 2026-11-19 | `63b34b1` | Plan and run explicit staged E3 controls and fixed-mesh E5 batches |
| `codex/ddconf-capacity-audit-scope` | 2026-11-20 | `0c9e493` | Separate early cache capacity gates from final PDE audit cohorts |
| `codex/ddconf-centerline-audit-identity` | 2026-11-20 | `16c0d03` | Identify graph coarse spaces from actual modes and 1D workload counts |
| `codex/ddconf-cycle-rc-owner-support` | 2026-11-20 | `d132a1a` | Track the explicit cycle and its ASM owner through RC graph growth |
| `codex/ddconf-e5-p512-reader-preflight` | 2026-11-20 | `0324fc3` | Record P512 frozen-command and native dry-run evidence |
| `codex/ddconf-e6-retreat-pde-dawn` | 2026-11-20 | `ecc93f1` | Preserve Y65 retreat batch failure and independently verified twelve PDE results |
| `codex/ddconf-entry` | 2026-11-19 | `01cb482` | Match actual loader-selected PETSc at build and every formal solver launch |
| `codex/ddconf-exodus-indexed-review` | 2026-11-20 | `82f1375` | Add explicit indexed Exodus reader using public local cone lookup |
| `codex/ddconf-fast-validator-review` | 2026-11-20 | `ebf9307` | Record full fresh EVP utility gate and archived physical-system proof |
| `codex/ddconf-formal-omega` | 2026-11-25 | `00f4674` | Mark the two omega optima as formal records |
| `codex/ddconf-input-audit` | 2026-11-19 | `f5e8e81` | Audit Exodus headers, every inlet query and replicated boundary array payload |
| `codex/ddconf-large-audit-readiness` | 2026-11-20 | `571375a` | Audit declared large runs and strict BDF2 nonlinear completion |
| `codex/ddconf-large-case` | 2026-11-19 | `01cf4f9` | Bound szcs submissions by schedulable ordinary resources |
| `codex/ddconf-large-run-audit-review` | 2026-11-20 | `32f47af` | Retain malformed nonfinite arithmetic as audit failures |
| `codex/ddconf-layout-preflight` | 2026-11-20 | `012ffc4` | Confirm native HDF5 SF ordering and zero owner copies on tiny exact layouts |
| `codex/ddconf-native-host-summary` | 2026-11-20 | `01804c2` | Validate compressed native host summaries against every allocation witness |
| `codex/ddconf-native-login-observer` | 2026-11-20 | `9c12b5a` | Keep compute-local interpreter evidence distinct from login input hashes |
| `codex/ddconf-native-running-schema` | 2026-11-20 | `5d706cb` | Verify RUNNING core allocation without inventing omitted redundant metadata |
| `codex/ddconf-numerics` | 2026-11-19 | `32c982b` | Document the verified pressure-nullspace correction and its replay scope |
| `codex/ddconf-owned-transfer` | 2026-11-19 | `f970d03` | Close fresh numerical development gates and record formal campaign readiness |

### 里程碑合并（节选）

| SHA | 日期 | 主题 |
|---|---|---|
| `baf46b3` | 2026-12-02 | Merge the szcs 12-01 line: centerline transpose fix, Liu/Qi/Cai audit, restart VTU |
| `3b58312` | 2026-11-29 | Merge branch 'szcs-ckpt' into codex/ddconf-rc-integration |
| `05b5411` | 2026-11-29 | Merge the szcs line (comm tuning, HDF5 topology cases, cycle case) into the benchmark checkout |
| `fea1705` | 2026-11-25 | Merge the whole-body ramp case into the act 3 line |
| `def86b9` | 2026-11-25 | Merge the zero-start inlet case into the integration line |
| `e00f328` | 2026-11-25 | Merge branch 'szcs-line' into codex/ddconf-rc-integration |
| `bba95d6` | 2026-11-23 | 锘縈erge the szcs ramped whole-body line and re-apply the tumour inlet sweep |
| `9732442` | 2026-11-23 | 锘縈erge the szcs inlet-formula comment fix |
| `b138dd2` | 2026-11-23 | 锘縈erge the szcs whole-body sign-flip line and re-apply the tumour v2 cases |
| `02a241f` | 2026-11-20 | Integrate the verified single-node Dawn sampler lifetime and independent closure |
| `259088f` | 2026-11-20 | Merge independently replayed equal-local-work experiment on Dawn |
| `4047716` | 2026-11-20 | Merge reviewed state-aware observation of coarse factors and the MPI preflight |
| `3ddf409` | 2026-11-20 | Merge reviewed coarse-cache fixture with production metadata and calibrated product ownership |
| `5308c71` | 2026-11-20 | Retain second coarse-cache fixture failure and partial cold evidence |
| `6f7cd87` | 2026-11-20 | Integrate exact six-TS prerequisites and bounded allocation wrapper |
| `15037dc` | 2026-11-20 | Retain exact successful v4 production on-off and native closure |

## 代码量（11-19 → 12-07）

`git diff --shortstat a627182 main`：

```
1048 files changed, 346164 insertions(+), 201 deletions(-)
```

按顶层目录：

| 目录 | 文件数 |
|---|---:|
| experiments | 634 |
| verify | 158 |
| doc | 151 |
| cases | 58 |
| src | 18 |
| geometry | 15 |
| tools | 9 |
| .gitattributes | 1 |
| .gitignore | 1 |
| AGENTS.md | 1 |

## 作者分布

| 作者 | 提交 |
|---|---:|
| SHYX | 821 |
| ddconf | 37 |
| ddconf-agent | 12 |
| codex | 8 |
| ddconf-bench | 4 |
| dsh-agent | 4 |
| ns-exo | 4 |

## 说明与口径

- 数据来自 `git log` / `git diff`，生成于 2026-12-07，`main` = `49f973a`。
- 提交与合并按 **committer date** 统计；cherry-pick 会保留 author date，所以两种日期在 12-06/07 有个别差异。
- 11-19/20 的 769 个提交是仓库历史导入（含早期实验、证据与文档），不是这两天的实际产出；
  活跃窗口（11-22 起）的 121 个提交才是本轮工作的增量。
- 分支数为本地已合并分支；`github/snapshot` 是 GitHub 快照维护分支，不计入。
- 完整分支清单见下。

<details>
<summary>附录：全部 70 个已合并分支</summary>

| 分支 | tip 日期 | tip SHA | tip 主题 |
|---|---|---|---|
| `backup/local-20261202` | 2026-11-29 | `3b58312` | Merge branch 'szcs-ckpt' into codex/ddconf-rc-integration |
| `codex/ddconf-act2-fine1` | 2026-11-25 | `ed4a124` | Record the fine1 comparison and retire the two disposable geometries |
| `codex/ddconf-act3` | 2026-11-25 | `0738f41` | Tighten the act 3 experiment C reading |
| `codex/ddconf-bdf2-startup` | 2026-11-25 | `9e7ede3` | Record the BDF2 startup condition and its cost |
| `codex/ddconf-branch-hygiene` | 2026-11-25 | `d003527` | Name one integration branch on every host |
| `codex/ddconf-cache-cost-evidence-review` | 2026-11-20 | `7443a1d` | Record completed cache gate costs and actual patient graph connectivity |
| `codex/ddconf-campaigns` | 2026-11-19 | `63b34b1` | Plan and run explicit staged E3 controls and fixed-mesh E5 batches |
| `codex/ddconf-capacity-audit-scope` | 2026-11-20 | `0c9e493` | Separate early cache capacity gates from final PDE audit cohorts |
| `codex/ddconf-centerline-audit-identity` | 2026-11-20 | `16c0d03` | Identify graph coarse spaces from actual modes and 1D workload counts |
| `codex/ddconf-cycle-rc-owner-support` | 2026-11-20 | `d132a1a` | Track the explicit cycle and its ASM owner through RC graph growth |
| `codex/ddconf-e5-p512-reader-preflight` | 2026-11-20 | `0324fc3` | Record P512 frozen-command and native dry-run evidence |
| `codex/ddconf-e6-retreat-pde-dawn` | 2026-11-20 | `ecc93f1` | Preserve Y65 retreat batch failure and independently verified twelve PDE results |
| `codex/ddconf-entry` | 2026-11-19 | `01cb482` | Match actual loader-selected PETSc at build and every formal solver launch |
| `codex/ddconf-exodus-indexed-review` | 2026-11-20 | `82f1375` | Add explicit indexed Exodus reader using public local cone lookup |
| `codex/ddconf-fast-validator-review` | 2026-11-20 | `ebf9307` | Record full fresh EVP utility gate and archived physical-system proof |
| `codex/ddconf-formal-omega` | 2026-11-25 | `00f4674` | Mark the two omega optima as formal records |
| `codex/ddconf-input-audit` | 2026-11-19 | `f5e8e81` | Audit Exodus headers, every inlet query and replicated boundary array payload |
| `codex/ddconf-large-audit-readiness` | 2026-11-20 | `571375a` | Audit declared large runs and strict BDF2 nonlinear completion |
| `codex/ddconf-large-case` | 2026-11-19 | `01cf4f9` | Bound szcs submissions by schedulable ordinary resources |
| `codex/ddconf-large-run-audit-review` | 2026-11-20 | `32f47af` | Retain malformed nonfinite arithmetic as audit failures |
| `codex/ddconf-layout-preflight` | 2026-11-20 | `012ffc4` | Confirm native HDF5 SF ordering and zero owner copies on tiny exact layouts |
| `codex/ddconf-native-host-summary` | 2026-11-20 | `01804c2` | Validate compressed native host summaries against every allocation witness |
| `codex/ddconf-native-login-observer` | 2026-11-20 | `9c12b5a` | Keep compute-local interpreter evidence distinct from login input hashes |
| `codex/ddconf-native-running-schema` | 2026-11-20 | `5d706cb` | Verify RUNNING core allocation without inventing omitted redundant metadata |
| `codex/ddconf-numerics` | 2026-11-19 | `32c982b` | Document the verified pressure-nullspace correction and its replay scope |
| `codex/ddconf-owned-transfer` | 2026-11-19 | `f970d03` | Close fresh numerical development gates and record formal campaign readiness |
| `codex/ddconf-platform-followup` | 2026-11-19 | `0dcbd47` | Verify Dawn Slurm launch and pin job Python with resource preparation records |
| `codex/ddconf-pressure-radius` | 2026-11-25 | `7128dd4` | Freeze experiment protocol v1 and record the collaboration rules |
| `codex/ddconf-proc-exit-race` | 2026-11-20 | `4e6c9a7` | Handle vanished owned procfs tasks without masking tracking errors |
| `codex/ddconf-profile-guard` | 2026-11-25 | `729a6d1` | Guard the profile derivations with a check |
| `codex/ddconf-ramp0` | 2026-11-25 | `2dfde78` | Add a zero-start inlet so the static initial state is exact |
| `codex/ddconf-rc-cl256-timing-comparison` | 2026-11-20 | `bf7d048` | Record two accepted P256 centerline window observations |
| `codex/ddconf-rc-integrated-build-v2` | 2026-11-20 | `ac773dc` | Rehash every current-job hand transient archive original independently |
| `codex/ddconf-rc-integrated-build-v3` | 2026-11-20 | `e14faf1` | Integrate procfs exit-race regression and ownership cleanup fix |
| `codex/ddconf-rc-integrated-build-v4` | 2026-11-20 | `9d1c360` | Retain independent failed and successful software build evidence |
| `codex/ddconf-rc-profile-contract` | 2026-11-20 | `1a7a618` | Record RC graph allocation in fixed protected on-off profiles |
| `codex/ddconf-rc-registered-production-pair` | 2026-11-20 | `189eac8` | Hold registered production pairs behind actual generic admission and named profiles |
| `codex/ddconf-rc-small-ts-controller` | 2026-11-20 | `b2d1ba4` | Add closed RC six-TS admission and actual callback coverage |
| `codex/ddconf-red-refine` | 2026-11-19 | `c9d84eb` | Add offline streaming TET4 red-refinement solver-input projection and independent flux checks |
| `codex/ddconf-red-runtimezero` | 2026-11-19 | `de38dac` | Gate raw inlet integrity and opt in to runtime-zero nonfinite field prolongation |
| `codex/ddconf-remote-support` | 2026-11-19 | `23f86c2` | Verify empty-rank remote supports and record collective cost |
| `codex/ddconf-sha256-evp-review` | 2026-11-20 | `926b848` | Distinguish missing crypto evidence from explicit portable null providers |
| `codex/ddconf-small-transient-gate` | 2026-11-20 | `6d932d6` | Record six actual controlled y30 three-step validations |
| `codex/ddconf-small-ts-cost-research` | 2026-11-20 | `c1a7da4` | Document actual small TS setup and factor reuse observations |
| `codex/ddconf-stream-admission-review` | 2026-11-20 | `b3db76d` | Record complete streaming backend and frozen-system validation |
| `codex/ddconf-stream-bounded-io` | 2026-11-20 | `40a2be4` | Bound stream writer buffers and verify fragmented physical records |
| `codex/ddconf-stream-builtin-reuse-review` | 2026-11-20 | `a2a76cb` | Reuse entity keys for proven complete builtin label memberships |
| `codex/ddconf-stream-cache-review` | 2026-11-20 | `5d70c09` | Enforce exact global stream size budget before payload output |
| `codex/ddconf-stream-geometry-fix-review` | 2026-11-20 | `b7a99e1` | Supply Jacobian for strict PETSc determinant checks and add API regressions |
| `codex/ddconf-stream-monitor-links-review` | 2026-11-20 | `df712c2` | Count pinned frozen source links without following targets while rejecting output links |
| `codex/ddconf-stream-oracle-review` | 2026-11-20 | `4ba8d0a` | Plan and supervise allocation-only large cache preparation and reader proofs |
| `codex/ddconf-stream-reuse-cap-review` | 2026-11-20 | `afb4954` | Validate label index bounds before builtin point membership queries |
| `codex/ddconf-stream-selected-crypto-review` | 2026-11-20 | `598ae5d` | Check selected cache crypto identity before large preparation or reader work |
| `codex/ddconf-stream-validator-perf-review` | 2026-11-20 | `37b6b6d` | Pin explicit validator SHA backend and actual loaded-provider evidence |
| `codex/ddconf-szcs` | 2026-11-19 | `4d90c4c` | Document complete typed-core PMIx submission verification |
| `codex/ddconf-ts-tight-diagnostic` | 2026-11-20 | `e164b61` | Preserve diagnostic failures and record actual tight TS sensitivity |
| `codex/ddconf-v8-prefix-audit` | 2026-11-20 | `104a940` | Audit retained v8 prefix evidence after operator supersession |
| `codex/ddconf-v9-oracle-evidence` | 2026-11-20 | `442f43c` | Pin complete 37M-cell raw oracle evidence without duplicating canonical payloads |
| `codex/ddconf-void-work7` | 2026-11-25 | `7053d6c` | Retire the work7 harness numbers and forbid session-bound runs |
| `codex/ddconf-vtk-mkdir-race` | 2026-11-25 | `dc431c0` | Create the VTU output directory from one rank only |
| `codex/ddconf-vtk-mkdir-race2` | 2026-11-25 | `f37cafb` | Keep the directory helper's signature and use the world communicator |
| `dawn-bench` | 2026-11-29 | `e9f4ee5` | Ignore local whole-body caches and HDF5 mesh artifacts in the benchmark checkout |
| `incoming-szcs-20261201` | 2026-12-01 | `e7629cf` | Restart: also dump the restored state as restart_NNNN.vtu |
| `szcs-ckpt` | 2026-11-29 | `dec0e3d` | Checkpoints: stamp and verify the partition fingerprint |
| `szcs-line` | 2026-11-25 | `7a8c25c` | Document the 5kw + hand formal run: BDF2 startup was the step-2 blocker |
| `szcs-line-2` | 2026-11-23 | `7bc04e3` | Store PETSc-readable elem_type in the whole-body coarse mesh |
| `szcs-line-3` | 2026-11-23 | `e11518d` | Correct the stale inlet-velocity formula in the patient boundary comments |
| `szcs-line-4` | 2026-11-23 | `1c335f2` | Add ramped whole-body inlet variant for a developing arterial flow |
| `szcs-wholebody` | 2026-11-22 | `ecf0c81` | Track coarse whole-body mesh input |
| `tmp-szcs` | 2026-11-25 | `bba362f` | Add the whole-body zero-flow ramp case for the act-4 steady campaign |

</details>
