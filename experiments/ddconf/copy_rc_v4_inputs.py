#!/usr/bin/env python3
"""Plan/copy four fixed APP4c inputs into v4; never MPI or register a solver.

Large originals are read only once while copying. New staged files are read
back for verification. Atomic no-overwrite publication links ONLY this new
verified staging inode, then removes its private name. Baseline inputs are
never hardlinked, modified, or pre-hashed. Failed partials are never resumed.
"""
import argparse
import ctypes
import datetime
import errno
import hashlib
import json
import os
from pathlib import Path
import signal
import stat
import sys
import time

BASE = Path('/home/share/nsls_chenrl/ns-exo-port-20261119')
SOURCE = BASE / 'campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo'
PROJECT = BASE / 'ddconf-rc-registered-integrated-v4-dev-20261120/ns-exo'
ASSETS = (
    ('source', 'geometry/patient/cm/clipAndRemeshFine1_red1_cm.e', 'geometry/patient/cm/clipAndRemeshFine1_red1_cm.e',
     975748264, '585d00735179fd10571905bbf3bc0200b178e17a33c5521bfb4f1c92fb1094fe'),
    ('coarse', 'geometry/patient/cm/clipAndRemeshCoarse1_cm.e', 'geometry/patient/cm/clipAndRemeshCoarse1_cm.e',
     13960420, 'e7bc50d6fc0a9740ab7a42ebfe4a4da70e5cd3fa19bd1f06c60b4e9e9b41333c'),
    ('cache', 'runs/ddconf/mesh-inputs/fine1-cache-v9/topology.h5', 'runs/ddconf/mesh-inputs/fine1-rc-v4-001/topology.h5',
     5650099066, '5c05a4cb88362596ccba67b52e931b70e97ecb1f723f977599d433bc1099212b'),
    ('admission', 'runs/ddconf/controls/final-inputs-001/admission.json', 'runs/ddconf/controls/rc-large-inputs-v4-001/admission.json',
     23478, '2d76d741db81fe8b43ed0af6d638aa0516e22172e66ad0f6604a0eef9ba4bc34'),
)
IDENTITY = ('device', 'inode', 'bytes', 'mtime_ns', 'ctime_ns', 'nlink')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def stamp(): return datetime.datetime.now(datetime.timezone.utc).isoformat()


def metadata(path):
    path = Path(path); s = path.stat()
    return {'path': str(path), 'resolved_path': str(path.resolve()), 'device': s.st_dev, 'inode': s.st_ino,
            'bytes': s.st_size, 'mtime_ns': s.st_mtime_ns, 'ctime_ns': s.st_ctime_ns, 'atime_ns': s.st_atime_ns,
            'nlink': s.st_nlink, 'mode': stat.S_IFMT(s.st_mode)}


def unchanged(a, b): return all(a[k] == b[k] for k in IDENTITY)


def no_links(path):
    for p in (Path(path), *Path(path).parents):
        require(not p.is_symlink(), 'Symlink path/ancestor forbidden: ' + str(p))


def descriptor(fd):
    s = os.fstat(fd)
    return {'device': s.st_dev, 'inode': s.st_ino, 'bytes': s.st_size, 'nlink': s.st_nlink,
            'mode': stat.S_IFMT(s.st_mode), 'mtime_ns': s.st_mtime_ns, 'ctime_ns': s.st_ctime_ns}


