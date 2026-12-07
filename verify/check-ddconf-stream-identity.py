#!/usr/bin/env python3
"""Stable library/build identities must ignore elapsed hashing time only."""
import copy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'experiments/ddconf'))
import mesh_stream as stream

producer = {
    'source_commit': 'a' * 40,
    'probe_binary_sha256': 'b' * 64,
    'build_receipt': {'path': '/proof/build.json', 'bytes': 125, 'sha256': 'c' * 64},
    'actual_libpetsc': {'path': '/lib/libpetsc.so', 'resolved_path': '/lib/libpetsc.so.3.0',
                       'bytes': 33054712, 'sha256': 'd' * 64, 'source': 'ldd',
                       'exists': True, 'wall_seconds': 0.042396312},
}
reference = stream.stable_producer_identity(producer)
different_time = copy.deepcopy(producer)
different_time['actual_libpetsc']['wall_seconds'] = 0.042161589
assert stream.stable_producer_identity(different_time) == reference
assert producer['actual_libpetsc']['wall_seconds'] == 0.042396312
changes = [
    (('source_commit',), 'e' * 40),
    (('probe_binary_sha256',), 'e' * 64),
    (('build_receipt', 'path'), '/other/build.json'),
    (('build_receipt', 'bytes'), 126),
    (('build_receipt', 'sha256'), 'e' * 64),
    (('actual_libpetsc', 'resolved_path'), '/other/libpetsc.so.3.0'),
    (('actual_libpetsc', 'bytes'), 33054713),
    (('actual_libpetsc', 'sha256'), 'e' * 64),
    (('actual_libpetsc', 'source'), 'PETSC_DIR'),
    (('actual_libpetsc', 'exists'), False),
]
for path, value in changes:
    changed = copy.deepcopy(producer)
    target = changed
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    try:
        actual = stream.stable_producer_identity(changed)
    except ValueError:
        continue
    assert actual != reference, path
for backend in ['portable', 'openssl-evp']:
    explicit = copy.deepcopy(producer)
    explicit.update(sha256_backend=backend, sha256_provider_version='portable-header' if backend == 'portable' else 'OpenSSL fixture')
    explicit['actual_libcrypto'] = None if backend == 'portable' else {
        'exists': True, 'path': '/lib/libcrypto.so', 'resolved_path': '/lib/libcrypto.so.1.1',
        'bytes': 2832848, 'sha256': 'e' * 64, 'source': 'dladdr', 'provider_version': 'OpenSSL fixture',
    }
    pinned = stream.stable_producer_identity(explicit)
    assert pinned != reference, 'An explicit new backend cannot silently downgrade to legacy identity'
    if backend == 'openssl-evp':
        prelaunch = copy.deepcopy(explicit)
        prelaunch['actual_libcrypto']['source'] = 'ldd'
        prelaunch['actual_libcrypto']['wall_seconds'] = 5.
        assert stream.stable_producer_identity(prelaunch) == pinned
        for name, value in [('resolved_path', '/other/libcrypto.so.1.1'), ('bytes', 1), ('sha256', 'f' * 64),
                            ('provider_version', 'different'), ('exists', False), ('source', 'prefix-guess')]:
            changed = copy.deepcopy(explicit)
            changed['actual_libcrypto'][name] = value
            try:
                actual = stream.stable_producer_identity(changed)
            except ValueError:
                continue
            assert actual != pinned, name
    for missing in ['sha256_backend', 'sha256_provider_version', 'actual_libcrypto']:
        changed = copy.deepcopy(explicit)
        del changed[missing]
        try:
            actual = stream.stable_producer_identity(changed)
        except ValueError:
            continue
        assert actual != pinned, missing
print('PASS: stable source/binary/build/PETSc and explicit optional crypto identities; missing or mutated provider evidence rejected')
