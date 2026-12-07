#!/usr/bin/env python3
"""Actual Linux frozen-repository link scan: source links pass, writes reject.

Clones the current committed repository into a private temporary campaign with
real Linux symlinks, retaining all 60 original project aliases. No source link
or output in the user's checkout or frozen remote campaign is changed.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/ddconf'))
import mesh_stream_campaign as campaign


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root)] + list(args), stderr=subprocess.STDOUT)


def rejected(call, message):
    try:
        call()
    except ValueError as exc:
        assert message in str(exc), str(exc)
    else:
        raise AssertionError('Expected rejection: ' + message)


assert sys.platform.startswith('linux'), 'Run real symlink fixtures on Linux/WSL'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--fixture-repository', type=Path, default=ROOT,
                    help='A complete Git object store; Windows shared-clone alternates may be unreadable from WSL')
args = parser.parse_args()
with tempfile.TemporaryDirectory(prefix='ddconf-frozen-links-') as temporary:
    base = Path(temporary)
    tree = base / 'campaign'; tree.mkdir()
    app = tree / 'ns-exo'
    subprocess.run(['git', 'clone', '--quiet', '--no-hardlinks', '--config', 'core.symlinks=true', str(args.fixture_repository), str(app)], check=True)
    original_links = sum(row.startswith(b'120000 ') for row in git(app, 'ls-tree', '-r', '-z', 'HEAD').split(b'\0'))
    assert original_links >= 60, original_links
    outside = base / 'outside'; outside.mkdir()
    payload = outside / 'payload.bin'
    with payload.open('wb') as stream:
        stream.seek(4 * 1024**2 - 1); stream.write(b'x')
    source = app / 'link-fixture'; source.mkdir()
    (source / 'file-input').symlink_to(payload)
    (source / 'directory-input').symlink_to(outside, target_is_directory=True)
    git(app, 'add', 'link-fixture/file-input', 'link-fixture/directory-input')
    git(app, '-c', 'user.name=LinkFixture', '-c', 'user.email=fixture@example.invalid', 'commit', '--quiet', '-m', 'Freeze source link fixture')
    allowed = campaign.tracked_source_links(app)
    assert len(allowed) == original_links + 2
    assert all(row['target_followed'] is False for row in allowed.values())
    before = campaign.tree_bytes(tree, allowed)
    with payload.open('r+b') as stream:
        stream.seek(32 * 1024**2 - 1); stream.write(b'y')
    with (outside / 'new-outside.bin').open('wb') as stream:
        stream.seek(8 * 1024**2 - 1); stream.write(b'z')
    assert campaign.tree_bytes(tree, allowed) == before, 'Outside target bytes must never be scanned or counted'
    runs = app / 'runs'; runs.mkdir(exist_ok=True)
    output_link = runs / 'cache-link'; output_link.symlink_to(outside, target_is_directory=True)
    rejected(lambda: campaign.tree_bytes(tree, allowed), 'output/untracked tree contains a symlink')
    rejected(lambda: campaign.no_link_ancestors(output_link / 'fresh-cache', tree), 'path/ancestor is a symlink')
    output_link.unlink()
    untracked = source / 'new-untracked-input'; untracked.symlink_to(payload)
    rejected(lambda: campaign.tree_bytes(tree, allowed), 'output/untracked tree contains a symlink')
    untracked.unlink()
    changed = source / 'file-input'; changed.unlink(); changed.symlink_to(outside / 'different.bin')
    rejected(lambda: campaign.tree_bytes(tree, allowed), 'Frozen source link changed')
    rejected(lambda: campaign.tracked_source_links(app), 'differs from its pinned Git blob')
    changed.unlink(); changed.write_text('regular replacement')
    rejected(lambda: campaign.tree_bytes(tree, allowed), 'Frozen source link changed')
    changed.unlink(); changed.mkdir()
    rejected(lambda: campaign.tree_bytes(tree, allowed), 'Frozen source link changed')
    changed.rmdir()
    rejected(lambda: campaign.tree_bytes(tree, allowed), 'Frozen source link changed or disappeared')
print('PASS: actual frozen Git clone with >=60 original links; lstat-only body accounting, no outside target scan, output/ancestor/new/changed links rejected')