def digest(path, block_bytes=8 * 1024**2, deadline=float('inf'), private_target=False):
    before = metadata(path); h = hashlib.sha256(); count = 0
    with Path(path).open('rb', buffering=0) as src:
        fd_before = descriptor(src.fileno())
        identity = ('device', 'inode', 'bytes', 'nlink', 'mode')
        require(fd_before['mode'] == stat.S_IFREG and all(fd_before[k] == before[k] for k in identity), 'Readback descriptor/path identity differs')
        while count < before['bytes']:
            require(time.monotonic() < deadline, 'Copy deadline during target verification')
            block = src.read(min(block_bytes, before['bytes'] - count))
            require(block, 'Short target verification read')
            h.update(block); count += len(block)
        require(not src.read(1), 'Target grew during verification')
        fd_after = descriptor(src.fileno())
        require(all(fd_before[k] == fd_after[k] for k in identity), 'Readback descriptor identity/length/type changed')
    after = metadata(path)
    require(all(fd_after[k] == after[k] for k in identity), 'Readback path no longer names the verified descriptor')
    if not private_target:
        require(unchanged(before, after), 'File metadata changed during verification')
    return dict(after, sha256=h.hexdigest(), payload_bytes_read=count,
                readback_descriptor_before=fd_before, readback_descriptor_after=fd_after,
                path_metadata_before=before,
                private_target_timestamp_policy='diagnostic only; same descriptor, regular type, complete length and expected SHA are mandatory' if private_target else 'strict existing-file metadata',
                observed_time_drift={k: {'before': before[k], 'after': after[k]} for k in ('mtime_ns', 'ctime_ns') if before[k] != after[k]})


def small(path):
    require(0 < Path(path).stat().st_size <= 1024**2, 'Small metadata/input limit exceeded')
    return digest(path, 1024**2)


def save(path, value):
    with Path(path).open('xb') as out:
        out.write((json.dumps(value, indent=2, allow_nan=False) + '\n').encode())


def read(path):
    require(0 < Path(path).stat().st_size <= 4 * 1024**2, 'Bounded copy metadata required')
    with Path(path).open('rb') as src: raw = src.read(4 * 1024**2 + 1)
    require(len(raw) <= 4 * 1024**2, 'Copy metadata grew beyond limit')
    def unique(pairs):
        result = {}
        for k, v in pairs:
            require(k not in result, 'Duplicate copy JSON key'); result[k] = v
        return result
    return json.loads(raw, object_pairs_hook=unique)


def make_plan(source=SOURCE, project=PROJECT):
    source, project = Path(source).resolve(), Path(project).resolve()
    require(source == SOURCE.resolve() and project == PROJECT.resolve(), 'Only fixed APP4c to v4 roots are supported')
    admission = source / ASSETS[-1][1]
    proof = small(admission)
    require(proof['bytes'] == ASSETS[-1][3] and proof['sha256'] == ASSETS[-1][4], 'Original common admission changed')
    data = read(admission)
    require(data['verification']['reader_ranks'] == [128, 256] and data['passed'] is True, 'Actual common geometry proof required')
    rows = []
    for name, old, new, size, sha in ASSETS:
        origin, target = source / old, project / new
        no_links(origin); no_links(target)
        require(origin.is_file() and origin.stat().st_size == size, 'Fixed source missing or byte size differs: ' + name)
        rows.append({'name': name, 'source': str(origin), 'target': str(target), 'bytes': size, 'sha256': sha,
                     'source_metadata': metadata(origin), 'target_exists': os.path.lexists(target)})
    bc = read(project / 'cases/boundary/cl-paper/boundary.json')
    relatives = ['cases/boundary/cl-paper/boundary.json', 'geometry/patient/cm/centerline_graph.txt']
    relatives += ['cases/boundary/cl-paper/' + row['scale_file'] for row in bc['inlets']]
    relatives += ['cases/boundary/cl-paper/' + bc['outlet']['parameters']]
    reused = []
    for name in relatives:
        a, b = small(source / name), small(project / name)
        require(all(a[k] == b[k] for k in ('bytes', 'sha256')), 'Existing small BC/CL input differs: ' + name)
        reused.append({'source': a, 'target': b, 'same_bytes_SHA256': True})
    return {'schema_version': 1, 'kind': 'ns_exo_rc_v4_input_copy_plan', 'status': 'plan-only', 'created_utc': stamp(),
            'source_root': str(source), 'project': str(project), 'assets': rows, 'reused_small_inputs': reused,
            'source_large_payloads_prehashed': False, 'copy_policy': 'independent-staging-stream-SHA256-target-readback-no-overwrite-v1',
            'large_geometry_generated': False, 'new_MPI': 0, 'scheduler_submitted': False,
            'capacity_qualified': False, 'PDE_qualified': False, 'performance_qualified': False}


