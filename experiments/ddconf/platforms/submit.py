#!/usr/bin/env python3
"""Submit one collective campaign command into a bounded real allocation."""
import argparse
import datetime
import json
import math
from pathlib import Path
import re
import shlex
import subprocess
import sys


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument('--platform', choices=('szcs', 'dawn'), required=True)
    result.add_argument('--ranks', type=int, required=True)
    result.add_argument('--nodes', type=int, required=True)
    result.add_argument('--ranks-per-node', type=int)
    result.add_argument('--cores-per-rank', type=int, default=1,
                        help='reserved CPU cores per scheduler replica; MPI launch still uses one thread per rank')
    result.add_argument('--memory-mb-per-rank', type=int, default=1024)
    result.add_argument('--node-memory-mb', type=int,
                        help='per-node schedulable ordinary-memory ceiling; default szcs=450000, dawn=128000 MB')
    result.add_argument('--cores-per-node', type=int,
                        help='schedulable-core ceiling; default szcs=592, dawn=32')
    result.add_argument('--timeout-seconds', type=int, default=1800)
    result.add_argument('--queue')
    result.add_argument('--account')
    result.add_argument('--qos', help='Slurm QOS for Dawn; unsupported on szcs')
    result.add_argument('--node-list', help='szcs native node expression, forwarded as one literal -nl argument; unsupported on Dawn')
    result.add_argument('--name', default='ddconf')
    result.add_argument('--project', type=Path, required=True)
    result.add_argument('--submission-dir', type=Path, required=True)
    result.add_argument('--platform-env', type=Path)
    result.add_argument('--exclusive', action='store_true')
    result.add_argument('--dry-run', action='store_true')
    result.add_argument('command', nargs=argparse.REMAINDER)
    return result


