"""Strict EVP O2 build/actual-child checks for the new small utility gate.

No legacy/default inference. Existing frozen portable experiments keep their
original controller. Source/build ldd and actual-child dladdr are distinct roles.
"""
import hashlib
import json
from pathlib import Path
import re
import shlex


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(Path(path).read_text())


def fp(path):
    path = Path(path)
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1048576), b''):
            h.update(block)
    return {'path': str(path.resolve()), 'bytes': path.stat().st_size, 'sha256': h.hexdigest()}


def library(value, expected_source):
    require(isinstance(value, dict) and value.get('exists') is True and value.get('source') == expected_source,
            'Crypto provider must have an explicit ' + expected_source + ' identity')
    require(isinstance(value.get('path'), str) and isinstance(value.get('resolved_path'), str) and
            isinstance(value.get('provider_version'), str) and bool(value['provider_version']) and
            type(value.get('bytes')) is int and value['bytes'] > 0 and
            re.fullmatch('[0-9a-f]{64}', str(value.get('sha256', ''))) is not None, 'Crypto provider identity is incomplete')
    raw, resolved = Path(value['path']), Path(value['resolved_path'])
    require(raw.is_absolute() and raw.is_file() and resolved.is_absolute() and resolved.is_file() and
            str(raw.resolve()) == value['resolved_path'] and str(resolved.resolve()) == value['resolved_path'],
            'Crypto provider raw/resolved file paths differ or disappeared')
    current = fp(raw)
    require(all(current[key] == value[key] for key in ('bytes', 'sha256')), 'Crypto provider current file differs from captured bytes/SHA')
    return {key: value[key] for key in ('resolved_path', 'bytes', 'sha256', 'provider_version')}


def child(report, expected):
    require(isinstance(report, dict) and report.get('sha256_backend') == 'openssl-evp' and
            report.get('sha256_provider_version') == expected['provider_version'], 'Actual child SHA backend/version was not explicitly observed')
    actual = library(report.get('actual_libcrypto'), 'dladdr')
    require(actual == expected, 'Actual child libcrypto differs from its build')
    return actual


def build(path, kind):
    path = Path(path)
    data = read(path)
    require(data.get('kind') == kind and data.get('passed') is True and data.get('source', {}).get('clean') is True and
            data.get('sha256_backend') == 'openssl-evp' and data.get('crypto_error') is None,
            'This new gate requires a clean, explicit EVP build receipt')
    binary = fp(data['binary']['path'])
    require(all(binary[key] == data['binary'][key] for key in ('bytes', 'sha256')), 'Utility binary changed')
    formats = [item for item in data.get('source_files', []) if Path(item.get('path', '')).name == 'mesh_stream_format.hxx']
    require(len(formats) == 1 and formats[0].get('sha256') == '5673d48f2c0d41c8a85dbddbc66ed17b00f33c9f61d852fa7002065d60a27479' and
            fp(formats[0]['path'])['sha256'] == formats[0]['sha256'], 'Utility format differs from the independently reviewed checked-stack header')
    crypto = data.get('crypto', {})
    require(crypto.get('sha256_backend') == 'openssl-evp', 'Build crypto backend is missing')
    expected = library(crypto.get('actual_libcrypto'), 'ldd')
    require(crypto.get('provider_version') == expected['provider_version'], 'Build crypto provider version is inconsistent')
    ldd = crypto.get('ldd', {})
    text = str(ldd.get('stdout', ldd.get('output', '')))
    paths = re.findall(r'^\s*libcrypto\S*\s+=>\s+(/\S+)', text, re.M)
    require(len(paths) == 1 and str(Path(paths[0]).resolve()) == expected['resolved_path'], 'Build ldd does not identify exactly this libcrypto')
    commands = [data['command']]
    if kind == 'ns_exo_mesh_cache_build':
        log = path.parent / 'build.log'
        commands = [shlex.split(line) for line in log.read_text().splitlines() if 'mesh_cache.cxx' in line and ' -o ' in line]
        require(len(commands) == 1, 'Cannot identify actual cache compiler command')
    for command in commands:
        levels = [token for token in command if re.fullmatch('-O(?:[0-3]|g|s|z|fast)', token)]
        require(levels and levels[-1] == '-O2' and not any(token in command for token in ('-Ofast', '-ffast-math', '-funsafe-math-optimizations')),
                'Utility must use explicit O2 without fast-math')
    if kind == 'ns_exo_mesh_stream_build':
        require(data.get('optimization_level') == 'O2', 'Validator optimization level is missing')
        identity = data.get('actual_driver_crypto', {})
        require(identity.get('schema_version') == 1 and identity.get('kind') == 'ns_exo_mesh_stream_driver_identity', 'Build lacks actual validator child identity')
        child(identity, expected)
    return {'build': fp(path), 'binary': binary, 'provider': expected, 'kind': kind}


def cache_group(path, proof):
    path = Path(path)
    group = read(path)
    reports = group.get('execution', {}).get('driver_reports')
    require(group.get('passed') is True and type(group.get('ranks')) is int and isinstance(reports, list) and
            len(reports) == group['ranks'] and sorted(report.get('rank', -1) for report in reports) == list(range(group['ranks'])),
            'Actual cache rank crypto reports are incomplete')
    for report in reports:
        require(report.get('schema_version') == 1 and report.get('passed') is True, 'Invalid actual cache driver report')
        child(report, proof['provider'])
    child(group.get('producer', {}), proof['provider'])
    return {'path': str(path), 'ranks': group['ranks'], 'passed': True, 'provider': proof['provider'], 'scope': 'every actual MPI child dladdr matches build ldd'}


def validator_operation(directory, proof):
    directory = Path(directory)
    driver, resource = read(directory / 'driver-result.json'), read(directory / 'resource.json')
    require(driver.get('schema_version') == 1 and driver.get('contract') == 'ddconf-mesh-stream-v1' and driver.get('passed') is True,
            'Validator successful operation record is missing')
    require(resource.get('passed') is True, 'Validator resource completion is missing')
    child(driver, proof['provider'])
    child(resource, proof['provider'])
    return {'directory': str(directory), 'passed': True, 'provider': proof['provider'], 'scope': 'actual operation driver-result and resource dladdr match build ldd'}