def validate_plan(plan):
    require(plan.get('kind') == 'ns_exo_rc_v4_input_copy_plan' and plan.get('schema_version') == 1, 'Wrong copy plan')
    require(Path(plan['source_root']).resolve() == SOURCE.resolve() and Path(plan['project']).resolve() == PROJECT.resolve(), 'Copy roots differ')
    require(len(plan['assets']) == len(ASSETS), 'Only four fixed input assets may be copied')
    for row, (name, origin, target, size, sha) in zip(plan['assets'], ASSETS):
        require((row['name'], row['source'], row['target'], row['bytes'], row['sha256']) ==
                (name, str(SOURCE / origin), str(PROJECT / target), size, sha), 'Fixed asset identity/path differs')


def stream_copy(source, target, expected_bytes, block_bytes, deadline, progress):
    h = hashlib.sha256(); read_bytes = written_bytes = 0
    with Path(source).open('rb', buffering=0) as src, os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb', buffering=0) as dst:
        while read_bytes < expected_bytes:
            require(time.monotonic() < deadline, 'Copy deadline during source stream')
            block = src.read(min(block_bytes, expected_bytes - read_bytes))
            require(block, 'Source ended before expected bytes')
            read_bytes += len(block); h.update(block); view = memoryview(block)
            while view:
                n = dst.write(view); require(n and n > 0, 'Short target write'); view = view[n:]; written_bytes += n
            progress(read_bytes, written_bytes, h.hexdigest())
        require(not src.read(1), 'Source is larger than fixed expected bytes')
        os.fsync(dst.fileno())
    return {'source_payload_bytes_read': read_bytes, 'target_payload_bytes_written': written_bytes, 'stream_sha256': h.hexdigest()}


def publish_new(partial, target):
    """Atomic no-overwrite: never use ordinary rename or link an original."""
    if os.name == 'posix':
        libc = ctypes.CDLL(None, use_errno=True)
        rename = getattr(libc, 'renameat2', None)
        if rename is not None:
            rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
            rename.restype = ctypes.c_int
            code = rename(-100, os.fsencode(partial), -100, os.fsencode(target), 1)  # AT_FDCWD, RENAME_NOREPLACE
            if code == 0:
                return {'backend': 'renameat2_RENAME_NOREPLACE', 'private_stage_removed': True}
            number = ctypes.get_errno()
            if number not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP, errno.ENOTSUP):
                raise OSError(number, os.strerror(number), str(target))
    os.link(partial, target, follow_symlinks=False)
    return {'backend': 'own_verified_stage_link_noreplace', 'private_stage_removed': False,
            'scope': 'Temporary alias of new output only; no baseline inode is linked'}


