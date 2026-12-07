#!/usr/bin/env python3
"""A recorded child provider must agree with its build and producer summary.

This uses tiny provenance fixtures, with no linked crypto, netCDF or MPI run.
It does not claim that the synthetic reports are actual runtime observations.
"""
import copy
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'experiments/ddconf'))
import mesh_stream as stream


with tempfile.TemporaryDirectory(prefix='ddconf-crypto-proof-') as work:
    root = Path(work)
    library = root / 'provider-fixture'
    library.write_bytes(b'tiny synthetic provider identity\n')
    lib = dict(stream.fp(library), exists=True, resolved_path=str(library), source='ldd', provider_version='OpenSSL fixture')
    petsc = dict(lib, sha256='d' * 64)
    crypto = {'sha256_backend': 'openssl-evp', 'provider_version': 'OpenSSL fixture', 'actual_libcrypto': lib}
    receipt = {'passed': True, 'source': {'commit': 'a' * 40}, 'binary': {'sha256': 'b' * 64},
               'sha256_backend': 'openssl-evp', 'crypto': crypto}

    def fixture(value, name):
        path = root / name
        path.write_text(json.dumps(value), encoding='utf-8')
        return stream.fp(path)

    producer = {'source_commit': 'a' * 40, 'probe_binary_sha256': 'b' * 64,
                'build_receipt': fixture(receipt, 'build.json'), 'actual_libpetsc': petsc,
                'sha256_backend': 'openssl-evp', 'sha256_provider_version': 'OpenSSL fixture',
                'actual_libcrypto': dict(lib, source='dladdr')}
    group = {'ranks': 1, 'execution': {'passed': True, 'producer': producer,
             'launch_evidence': fixture({'passed': True, 'status': 'passed', 'actual_ranks': 1,
                                         'dependency': {'actual_libpetsc': petsc}}, 'launch.json'),
             'command': fixture(['synthetic-argv'], 'command.json'), 'process_log': fixture({}, 'log.json'),
             'driver_reports': [{'sha256_backend': 'openssl-evp', 'sha256_provider_version': 'OpenSSL fixture',
                                 'actual_libcrypto': dict(lib, source='dladdr')}]
             }}
    assert stream.launch_proof(group) == producer
    cases = []
    for path, value in [
        (('producer', 'actual_libcrypto', 'sha256'), 'e' * 64),
        (('producer', 'source_commit'), 'e' * 40),
        (('producer', 'probe_binary_sha256'), 'e' * 64),
        (('driver_reports', 0, 'actual_libcrypto', 'source'), 'prefix-guess'),
        (('driver_reports', 0, 'actual_libcrypto', 'resolved_path'), '/other/provider'),
        (('driver_reports', 0, 'sha256_backend'), 'portable'),
        (('driver_reports',), []),
    ]:
        changed = copy.deepcopy(group)
        target = changed['execution']
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        cases.append(changed)
    missing = copy.deepcopy(group)
    del missing['execution']['producer']['actual_libcrypto']
    cases.append(missing)
    for changed in cases:
        try:
            stream.launch_proof(changed)
        except (ValueError, KeyError):
            continue
        raise AssertionError('Mismatched or incomplete child/build evidence was accepted')
print('PASS: 8 synthetic proof mutations rejected; matching actual/build/summary identities accepted')
