#!/usr/bin/env python3
"""Read a bounded compute-node resource/runtime snapshot for experiment planning."""
import argparse
import datetime
import json
import os
import re
from pathlib import Path
import socket
import sys
from launch import capture, fingerprint, dependency_fingerprints, actual_petsc
from rank_wrapper import process_context


def meminfo(path):
    result = {}
    try:
        for line in Path(path).read_text().splitlines():
            fields = line.split()
            if ':' in fields[0] and len(fields) >= 3 and fields[1].isdigit() and fields[2] == 'kB':
                result[fields[0].rstrip(':')] = int(fields[1])
    except OSError:
        pass
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--platform', choices=('szcs', 'dawn'), required=True)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--executable', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    expected = 'CCS_JOB_ID' if args.platform == 'szcs' else 'SLURM_JOB_ID'
    if not os.environ.get(expected):
        raise SystemExit('resource probe must run inside a compute allocation')
    if args.output.exists():
        raise SystemExit('refusing to overwrite a resource snapshot')
    data = {'schema_version': 1, 'kind': 'resource_preparation', 'platform': args.platform,
            'observed_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'host': socket.gethostname(), 'scheduler_job_id': os.environ[expected],
            'memory_kb': meminfo('/proc/meminfo'), 'initial_cpus': sorted(os.sched_getaffinity(0)),
            'process_context': process_context(), 'numa': {},
            'commands': {key: capture(command) for key, command in {
                'uname': ['uname', '-a'], 'lscpu': ['lscpu'],
                'numactl': ['numactl', '--hardware'], 'gcc': ['gcc', '--version'],
                'mpiexec': ['mpiexec', '--version'], 'default_mpicc': ['mpicc', '-show']}.items()},
            'source': capture(['git', 'rev-parse', 'HEAD'], cwd=args.project),
            'source_status': capture(['git', 'status', '--short'], cwd=args.project),
            'dependency': {'PETSC_DIR': os.environ.get('PETSC_DIR'),
                           'PETSC_ARCH': os.environ.get('PETSC_ARCH')},
            'scope': 'Point-in-time planning snapshot; available memory is neither a reservation nor a performance result.'}
    data['dependency'].update(dependency_fingerprints())
    prefix = Path(os.environ.get('PETSC_DIR', '/nonexistent')) / os.environ.get('PETSC_ARCH', '')
    version = prefix / 'include/petscversion.h'
    data['dependency']['petscversion'] = fingerprint(version)
    if version.is_file():
        data['petsc_version_macros'] = dict(re.findall(r'^#define\s+(PETSC_VERSION_\w+)\s+(.+)$',
                                                     version.read_text(), re.MULTILINE))
    variables = prefix / 'lib/petsc/conf/petscvariables'
    if variables.is_file():
        wanted = {'CC', 'CXX', 'FC', 'PCC', 'MPIEXEC', 'C_FLAGS', 'CXX_FLAGS', 'FC_FLAGS',
                  'COPTFLAGS', 'CXXOPTFLAGS', 'FOPTFLAGS', 'CONFIGURE_OPTIONS', 'PETSC_SCALAR',
                  'BLASLAPACK_LIB', 'MUMPS_LIB', 'PETSC_ARCH'}
        data['petsc_build_variables'] = {}
        for line in variables.read_text().splitlines():
            if '=' in line:
                key, value = line.split('=', 1)
                if key.strip() in wanted:
                    data['petsc_build_variables'][key.strip()] = value.strip()
    if args.executable:
        data['executable'] = fingerprint(args.executable)
        data['dependency']['ldd'] = capture(['ldd', str(args.executable)])
        data['dependency']['actual_libpetsc'] = actual_petsc(data['dependency']['ldd'])
    for path in Path('/sys/devices/system/node').glob('node[0-9]*'):
        node = {}
        for name in ('cpulist', 'distance', 'meminfo'):
            try:
                node[name] = (path / name).read_text().strip()
            except OSError:
                pass
        data['numa'][path.name] = node
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as stream:
        json.dump(data, stream, indent=2, sort_keys=True)
        stream.write('\n')
    print(json.dumps({'path': str(args.output), 'host': data['host'],
                      'scheduler_job_id': data['scheduler_job_id'],
                      'MemTotal_kB': data['memory_kb'].get('MemTotal'),
                      'MemAvailable_kB': data['memory_kb'].get('MemAvailable'),
                      'numa_nodes': len(data['numa'])}))


if __name__ == '__main__':
    main()
