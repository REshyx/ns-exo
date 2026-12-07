#!/usr/bin/env python3
"""Prelaunch cache selection: legacy and explicit crypto metadata fixtures.

Tiny files exercise the real identity checks; ldd observations are synthetic.
No MPI, provider loading, netCDF or scheduler operation occurs here.
"""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'experiments/ddconf'))
import mesh_stream_campaign as campaign
stream = campaign.stream


with tempfile.TemporaryDirectory(prefix='ddconf-selected-crypto-') as temporary:
    root = Path(temporary)
    script = root / 'mesh_cache.py'
    driver = root / 'mesh_cache'
    helper = root / 'mesh_crypto.py'
    header = root / 'openssl' / 'evp.h'
    header.parent.mkdir()
    provider = root / 'provider'
    for path in [script, driver, helper, header, provider]:
        path.write_bytes(('synthetic ' + path.name).encode())
    library = dict(stream.fp(provider), exists=True, resolved_path=str(provider), source='ldd', provider_version='OpenSSL fixture')
    petsc = dict(library)
    base = {'passed': True, 'source': {'commit': 'a' * 40}, 'source_files': [stream.fp(script)],
            'binary': stream.fp(driver), 'dependencies': {name: petsc for name in ['petscconf', 'petscvariables', 'libpetsc', 'actual_libpetsc']}}
    args = SimpleNamespace(cache_driver=driver, cache_script=script)
    build_path = root / 'build.json'

    def selected(build, actual=None):
        build_path.write_text(json.dumps(build), encoding='utf-8')
        with patch.object(stream.entry, 'dependency_evidence', return_value={'actual_libpetsc': petsc}), \
                patch.object(campaign.mesh_crypto, 'binary_identity', return_value=actual) as probe:
            result = campaign.selected_cache_producer(args)
            if actual is None:
                probe.assert_not_called()
            else:
                probe.assert_called_once_with(driver.resolve(), build['sha256_backend'])
            return result

    legacy = selected(base)
    assert not any(key in legacy for key in ['sha256_backend', 'sha256_provider_version', 'actual_libcrypto'])
    assert set(stream.stable_producer_identity(legacy)) == {'source_commit', 'probe_binary_sha256', 'build_receipt', 'actual_libpetsc'}
    explicit = copy.deepcopy(base)
    explicit['source_files'].append(stream.fp(helper))
    explicit.update(sha256_backend='openssl-evp', openssl_headers=[stream.fp(header)],
                    crypto={'sha256_backend': 'openssl-evp', 'provider_version': 'OpenSSL fixture', 'actual_libcrypto': library})
    actual = copy.deepcopy(explicit['crypto'])
    result = selected(explicit, actual)
    assert result['actual_libcrypto']['source'] == 'ldd', 'Prelaunch evidence must not be falsely rewritten as dladdr'
    generation = copy.deepcopy(result)
    generation['actual_libcrypto']['source'] = 'dladdr'
    assert stream.stable_producer_identity(result) == stream.stable_producer_identity(generation)
    portable = copy.deepcopy(explicit)
    portable.update(sha256_backend='portable', openssl_headers=[],
                    crypto={'sha256_backend': 'portable', 'provider_version': 'portable-header', 'actual_libcrypto': None})
    assert selected(portable, portable['crypto'])['actual_libcrypto'] is None

    failures = []
    for name in ['sha256_backend', 'crypto', 'openssl_headers']:
        changed = copy.deepcopy(explicit)
        del changed[name]
        failures.append((changed, actual))
    for name, value in [('resolved_path', '/other/provider'), ('sha256', 'f' * 64), ('bytes', 1),
                        ('provider_version', 'OpenSSL other'), ('source', 'dladdr')]:
        changed = copy.deepcopy(actual)
        changed['actual_libcrypto'][name] = value
        failures.append((explicit, changed))
    changed = copy.deepcopy(explicit)
    changed['crypto']['actual_libcrypto']['source'] = 'prefix-guess'
    failures.append((changed, actual))
    for build, observed in failures:
        try:
            selected(build, observed)
        except (ValueError, KeyError, TypeError):
            continue
        raise AssertionError('Missing or mismatched selected crypto evidence accepted')
print('PASS: legacy, portable and EVP selection; ldd/dladdr content identity; 9 missing/mismatched evidence rejections')
