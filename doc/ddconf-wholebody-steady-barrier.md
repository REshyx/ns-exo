# Whole-body steady state: the dt barrier (2026-11-25)

> Scaling result: 49,346,093 tets / 27,607,588 dofs, 256 ranks on 4 nodes, 675 s per step.
> **11 h of wall clock buys 0.54 s of physical time.** The steady state is 4τ ≈ 8 s away,
> and the pseudo-transient route that was supposed to get there **does not work**: the first
> linear solve fails to converge as soon as dt is raised from 0.01 to 0.1.
> The steady pressure is nevertheless known analytically: **85.3 mmHg (fit) vs 85.5 (RC table)**.

## 1. Input and protocol

| item | value |
|---|---|
| fine mesh | `geometry/wholebody/wholebodyFine_cm.e`, 49,346,093 cells, 27,607,588 dofs |
| coarse (hand 3D) | `geometry/wholebody/wholebodyCoarse_cm.e`, 1,860,253 cells, 669,504 dofs (2.4 %) |
| outlets | 715, RC (`rc` zeroes Rp and L; only C and Rd act) |
| ranks | 256 = 4 nodes × 64, peak 4.56 GB/rank |
| mesh cache | `campaigns/wholebody-fine/cache-fine-256`, 193,295 cells/rank, read 24.7 s |
| boundary | `cases/boundary/wholebody-ramp0/`: zero flow at t=0, linear ramp to 100 % over 2 s (8 steps at dt=0.25), then constant |
| inlet scale | 1.346 (1.506 gave 5.60 L/min; 5.00 L/min needs 1.346) — confirmed in the log as `-inlet_scale 1.346 (source: code)` |
| ready | 676–695 s (previous whole-body production: 909.6 s) |

One fact worth recording: `BENCH transfer coarse_dofs=669504 uncorrected_fine_rows=12272811`,
i.e. **44.5 % of the fine rows never receive a coarse correction** (same number in the
previous production run — not new, but it is half of the mechanism in §4).

## 2. The endpoint is known

`outlets.csv` was generated with the same time constant for every outlet: **Rd·C = 2.052 s**
for all 715 of them.

Two independent estimates of the steady pressure:

| estimate | method | result |
|---|---|---|
| fit | 54 steps of `wb-prod-bdf1-60` (t = 0.15–0.54), P(t)=P∞−(P∞−P₀)e^(−(t−t₀)/τ) with τ fixed | **113,745 dyn/cm² = 85.3 mmHg**, RMSE 553 (0.5 %) |
| RC table | all outlets at one pressure: P∞ = Q_tot / Σ(1/Rd), Q = 83.33 cm³/s | **113,990 = 85.5 mmHg** |

The two differ by **0.2 %**. Measured/predicted at t = 0.15/0.27/0.39/0.51 =
1.06/0.97/0.99/1.02.

**So the 0.54 s run is not wrong — it sits exactly on the analytic charging curve at 24 % of
its rise.** The missing piece is physical time: 4τ ≈ 8 s, i.e. 800 steps at dt = 0.01 ≈ 150 h.

## 3. dt scan: the pseudo-transient route fails

Same 256 ranks, same cache, same partition, multiplicative composition, ω=1, ILU(3), GMRES(30).
Frozen first linear system:

| dt | order | KSP trajectory | verdict |
|---:|---|---|---|
| **0.01** | BDF1 (production) | 4.49 → 3.69 (it1, **−18 %**) → 2.13 (it2) → 0.0049 (it10), **15 iterations** | ok |
| 0.1 | BDF1 | 0.311 → 0.310 (it1, −0.3 %) → 0.295 (it2) → 0.088 (it10) → 0.028 (it20) → 0.0146 (it90) | 250 not reached (run stopped at it 90) |
| 0.2 | BDF1 | 0.732 → 0.730 (it1, −0.3 %) → 0.699 (it2) → 0.293 (it10) → 0.191 (it30) → 0.110 (it100) | 250 iterations, diverged |
| 0.25 | BDF1 | 1.041 → 1.038 (it1, −0.3 %) → 0.988 (it2) → 0.417 (it10) → 0.194 (it80) | 250 iterations, diverged |
| 0.25 | BDF2 | 0.398 → 0.397 (it1, −0.3 %) → 0.381 (it2) → 0.133 (it10) → 0.037 (it210) | worse (half-step start) |