def copy_one(asset, partial, block_bytes, deadline, progress=lambda *_: None, reuse=None):
    source, target = Path(asset['source']), Path(asset['target'])
    result = {'name': asset['name'], 'source': str(source), 'target': str(target), 'expected_bytes': asset['bytes'],
              'expected_sha256': asset['sha256'], 'passed': False, 'published': False, 'failed_partials_resumed': False}
    try:
        no_links(source); no_links(target); no_links(partial)
        before = metadata(source); result['source_before'] = before
        require(before['bytes'] == asset['bytes'], 'Source size differs')
        require(time.monotonic() < deadline, 'Copy deadline before source open')
        if os.path.lexists(target):
            require(reuse and reuse.get('passed') is True and reuse.get('published') is True and
                    reuse.get('source') == str(source) and reuse.get('target') == str(target) and
                    reuse.get('expected_sha256') == asset['sha256'], 'Existing target requires an explicit completed copy receipt')
            observed = metadata(target)
            require(unchanged(observed, reuse['target_after']), 'Previously copied target metadata changed')
            require((observed['device'], observed['inode']) != (before['device'], before['inode']), 'Target aliases original source inode')
            checked = digest(target, block_bytes, deadline)
            require(checked['bytes'] == asset['bytes'] and checked['sha256'] == asset['sha256'] and checked['nlink'] == 1, 'Reused target verification failed')
            result.update(reused_completed_target=True, source_payload_bytes_read=0, target_payload_bytes_written=0,
                          target_readback=checked, target_after=metadata(target), published=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            require(not partial.exists(), 'Fresh private partial path required')
            result['partial_path'] = str(partial)
            stream = stream_copy(source, partial, asset['bytes'], block_bytes, deadline, progress)
            result.update(stream)
            require(stream['stream_sha256'] == asset['sha256'], 'Source stream SHA256 differs from fixed input')
            after = metadata(source); result['source_after_stream'] = after
            require(unchanged(before, after), 'Original source inode/nlink/mtime/ctime changed during copy')
            checked = digest(partial, block_bytes, deadline, private_target=True); result['target_readback'] = checked
            require(checked['bytes'] == asset['bytes'] and checked['sha256'] == asset['sha256'], 'New target readback failed')
            require((checked['device'], checked['inode']) != (before['device'], before['inode']) and checked['nlink'] == 1, 'Independent new staging inode required')
            require(time.monotonic() < deadline, 'Copy deadline before publication')
            no_links(target)
            # Atomic EEXIST protection. This is a link of OUR NEW verified inode,
            # never a link of any original baseline file. No os.rename overwrite.
            publication = publish_new(partial, target)
            result['atomic_publication'] = publication
            result['published'] = True
            actual = metadata(target)
            require((actual['device'], actual['inode']) == (checked['device'], checked['inode']), 'Published inode differs from verified staging')
            if not publication['private_stage_removed']: partial.unlink()
            result['successful_private_stage_cleanup'] = {'path': str(partial), 'removed_after_verified_publication': True}
            result['target_after'] = metadata(target)
            require(result['target_after']['nlink'] == 1, 'Published target retains an unexpected alias')
        result['source_after'] = metadata(source)
        require(unchanged(before, result['source_after']), 'Original source metadata changed')
        result['passed'] = True
    except BaseException as error:
        result['error'] = type(error).__name__ + ': ' + str(error)
        if partial.exists(): result['retained_partial'] = metadata(partial)
        try: result['source_after_failure'] = metadata(source)
        except OSError as failure: result['source_after_failure_error'] = str(failure)
    return result


def execute(args):
    plan_record = small(args.plan)
    require(plan_record['sha256'] == args.plan_sha256, 'Reviewed copy-plan SHA256 differs')
    plan = read(args.plan); validate_plan(plan)
    out = args.output.absolute(); no_links(out)
    require(not out.exists() and out.resolve().is_relative_to(PROJECT / 'runs'), 'Fresh attempt below v4 runs required')
    require(1 <= args.buffer_mib <= 64 and 60 <= args.deadline_seconds <= 7200, 'Explicit bounded buffer/deadline required')
    reused = {}; reuse_fp = None
    if args.reuse_receipt:
        reuse_fp = small(args.reuse_receipt); prior = read(args.reuse_receipt)
        require(prior.get('kind') == 'ns_exo_rc_v4_input_copy_receipt' and prior.get('source_root') == str(SOURCE) and prior.get('project') == str(PROJECT), 'Foreign prior copy receipt')
        reused = {row['name']: row for row in prior['assets'] if row.get('passed') is True and row.get('published') is True}
    for row in plan['assets']:
        no_links(row['source']); no_links(row['target'])
        require(unchanged(row['source_metadata'], metadata(row['source'])), 'Source stat differs from reviewed plan: ' + row['name'])
        require(not os.path.lexists(row['target']) or row['name'] in reused, 'Existing target is not explicitly reusable')
    for row in plan['reused_small_inputs']:
        for side in ('source', 'target'):
            actual = small(row[side]['path']); require(all(actual[k] == row[side][k] for k in ('bytes', 'sha256')), 'Small BC/CL content changed')
    out.mkdir(parents=True)
    receipt = {'schema_version': 1, 'kind': 'ns_exo_rc_v4_input_copy_receipt', 'passed': False, 'started_utc': stamp(),
               'source_root': str(SOURCE), 'project': str(PROJECT), 'plan': plan_record, 'source_code': small(__file__),
               'python': sys.version, 'buffer_mib': args.buffer_mib, 'deadline_seconds': args.deadline_seconds,
               'reuse_receipt': reuse_fp, 'assets': [], 'baseline_hardlinks_created': 0,
               'capacity_qualified': False, 'PDE_qualified': False, 'performance_qualified': False,
               'scope': 'Input-byte materialization only; normal cache_case/public gates retain their own unskipped hashes'}
    save(out / 'started.json', receipt)
    started = time.monotonic(); deadline = started + args.deadline_seconds
    def stop(number, _frame): raise InterruptedError('Input copy signal ' + str(number))
    old = {n: signal.signal(n, stop) for n in (signal.SIGTERM, signal.SIGINT, signal.SIGALRM)}
    signal.setitimer(signal.ITIMER_REAL, args.deadline_seconds)
    try:
        with (out / 'progress.jsonl').open('x', buffering=1) as journal:
            last = [0.0]
            for asset in plan['assets']:
                def progress(read_bytes, written_bytes, prefix_sha):
                    if time.monotonic() - last[0] >= 30:
                        journal.write(json.dumps({'utc': stamp(), 'asset': asset['name'], 'source_bytes_read': read_bytes,
                                                 'target_bytes_written': written_bytes, 'prefix_sha256_only': prefix_sha}) + '\n')
                        last[0] = time.monotonic()
                row = copy_one(asset, out / (asset['name'] + '.partial'), args.buffer_mib * 1024**2, deadline, progress, reused.get(asset['name']))
                save(out / (asset['name'] + '-result.json'), row); receipt['assets'].append(row)
                if not row['passed']: break
        receipt['passed'] = len(receipt['assets']) == len(ASSETS) and all(row['passed'] for row in receipt['assets'])
    except BaseException as error: receipt['error'] = type(error).__name__ + ': ' + str(error)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        for n, handler in old.items(): signal.signal(n, handler)
        receipt['wall_seconds'] = time.monotonic() - started; receipt['finished_utc'] = stamp()
        receipt['not_attempted_assets'] = [row['name'] for row in plan['assets'][len(receipt['assets']):]]
        save(out / 'copy-receipt.json', receipt)
    print(json.dumps({'passed': receipt['passed'], 'receipt': str(out / 'copy-receipt.json'), 'assets_attempted': len(receipt['assets'])}))
    return 0 if receipt['passed'] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__); sub = parser.add_subparsers(dest='action', required=True)
    p = sub.add_parser('plan'); p.add_argument('--source-root', type=Path, default=SOURCE); p.add_argument('--project', type=Path, default=PROJECT); p.add_argument('--output', type=Path, required=True)
    p = sub.add_parser('copy'); p.add_argument('--plan', type=Path, required=True); p.add_argument('--plan-sha256', required=True); p.add_argument('--output', type=Path, required=True)
    p.add_argument('--buffer-mib', type=int, default=8); p.add_argument('--deadline-seconds', type=int, default=1800); p.add_argument('--reuse-receipt', type=Path)
    args = parser.parse_args()
    if args.action == 'plan':
        result = make_plan(args.source_root, args.project); save(args.output, result)
        print(json.dumps({'status': 'plan-only', 'output': str(args.output), 'large_payload_bytes_read': 0})); return 0
    return execute(args)


if __name__ == '__main__': raise SystemExit(main())
