#!/usr/bin/env python3
"""Check strict SHA/provider admission; optional real EVP child evidence."""
import argparse
import copy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'experiments/ddconf'))
import mesh_crypto


def rejected(identity, reports):
    try:
        mesh_crypto.validate_reports(identity, reports)
    except ValueError:
        return
    raise AssertionError('Incomplete or mismatched crypto identity must fail')


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--evp-binary', type=Path)
parser.add_argument('--evp-report', type=Path)
args = parser.parse_args()
assert bool(args.evp_binary) == bool(args.evp_report)
assert mesh_crypto.flags('portable') == ([], [])
assert mesh_crypto.flags('openssl-evp') == (['-DDDCONF_SHA256_OPENSSL=1'], ['-lcrypto', '-ldl'])
portable = {'sha256_backend': 'portable', 'provider_version': 'portable-header', 'actual_libcrypto': None}
report = {'sha256_backend': 'portable', 'sha256_provider_version': 'portable-header', 'actual_libcrypto': None}
assert mesh_crypto.validate_reports(portable, [report])
rejected(portable, [])
rejected(portable, [{}])
for key in ['sha256_backend', 'sha256_provider_version', 'actual_libcrypto']:
    wrong = dict(report); del wrong[key]
    rejected(portable, [wrong])
for key, value in [('sha256_backend', 'openssl-evp'), ('sha256_provider_version', 'unknown'), ('actual_libcrypto', {})]:
    wrong = dict(report); wrong[key] = value
    rejected(portable, [wrong])
if args.evp_binary:
    identity = mesh_crypto.binary_identity(args.evp_binary.resolve(), 'openssl-evp')
    actual = json.loads(args.evp_report.read_text())
    assert mesh_crypto.validate_reports(identity, [actual])
    for key, value in [('exists', False), ('source', 'ldd'), ('path', ''), ('resolved_path', ''),
                       ('resolved_path', '/different/provider/libcrypto.so'), ('sha256', '0' * 64),
                       ('bytes', 0), ('provider_version', 'different library')]:
        wrong = copy.deepcopy(actual); wrong['actual_libcrypto'][key] = value
        rejected(identity, [actual, wrong])
    wrong = copy.deepcopy(actual); wrong['actual_libcrypto'] = None
    rejected(identity, [wrong])
    wrong = copy.deepcopy(actual); wrong['sha256_backend'] = 'portable'
    rejected(identity, [wrong])
print('PASS: explicit macro, default portable, missing evidence, actual dladdr/library/version/hash/bytes rejection')