Three signatures:

1. **it=1 always drops by 0.3 %** for dt ≥ 0.1, versus 18 % at dt = 0.01. A working
   multiplicative preconditioner removes an order of magnitude on its first application;
   here the coarse correction is nearly orthogonal to the residual.
2. The middle of the iteration does make progress, then convergence flattens to ~1 %/iteration.
   This is not "iterate longer": 250 iterations only reach 1e-2 against a 1e-4 target.
3. dt = 0.1, 0.2, 0.25 behave alike, and BDF1 behaves like BDF2 → **it is dt, not the scheme.**

Single-level RAS at dt = 0.01 (same cache): 250 iterations, true relative residual 1.63e-2,
`DIVERGED_ITS`. The two-level method is still necessary at this scale — but only inside a
narrow dt window around 0.01.

## 4. Mechanism (two effects adding up)

**4.1 The coarse correction covers 56 % of the fine rows.** 12.27 M of 27.61 M rows are
uncorrected (`BENCH transfer ... uncorrected_fine_rows`). At small dt the operator is
mass-dominated and the local (RAS/ILU) part is enough; at large dt it becomes
stiffness-dominated, global coupling matters, and 56 % coverage is not enough.

**4.2 The stabilisation time scale is tied to dt.** The app passes `constants[2] = user->dt`
to both the TS and the P1-P1 stabilisation:

```
g_u = γ L² (1/(2Δt) + K_r/(2A_s))
```

Raising dt from 0.01 to 0.25 shrinks `1/(2Δt)` from 50 to 2, i.e. the stabilisation weakens
25×, pushing the pressure block towards singularity. Every run prints
`Time step dt = ... (TS + stabilization)`, confirming the same dt feeds both.

The consequence is the observed signature: the pressure block degrades while the only thing
that could fix it (the coarse correction) covers just over half of the rows.

> This is a mechanism *hypothesis*, not a proof. It is cheap to falsify: decouple the
> stabilisation time scale from the TS step (a `-stabilization_dt` option, ~20 lines) and
> re-run dt = 0.2; if it=1 recovers, the hypothesis holds.

## 5. Cost (measured)

| item | value |
|---|---|
| cache read | 24.7 s (direct read 16,482 s) |
| ready (coarse load, overlap, assembly) | 676–695 s |
| first Jacobian | 450–550 s |
| KSP iteration, dt = 0.01 | 5.6 s |
| KSP iteration, dt = 0.2–0.25 | 15–35 s |
| steady step, dt = 0.01 | 673–735 s |

Large dt is worse on both ends: it does not converge and each iteration costs 3–6× more.

## 6. What would unblock it

1. **Checkpoint / restart.** Chain eight 11 h jobs and reach t = 8 s with the proven dt = 0.01
   configuration. This is the blocker already named in the act-4 report; nothing else has to
   change.
2. **Decouple the stabilisation time scale from the TS step** (`-stabilization_dt`), then
   re-test dt = 0.2. If the dt=0.2 first solve recovers, 40 steps reach t = 10 s (98.4 % of
   P∞) in one 12 h job.

## 7. Evidence

| item | location |
|---|---|
| new boundary + manifest | `cases/boundary/wholebody-ramp0/`, commit with this document |
| dt scan runs | `runs/ddconf/act4-wholebody-20261125/{p1-b1,p1-b1-dt010,p1-b2b,p2-dt020}` |
| RAS control | `runs/ddconf/act4-wholebody-20261125/p4-ras-dt001` |
| charging fit | `campaigns/wholebody-fine/wb-prod-bdf1-60-outlets.json` |
| report script | `campaigns/act4-wholebody-20261125/report_steady.py` |