def main():
    args = parser().parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    requested_command = list(command)
    if min(args.ranks, args.nodes, args.cores_per_rank, args.memory_mb_per_rank, args.timeout_seconds) < 1 or not command:
        raise SystemExit('positive resource counts and a command after -- are required')
    if args.platform == 'szcs' and args.qos:
        raise SystemExit('--qos is a Slurm/Dawn option; use --queue on szcs')
    if args.node_list is not None:
        if args.platform != 'szcs':
            raise SystemExit('--node-list is supported only on szcs; Dawn node constraints are unsupported')
        if not args.node_list.strip() or any(ord(char) < 32 or ord(char) == 127 for char in args.node_list):
            raise SystemExit('--node-list must be a nonempty native expression without control characters')
    if any(value is not None and value < 1 for value in (args.node_memory_mb, args.cores_per_node)):
        raise SystemExit('node resource ceilings must be positive')
    ppn = args.ranks_per_node or math.ceil(args.ranks / args.nodes)
    if ppn * args.nodes < args.ranks or args.nodes > args.ranks or ppn < 1:
        raise SystemExit('rank/node geometry cannot fit requested ranks')
    memory_ceiling = args.node_memory_mb or (450000 if args.platform == 'szcs' else 128000)
    cores_ceiling = args.cores_per_node or (592 if args.platform == 'szcs' else 32)
    maximum_node_memory = min(ppn, args.ranks) * args.memory_mb_per_rank
    if maximum_node_memory > memory_ceiling:
        raise SystemExit('per-node requested memory %d MB exceeds configured ceiling %d MB' %
                         (maximum_node_memory, memory_ceiling))
    maximum_node_cores = min(ppn, args.ranks) * args.cores_per_rank
    if maximum_node_cores > cores_ceiling:
        raise SystemExit('ranks per node exceed configured schedulable-core ceiling')
    queue = args.queue or ('q_hpcapp' if args.platform == 'szcs' else 'normal')
    project, output = args.project.resolve(), args.submission_dir.resolve()
    if not project.is_dir():
        raise SystemExit('project directory does not exist')
    if args.platform_env and not args.platform_env.is_file():
        raise SystemExit('platform environment script is missing')
    script = output / 'job.sh'
    entry = Path(__file__).resolve().with_name('allocation_entry.py')
    bootstrap_python = str(Path(sys.executable).resolve())
    if command[0] in ('python', 'python3'):
        command[0] = bootstrap_python
    lines = ['#!/usr/bin/env bash', 'set -euo pipefail',
             '%s %s %s' % (shlex.quote(bootstrap_python), shlex.quote(str(entry)), shlex.quote(str(output))),
             'if ! mkdir %s 2>/dev/null; then exit 0; fi' % shlex.quote(str(output / 'leader.lock')),
             'cd -- ' + shlex.quote(str(project)),
             'export DDCONF_EXPECT_NODES=%d DDCONF_THREADS=1' % args.nodes]
    if args.platform_env:
        lines.append('export NS_EXO_PLATFORM_ENV=' + shlex.quote(str(args.platform_env.resolve())))
    lines.append('exec ' + shlex.join(command))
    script_text = '\n'.join(lines) + '\n'
    if args.platform == 'szcs':
        submit = ['dsub', '-n', args.name, '-q', queue, '--mpi', 'hmpi',
                  '-N', str(args.ranks), '-R', 'core=%d,mem=%dMB' % (args.cores_per_rank, args.memory_mb_per_rank),
                  '-nn', str(args.nodes), '-rpn', str(ppn), '-T', str(args.timeout_seconds),
                  '--cwd', str(project), '-oo', str(output / 'scheduler.log')]
        if args.exclusive:
            submit += ['--exclusive', 'job']
        if args.account:
            submit += ['-A', args.account]
        if args.node_list is not None:
            submit += ['-nl', args.node_list]
        submit += ['bash', str(script)]
    else:
        minutes = math.ceil(args.timeout_seconds / 60)
        submit = ['sbatch', '--parsable', '--job-name=' + args.name,
                  '--partition=' + queue, '--nodes=' + str(args.nodes),
                  '--ntasks=' + str(args.ranks), '--ntasks-per-node=' + str(ppn),
                  '--cpus-per-task=' + str(args.cores_per_rank),
                  ('--mem-per-cpu=' + str(args.memory_mb_per_rank) if args.cores_per_rank == 1
                   else '--mem=' + str(maximum_node_memory)),
                  '--time=' + str(minutes), '--chdir=' + str(project),
                  '--output=' + str(output / 'scheduler.log')]
        if args.exclusive:
            submit += ['--exclusive']
        if args.account:
            submit += ['--account=' + args.account]
        if args.qos:
            submit += ['--qos=' + args.qos]
        submit += [str(script)]
    receipt = {'schema_version': 1, 'platform': args.platform, 'requested_ranks': args.ranks,
               'requested_nodes': args.nodes, 'ranks_per_node': ppn,
               'reserved_cores_per_rank': args.cores_per_rank,
               'max_requested_cores_per_node': maximum_node_cores,
               'memory_mb_per_rank': args.memory_mb_per_rank,
               'max_requested_memory_mb_per_node': maximum_node_memory,
               'configured_node_memory_ceiling_mb': memory_ceiling,
               'configured_physical_cores_per_node': cores_ceiling,
               'queue': queue, 'exclusive': args.exclusive,
               'qos': args.qos, 'node_list': args.node_list,
               'bootstrap_python': bootstrap_python,
               'resource_kind': 'core' if args.platform == 'szcs' else 'cpu',
               'timeout_seconds': args.timeout_seconds, 'command': command,
               'requested_command': requested_command,
               'submission_command': submit, 'script': script_text,
               'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
               'status': 'dry_run' if args.dry_run else 'submitting'}
    if args.dry_run:
        print(json.dumps(receipt, indent=2))
        return 0
    output.mkdir(parents=True, exist_ok=False)
    script.write_text(script_text)
    script.chmod(0o755)
    process = subprocess.run(submit, capture_output=True, text=True)
    receipt.update({'submission_exit': process.returncode, 'stdout': process.stdout,
                    'stderr': process.stderr, 'status': 'submitted' if process.returncode == 0 else 'failed'})
    if args.platform == 'szcs':
        match = re.search(r'job\s*<(\d+)>', process.stdout, re.IGNORECASE)
    else:
        match = re.match(r'(\d+)', process.stdout.strip())
    receipt['job_id'] = match.group(1) if match else None
    (output / 'submission.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps(receipt, indent=2))
    return process.returncode


if __name__ == '__main__':
    raise SystemExit(main())
