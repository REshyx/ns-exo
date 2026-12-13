# Access the four hosts with one command

Small wrapper over `ssh`/`scp`. The point is that nothing here records facts that drift:
no HEAD, no toolchain version, no queue name is stored. `mx status` asks the machines.

```powershell
cd <repo>\machines
.\mx.cmd status              # live table for all hosts
.\mx.cmd doctor szcs         # why can't I reach it
.\mx.cmd run t6 'hostname'   # run a command
.\mx.cmd run t6 -File job.sh # run a local script (any line endings; runs bash)
.\mx.cmd put t6 .\a.dat $HOME/ns-exo/      # scp up
.\mx.cmd get t6 $HOME/ns-exo/runs/x/solve.log .\logs\   # scp down
```

## Adding or editing a host

One `<name>.env` next to this file. Three keys, nothing else:

| key | meaning |
|---|---|
| `MX_SSH` | `~/.ssh/config` alias, or `user@host`. Empty = run locally |
| `MX_REPO` | repo path on that host |
| `MX_SCHED` | `slurm` / `donau` / `none` — only used to phrase hints |

`MX_USER`/`MX_PORT`/keys stay in `~/.ssh/config`; this tool does not manage credentials.

## Scope

This is a convenience layer, not a policy. It does not submit jobs, does not sync code,
and does not replace `AGENTS.md` or `experiments/ddconf/platforms/`. For Dawn the
`dawn-ssh/` toolkit is still the way to hold a ControlMaster channel; `mx` uses plain
`ssh`, so a Dawn command may ask for the code every time.
