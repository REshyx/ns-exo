"""Explicit optional SHA backend identity; no mesh payloads or scheduler calls."""
import ctypes
import hashlib
from pathlib import Path
import re
import shlex
import subprocess

BACKENDS = ('portable', 'openssl-evp')


def flags(backend):
    if backend not in BACKENDS:
        raise ValueError('SHA256 backend must be explicitly portable or openssl-evp')
    # Compiler -D plus the macro DDCONF... is three consecutive Ds.
    return (['-DDDCONF_SHA256_OPENSSL=1'], ['-lcrypto', '-ldl']) if backend == 'openssl-evp' else ([], [])


def fingerprint(path, source=None):
    path = Path(path).absolute()
    resolved = path.resolve(strict=True)
    sha = hashlib.sha256()
    with resolved.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            sha.update(block)
    result = {'exists': True, 'path': str(path), 'resolved_path': str(resolved),
              'bytes': resolved.stat().st_size, 'sha256': sha.hexdigest()}
    if source:
        result['source'] = source
    return result


def header_fingerprints(compiler, backend):
    if backend == 'portable':
        return []
    define, _ = flags(backend)
    command = list(compiler) + define + ['-M', '-x', 'c++', '-']
    process = subprocess.run(command, input='#include <openssl/evp.h>\n#include <openssl/crypto.h>\n',
                             text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    if process.returncode or ':' not in process.stdout:
        raise ValueError('Cannot identify actual OpenSSL headers: ' + process.stderr[-2000:])
    return dependency_header_fingerprints(process.stdout)


def dependency_header_fingerprints(dependency_text):
    """Use the actual compiler's -MD output when a build goes through make."""
    if ':' not in dependency_text:
        raise ValueError('OpenSSL compiler dependency output is missing its target')
    dependencies = shlex.split(dependency_text.split(':', 1)[1].replace('\\\n', ' '))
    paths = sorted({Path(item).resolve(strict=True) for item in dependencies if 'openssl' in Path(item).parts})
    if not paths or not any(path.name == 'evp.h' for path in paths):
        raise ValueError('Compiler did not resolve the requested OpenSSL EVP headers')
    return [fingerprint(path, 'compiler-dependency') for path in paths]


def binary_identity(binary, backend):
    flags(backend)
    process = subprocess.run(['ldd', str(binary)], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
    if process.returncode:
        raise ValueError('Cannot inspect SHA256 backend runtime dependencies: ' + process.stdout[-2000:])
    result = {'sha256_backend': backend, 'actual_libcrypto': None, 'provider_version': 'portable-header',
              'ldd': {'argv': ['ldd', str(binary)], 'returncode': process.returncode, 'stdout': process.stdout}}
    if backend == 'portable':
        return result
    matches = []
    for line in process.stdout.splitlines():
        if re.match(r'\s*libcrypto\S*\s+=>', line):
            match = re.search(r'=>\s+(\S+)', line)
            if not match or not Path(match.group(1)).is_file():
                raise ValueError('Actual libcrypto is missing in ldd')
            matches.append(match.group(1))
    if len(matches) != 1:
        raise ValueError('Explicit EVP backend requires exactly one shared libcrypto in ldd')
    actual = fingerprint(matches[0], 'ldd')
    library = ctypes.CDLL(actual['resolved_path'])
    version = library.OpenSSL_version
    version.argtypes, version.restype = [ctypes.c_int], ctypes.c_char_p
    text = version(0)
    if not text:
        raise ValueError('Actual libcrypto returned no provider version')
    actual['provider_version'] = text.decode('utf-8', errors='strict')
    result.update(actual_libcrypto=actual, provider_version=actual['provider_version'])
    return result


def verify_build_identity(identity):
    backend = identity['sha256_backend']
    flags(backend)
    if 'actual_libcrypto' not in identity or not identity.get('provider_version'):
        raise ValueError('Explicit SHA build provider fields are missing')
    if backend == 'portable' and identity['actual_libcrypto'] is not None:
        raise ValueError('Portable SHA build must explicitly record a null EVP provider')
    if backend == 'openssl-evp':
        expected = identity['actual_libcrypto']
        actual = fingerprint(expected['path'])
        if any(actual.get(key) != expected.get(key) for key in ['bytes', 'sha256', 'resolved_path']):
            raise ValueError('Built libcrypto changed after the explicit EVP build')


def validate_reports(identity, reports):
    """Require actual child dladdr fingerprints to match the selected build."""
    if not reports:
        raise ValueError('Actual SHA backend reports are missing')
    verify_build_identity(identity)
    backend = identity['sha256_backend']
    for report in reports:
        if 'actual_libcrypto' not in report:
            raise ValueError('Actual child crypto provider field is missing; portable must record null explicitly')
        if report.get('sha256_backend') != backend or report.get('sha256_provider_version') != identity['provider_version']:
            raise ValueError('Actual child SHA256 backend/provider differs from its build')
        actual = report.get('actual_libcrypto')
        if backend == 'portable':
            if actual is not None:
                raise ValueError('Portable SHA backend must not claim an EVP provider')
        else:
            expected = identity['actual_libcrypto']
            if (not isinstance(actual, dict) or actual.get('exists') is not True or actual.get('source') != 'dladdr' or
                    not isinstance(actual.get('path'), str) or not actual['path'] or
                    not isinstance(actual.get('resolved_path'), str) or not Path(actual['resolved_path']).is_absolute()):
                raise ValueError('Actual child libcrypto requires a loaded-provider dladdr fingerprint')
            if any(actual.get(key) != expected.get(key) for key in ['bytes', 'sha256', 'provider_version', 'resolved_path']):
                raise ValueError('Actual child libcrypto differs from the built provider')
    return True
