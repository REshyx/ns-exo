#!/usr/bin/env python3
"""Exercise immutable input copies, dirty-source refusal and no-overwrite behavior."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile

module_path = Path(__file__).resolve().parents[1] / 'experiments/ddconf/freeze.py'
spec = importlib.util.spec_from_file_location('ddconf_freeze', module_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def command(root, *args):
    subprocess.run(['git', *args], cwd=root, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


with tempfile.TemporaryDirectory(prefix='ddconf-freeze-') as temporary:
    base = Path(temporary)
    source = base / 'source'
    source.mkdir()
    command(source, 'init')
    command(source, 'config', 'user.name', 'Freeze check')
    command(source, 'config', 'user.email', 'freeze-check@example.invalid')
    (source / 'geometry').mkdir()
    (source / '.gitignore').write_text('/geometry/input.e\n/build/\n')
    original = b'independent input bytes\n'
    (source / 'geometry/input.e').write_bytes(original)
    catalog = {'files': [{'file': 'geometry/input.e',
                          'sha256': hashlib.sha256(original).hexdigest()}]}
    (source / 'geometry/catalog.json').write_text(json.dumps(catalog))
    command(source, 'add', '.')
    command(source, 'commit', '-m', 'Fixture')
    destination = base / 'campaign'
    receipt = module.freeze(source, destination)
    assert receipt['clean'] and receipt['inputs'][0]['copied_missing_input']
    assert (destination / 'geometry/input.e').read_bytes() == original
    (source / 'geometry/input.e').write_bytes(b'changed development input')
    assert (destination / 'geometry/input.e').read_bytes() == original
    try:
        module.freeze(source, destination)
    except FileExistsError:
        pass
    else:
        raise AssertionError('Existing campaign was overwritten')
    (source / 'geometry/input.e').write_bytes(original)
    extra = b'fresh generated large-case fixture\n'
    (source / 'geometry/generated.e').write_bytes(extra)
    (source / '.gitignore').write_text('/geometry/input.e\n/geometry/generated.e\n/build/\n')
    extended = {'files': catalog['files'] + [{'file':'geometry/generated.e',
                                             'sha256':hashlib.sha256(extra).hexdigest()}]}
    (source / 'geometry/catalog-generated.json').write_text(json.dumps(extended))
    command(source,'add','.gitignore','geometry/catalog-generated.json')
    command(source,'commit','-m','Register generated input catalog')
    generated = base / 'generated-campaign'
    custom = module.freeze(source,generated,'geometry/catalog-generated.json')
    assert custom['catalog'] == 'geometry/catalog-generated.json' and len(custom['inputs']) == 2
    assert (generated/'geometry/generated.e').read_bytes() == extra
    (source/'geometry/generated.e').write_bytes(b'changed generated source')
    assert (generated/'geometry/generated.e').read_bytes() == extra
    (source / 'uncommitted.txt').write_text('dirty')
    try:
        module.freeze(source, base / 'dirty-campaign')
    except ValueError:
        pass
    else:
        raise AssertionError('Dirty source was accepted')
print('PASS frozen inputs are independent; dirty source and overwrite are refused')
