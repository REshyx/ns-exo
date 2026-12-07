#!/usr/bin/env python3
"""Freeze a clean ns-exo commit and its catalogued inputs in a campaign clone."""

import argparse
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


def git(root, *arguments):
    process = subprocess.run(['git', *arguments], cwd=root, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if process.returncode:
        raise RuntimeError(process.stderr.strip() or 'Git command failed')
    return process.stdout.strip()


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def state(root):
    return {'commit': git(root, 'rev-parse', 'HEAD'),
            'status': git(root, 'status', '--porcelain', '--untracked-files=normal')}


def contained(root, relative):
    relative = Path(relative)
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Catalog paths must stay inside the project: ' + str(relative))
    path = root / relative
    path.resolve().relative_to(root.resolve())
    return path


def freeze(source, destination, catalog_relative='geometry/catalog.json'):
    source = source.resolve()
    destination = destination.resolve()
    before = state(source)
    if before['status']:
        raise ValueError('Freeze requires a clean committed source checkout')
    catalog_path = contained(source, catalog_relative)
    if destination.exists():
        raise FileExistsError('Campaign destination already exists: ' + str(destination))
    destination.parent.mkdir(parents=True, exist_ok=True)
    process = subprocess.run(['git', 'clone', '--no-hardlinks', '--no-checkout',
                              str(source), str(destination)], text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if process.returncode:
        raise RuntimeError('Clone failed: ' + process.stderr.strip())
    git(destination, 'checkout', before['commit'])
    catalog = json.loads(catalog_path.read_text(encoding='utf-8-sig'))
    inputs = []
    for entry in catalog['files']:
        origin = contained(source, entry['file'])
        target = contained(destination, entry['file'])
        expected = entry['sha256'].lower()
        if not origin.is_file() or digest(origin) != expected:
            raise ValueError('Source input does not match its catalog: ' + entry['file'])
        copied = not target.is_file()
        if copied:
            target.parent.mkdir(parents=True, exist_ok=True)
            # Copy bytes rather than sharing mutable hardlinks with the development checkout.
            shutil.copy2(origin, target)
        if digest(target) != expected:
            raise ValueError('Frozen input does not match its catalog: ' + entry['file'])
        inputs.append({'path': entry['file'], 'sha256': expected,
                       'bytes': target.stat().st_size, 'copied_missing_input': copied})
    if state(source) != before:
        raise ValueError('Source changed during freeze; this clone is not ready for a campaign')
    after = state(destination)
    if after['commit'] != before['commit'] or after['status']:
        raise ValueError('Frozen checkout is not clean at the selected commit')
    receipt = {'schema_version': 1,
               'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
               'source_checkout': str(source), 'campaign_checkout': str(destination),
               'source_commit': before['commit'], 'clean': True,
               'catalog': str(Path(catalog_relative)),
               'catalog_sha256': digest(catalog_path), 'inputs': inputs,
               'scope': 'fresh source and frozen inputs; no historical runs or binaries copied'}
    output = destination / 'build/ddconf-freeze.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--catalog', default='geometry/catalog.json',
                        help='Project-relative versioned input catalog for this campaign')
    args = parser.parse_args()
    try:
        receipt = freeze(args.source, args.destination, args.catalog)
    except (OSError, ValueError, RuntimeError) as error:
        print('Freeze failed: ' + str(error), file=sys.stderr)
        return 1
    print(json.dumps({'checkout': receipt['campaign_checkout'],
                      'source_commit': receipt['source_commit'],
                      'catalogued_inputs': len(receipt['inputs'])}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
