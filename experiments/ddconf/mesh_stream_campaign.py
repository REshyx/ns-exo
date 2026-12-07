#!/usr/bin/env python3
"""Preview or execute one-allocation cache preparation/read proof; never submit.

Preparation builds the raw oracle and source DMPlex at most once. Reader actions
reuse the prepared source/prewrite canonical files and create a fresh admission.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import socket
import stat
import subprocess
import sys
import time

import input_audit
import mesh_crypto
import mesh_stream as stream

ROOT = Path(__file__).resolve().parents[2]


def below(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def metadata(path):
    reader = input_audit.Exodus(path)
    try:
        d = reader.dimensions
        sides = d.get('num_side_sets', 0)
        names = reader.names('ss_names') if reader.variable('ss_names', optional=True) else [''] * sides
        stream.require(len(names) == sides, 'SideSet name table mismatch')
        sizes = [d['num_side_ss' + str(k)] for k in range(1, sides + 1)]
        blocks = [d['num_el_in_blk' + str(k)] for k in range(1, d.get('num_el_blk', 0) + 1)]
        for k in range(1, len(blocks) + 1):
            stream.require(d['num_nod_per_el' + str(k)] == 4, 'Only TET4 resource models are supported')
        stream.require(d.get('num_dim') == 3 and sum(blocks) == d.get('num_elem'), 'Invalid TET4 header')
        return {'nodes': d['num_nodes'], 'tetrahedra': d['num_elem'], 'side_members': sum(sizes),
                'named_side_members': sum(size for size, name in zip(sizes, names) if name and name != 'Face Sets'),
                'nodeset_members': sum(d['num_nod_ns' + str(k)] for k in range(1, d.get('num_node_sets', 0) + 1)),
                'side_sets': sides, 'side_sizes': sizes, 'block_sizes': blocks,
                'header_values_read': dict(reader.reads)}
    finally:
        reader.close()


def merge_extra(records, width, buffer_mib):
    # Worst-case all records route to one bucket. Each intermediate merge pass
    # is retained until successful canonical verification. Initial/final copies
    # are accounted separately. This never assumes a uniform FNV distribution.
    runs = (records + max(1, buffer_mib * 1024**2 // width) - 1) // max(1, buffer_mib * 1024**2 // width)
    passes = 0
    while runs > 32:
        passes += 1
        runs = (runs + 31) // 32
    return passes * records * width


def byte_model(header, buffer_mib=256, observed=None, euler_characteristic=None):
    n, t, s, named, nodesets = (header[k] for k in ['nodes', 'tetrahedra', 'side_members', 'named_side_members', 'nodeset_members'])
    candidate_e, incidences = n + 11 * t, 4 * t
    source_labels = t + s + named + nodesets
    c0 = 104 * candidate_e + 128 * incidences + 120 * source_labels

    def scenario(entities, counts, basis):
        labels = 2 * entities + source_labels
        r = 104 * entities + 128 * incidences + 120 * labels
        builtin = 240 * entities
        side = 32 * s
        oracle_extra = (merge_extra(candidate_e, 104, buffer_mib) + merge_extra(incidences, 128, buffer_mib) +
                        merge_extra(labels, 120, buffer_mib) + merge_extra(s, 32, buffer_mib))
        sorter_extra = sum(merge_extra(count, width, buffer_mib) for count, width in [(entities, 104), (incidences, 128), (labels, 120)])
        return {'basis': basis, 'counts': counts, 'records': {'E': entities, 'I': incidences, 'L': labels},
                'canonical_bytes': r, 'canonical_GiB': r / 1024**3,
                'oracle_peak_generated_bytes_upper': 3 * c0 + 2 * builtin + r + 3 * side + oracle_extra,
                'oracle_peak_components': {'raw_candidates': c0, 'partitions': c0 + builtin,
                     'initial_sort_runs': c0 + builtin, 'canonical': r, 'side_ref_raw_runs_sorted': 3 * side,
                     'additional_retained_merge_pass_upper': oracle_extra},
                'one_sort_peak_generated_bytes_upper': 3 * r + sorter_extra,
                'retained_oracle_prewrite_and_two_reader_raw_canonical_bytes': 7 * r,
                'global_peak_while_second_reader_sort_bytes_upper': 9 * r + sorter_extra,
                'exclusions': ['HDF5 cache size is not known before conversion and must be added from actual bytes.',
                     'Small JSON/log/code bytes and any previous failed attempts must be added by the live aggregate monitor.',
                     'This byte model does not predict DMPlex working memory or completion time.']}

    # All candidates are an unconditional upper bound; no manifold/Euler claim.
    upper = scenario(candidate_e, None, 'unconditional candidate-count upper bound; no topology assumption')
    estimate = None
    if euler_characteristic is not None and (4 * t + s) % 2 == 0:
        faces = (4 * t + s) // 2
        edges = n + faces - t - euler_characteristic
        if edges >= 0:
            counts = {'vertices': n, 'edges': edges, 'faces': faces, 'tetrahedra': t, 'boundary_faces': s}
            estimate = scenario(sum(counts[k] for k in ['vertices', 'edges', 'faces', 'tetrahedra']), counts,
                'conditional estimate only: all SideSets uniquely cover the boundary, face incidence1/2, Euler characteristic=' + str(euler_characteristic))
    measured = None
    if observed is not None:
        stream.validate_physical(observed)
        stream.require(observed['counts']['vertices'] == n and observed['counts']['tetrahedra'] == t, 'Observed oracle belongs to different header')
        measured = scenario(observed['records']['E'], observed['counts'], 'counts measured by exhaustive raw oracle')
        stream.require(measured['records'] == observed['records'], 'Raw label counts differ from the scoped reader naming model')
    return {'record_bytes': stream.WIDTHS, 'header': header, 'raw_candidate_records': {'E': candidate_e, 'I': incidences, 'L': source_labels},
            'raw_candidate_bytes': c0, 'side_reference_bytes': 32 * s,
            'packed_coordinate_bytes': 24 * n, 'sort_buffer_bytes': buffer_mib * 1024**2,
            'oracle_aux_memory_scope': 'Packed coordinates coexist with bounded reference sorting; they are released before entity external sorting. PETSc memory is excluded.',
            'connectivity_chunk_reads_65536': sum((x + 65535) // 65536 for x in header['block_sizes']),
            'sideset_vector_chunk_reads_65536': 2 * sum((x + 65535) // 65536 for x in header['side_sizes']),
            'per_face_random_connectivity_reads': 0, 'unconditional_upper': upper, 'conditional_estimate': estimate, 'measured': measured}


def tracked_source_links(application_root):
    """Pin committed Git-tree links without following any of their targets."""
    root = Path(application_root).resolve(strict=True)
    raw = subprocess.check_output(['git', '-C', str(root), 'ls-tree', '-r', '-z', 'HEAD'], timeout=30)
    links = {}
    for item in raw.split(b'\0'):
        if not item:
            continue
        header, name = item.split(b'\t', 1)
        mode, kind, blob = header.split()
        if mode != b'120000':
            continue
        relative = Path(os.fsdecode(name))
        stream.require(not relative.is_absolute() and '..' not in relative.parts and kind == b'blob', 'Invalid frozen Git link path/type')
        # Generated output can never borrow a source-link exemption, even if a
        # repository accidentally tracks a link there.
        stream.require(relative.parts[0] != 'runs', 'Tracked output symlink is forbidden')
        path = root / relative
        info = path.lstat()
        stream.require(stat.S_ISLNK(info.st_mode), 'Frozen Git link is not an actual symlink: ' + str(path))
        target = os.fsencode(os.readlink(path))
        oid = blob.decode('ascii')
        algorithm = hashlib.sha1 if len(oid) == 40 else hashlib.sha256 if len(oid) == 64 else None
        stream.require(algorithm is not None and algorithm(b'blob ' + str(len(target)).encode() + b'\0' + target).hexdigest() == oid,
                       'Frozen source link differs from its pinned Git blob: ' + str(path))
        links[str(path)] = {'path': str(path), 'relative_path': str(relative), 'git_mode': '120000', 'git_blob': oid,
                            'application_root': str(root),
                            'link_bytes': info.st_size, 'link_target_sha256': hashlib.sha256(target).hexdigest(),
                            'target_followed': False}
    return links


def no_link_ancestors(path, boundary):
    """Check original owned path components before resolve can hide a link."""
    path, boundary = Path(path).absolute(), Path(boundary).absolute()
    stream.require('..' not in path.parts, 'Owned output path cannot contain parent traversal')
    try:
        relative = path.relative_to(boundary)
    except ValueError as exc:
        raise ValueError('Owned output path is outside the campaign') from exc
    current = boundary
    stream.require(not current.is_symlink(), 'Campaign monitor root cannot be a symlink')
    for part in relative.parts:
        current = current / part
        stream.require(not current.is_symlink(), 'Owned output path/ancestor is a symlink: ' + str(current))


def tree_bytes(path, allowed_source_links=None):
    """Sum logical bytes; source links count lstat bytes, never target bytes."""
    allowed = allowed_source_links or {}
    stream.require(not Path(path).is_symlink(), 'Campaign monitor root cannot be a symlink')
    path = Path(path).resolve(strict=True)
    for name, pinned in allowed.items():
        item = Path(name)
        no_link_ancestors(item.parent, pinned['application_root'])
        try:
            info = item.lstat()
            stream.require(stat.S_ISLNK(info.st_mode) and info.st_size == pinned['link_bytes'], 'Frozen source link changed or disappeared: ' + name)
            stream.require(hashlib.sha256(os.fsencode(os.readlink(item))).hexdigest() == pinned['link_target_sha256'], 'Frozen source link changed: ' + name)
        except FileNotFoundError as exc:
            raise ValueError('Frozen source link changed or disappeared: ' + name) from exc
    total, files = 0, 0
    for directory, dirs, names in os.walk(path, followlinks=False):
        for name in list(dirs):
            item = Path(directory) / name
            if str(item.absolute()) in allowed:
                stream.require(item.is_symlink(), 'Frozen source link changed: ' + str(item))
            if item.is_symlink():
                dirs.remove(name)  # Explicitly prune; outside targets are never scanned.
                names.append(name)
        for name in names:
            item = Path(directory) / name
            try:
                info = item.lstat()
                stream.require(str(item.absolute()) not in allowed or stat.S_ISLNK(info.st_mode), 'Frozen source link changed: ' + str(item))
                if stat.S_ISLNK(info.st_mode):
                    pinned = allowed.get(str(item.absolute()))
                    stream.require(pinned is not None, 'Scratch output/untracked tree contains a symlink: ' + str(item))
                    target = os.fsencode(os.readlink(item))
                    stream.require(info.st_size == pinned['link_bytes'] and hashlib.sha256(target).hexdigest() == pinned['link_target_sha256'],
                                   'Frozen source link changed: ' + str(item))
                total += info.st_size
                files += 1
            except FileNotFoundError:
                stream.require(str(item.absolute()) not in allowed, 'Frozen source link disappeared: ' + str(item))
                # A publish link/unlink or approved private-scratch cleanup may
                # race a live snapshot. The final child-exited scan is required.
                continue
    return total, files


def guard(args, output):
    stream.require(sys.platform.startswith('linux') and os.environ.get('CCS_JOB_ID'), '--run requires an actual Donau allocation')
    scratch = args.scratch_root.resolve(strict=True)
    no_link_ancestors(args.output, args.scratch_root)
    stream.require(str(scratch).startswith('/home/share/') and below(output, scratch), 'Use a dedicated DTFS /home/share scratch tree, never /tmp')
    if args.action == 'prepare':
        no_link_ancestors(args.cache_output, args.scratch_root)
        stream.require(below(args.cache_output, ROOT / 'runs') and below(args.cache_output, scratch) and not args.cache_output.exists(),
                       'Fresh cache output must be under frozen application ROOT/runs and inside the aggregate monitored campaign tree')
    require_bytes = args.requested_memory_mib * 1024**2
    receipt_path = stream.identity(stream.fp(args.allocation_receipt))
    receipt = stream.read(receipt_path)
    if args.action == 'prepare':
        stream.require(receipt.get('requested_ranks') == 1 and receipt.get('requested_nodes') == 1 and
                       receipt.get('reserved_cores_per_rank', 0) >= 16 and receipt.get('memory_mb_per_rank', 0) >= 262144,
                       'Preparation requires one scheduler replica, one node, >=16 reserved cores and >=262144MiB memory')
    else:
        stream.require(receipt.get('requested_ranks') == args.ranks and receipt.get('requested_nodes', 0) >= 1,
                       'Reader proof requires an allocation receipt matching its actual requested P')
    affinity = sorted(os.sched_getaffinity(0))
    expected = 16 if args.action == 'prepare' else args.ranks // receipt.get('requested_nodes', 1)
    stream.require(len(affinity) >= expected, 'Parent actual CPU affinity is smaller than the controller request')
    memory = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        if line.startswith(('MemAvailable:', 'MemTotal:')):
            key, value, unit = line.split()
            memory[key.rstrip(':')] = int(value) * 1024
    stream.require(memory.get('MemAvailable', 0) > require_bytes, 'MemAvailable is not strictly above the explicit preparation/reader request')
    available = os.statvfs(scratch).f_bavail * os.statvfs(scratch).f_frsize
    stream.require(available >= args.disk_limit_bytes, 'Filesystem available bytes are below the dedicated scratch cap')
    args.allowed_source_links = tracked_source_links(ROOT)
    link_manifest = {'schema_version': 1, 'kind': 'ns_exo_frozen_source_link_allowlist', 'application_root': str(ROOT),
                     'scope': 'Existing Git-mode120000 source/input links only; ROOT/runs and other output links forbidden; link body bytes counted without following targets',
                     'links': list(args.allowed_source_links.values())}
    stream.save(output / 'source-link-allowlist.json', link_manifest)
    result = {'schema_version': 1, 'passed': True, 'scope': 'allocation request and one-node snapshot only; not whole-job memory admission',
              'host': socket.gethostname(), 'scheduler_job_id': os.environ['CCS_JOB_ID'], 'allocation_receipt': stream.fp(receipt_path),
              'parent_affinity': affinity, 'parent_pid': os.getpid(), 'memory_snapshot': memory,
              'requested_memory_bytes': require_bytes, 'scratch_root': str(scratch), 'available_bytes': available,
              'scratch_cap_bytes': args.disk_limit_bytes, 'personal_quota_status': 'unknown', 'cgroup_memory_limit_status': 'unknown',
              'source_link_allowlist': stream.fp(output / 'source-link-allowlist.json'), 'allowed_frozen_source_links': len(args.allowed_source_links)}
    stream.save(output / 'resource-guard.json', result)
    return result


def selected_cache_producer(args):
    path = args.cache_driver.resolve().parent / 'build.json'
    build = stream.read(path)
    for item in build['source_files']:
        stream.identity(item)
    for key in ['petscconf', 'petscvariables', 'libpetsc', 'actual_libpetsc']:
        stream.identity(build['dependencies'][key])
    current = stream.entry.dependency_evidence(args.cache_driver.resolve(), ROOT)
    stream.require(stream.stable_library_identity(current.get('actual_libpetsc', {})) ==
                   stream.stable_library_identity(build['dependencies']['actual_libpetsc']), 'Selected utility actual ldd library changed since build')
    producer = {'source_commit': build['source']['commit'], 'probe_binary_sha256': stream.fp(args.cache_driver)['sha256'],
                'build_receipt': stream.fp(path), 'actual_libpetsc': current['actual_libpetsc']}
    script_identity = stream.fp(args.cache_script)
    stream.require(build.get('passed') is True and stream.same(build['binary'], stream.fp(args.cache_driver)) and
                   any(stream.same(script_identity, item) for item in build['source_files']), 'Selected utility script/binary is not in its pinned successful build')
    explicit_crypto = (any(key in build for key in ['sha256_backend', 'crypto']) or
                       any(Path(item.get('path', '')).name == 'mesh_crypto.py' for item in build['source_files']))
    if explicit_crypto:
        backend = build.get('sha256_backend')
        pinned = build.get('crypto', {})
        stream.require(backend in mesh_crypto.BACKENDS and isinstance(pinned, dict) and
                       pinned.get('sha256_backend') == backend, 'New selected utility lacks its explicit SHA backend build identity')
        headers = build.get('openssl_headers')
        stream.require(isinstance(headers, list) and (backend != 'openssl-evp' or headers),
                       'Selected EVP utility lacks compiler-resolved OpenSSL header evidence')
        for item in headers:
            stream.identity(item)
        mesh_crypto.verify_build_identity(pinned)
        actual = mesh_crypto.binary_identity(args.cache_driver.resolve(), backend)
        if backend == 'openssl-evp':
            stream.require(pinned.get('actual_libcrypto', {}).get('source') == 'ldd' and
                           actual.get('actual_libcrypto', {}).get('source') == 'ldd',
                           'Selected EVP utility needs pinned and current ldd library observations')
        stream.require(stream.stable_crypto_identity(actual) == stream.stable_crypto_identity(pinned),
                       'Selected utility current crypto backend/version/path/bytes/SHA differs from its build')
        # This is a prelaunch ldd observation. Keep that provenance intact;
        # actual MPI children must independently report dladdr in launch_proof.
        producer.update(sha256_backend=backend, sha256_provider_version=actual['provider_version'],
                        actual_libcrypto=actual['actual_libcrypto'])
        stream.stable_producer_identity(producer)
    return producer


def backend_gate(args):
    stream.require(len(args.backend_proof) == 1, 'One explicit small raw/native/indexed backend gate is required')
    path = args.backend_proof[0]
    gate = stream.read(path)
    required = ['raw_native_indexed_records_exact', 'topology_labels_geometry_passed', 'bc_full_inlet_coverage_passed',
                'frozen_jacobian_rhs_equal', 'true_residuals_passed', 'native_only_producer_proved', 'actual_producer_runtime_proved']
    stream.require(gate.get('schema_version') == 1 and gate.get('kind') == 'ns_exo_mesh_stream_backend_gate' and
                   gate.get('scope') == 'small_raw_native_indexed_and_physical_system_equivalence' and gate.get('passed') is True and
                   all(gate.get('checks', {}).get(key) is True for key in required), 'Small backend gate is incomplete')
    native, indexed = gate['native'], gate['indexed']
    stream.require(stream.same(native['source_exodus'], indexed['source_exodus']), 'Small backend source inputs differ')
    native_comparison = stream.read(stream.identity(native['record_comparison']))
    stream.require(native_comparison.get('kind') == 'ns_exo_mesh_stream_comparison' and native_comparison.get('passed') is True and
                   native_comparison.get('comparison_method') == 'exhaustive-bytewise' and
                   stream.same(native_comparison['oracle'], native['raw_oracle_sorted']) and
                   stream.same(native_comparison['prewrite'], native['prewrite_sorted']), 'Native success must bind its original exhaustive comparison')
    stream.require(native.get('implementation_assertion') == 'only-DMPlexCreateFromFile-for-exodus' and native.get('native_only_source_files'),
                   'Legacy native backend needs explicit pinned source/code proof, not an inferred missing field')
    for source_file in native['native_only_source_files']:
        stream.identity(source_file)
    stream.identity(native['command'])
    stream.stable_producer_identity(native['producer'])
    generation = stream.read(stream.identity(indexed['generation']))
    stream.require(args.source_backend == generation.get('reader_backend'), 'Selected source backend is not the actual backend proved by this pinned indexed utility gate')
    admission = stream.read(stream.identity(indexed['admission']))
    stream.require(generation.get('passed') is True and generation.get('reader_backend') == 'indexed' and
                   admission.get('schema_version') == 2 and admission.get('kind') == 'ns_exo_mesh_cache_admission' and
                   admission.get('verification_policy') == stream.POLICY and admission.get('passed') is True and
                   stream.same(admission['verification']['generation_receipt'], indexed['generation']), 'Indexed backend lacks its actual generation/admission proof')
    for role in [native, indexed]:
        for key in ['raw_oracle_sorted', 'prewrite_sorted']:
            stream.identity(role[key])
    stream.require(native_comparison['physical']['sha256'] == admission['verification']['physical']['sha256'], 'Raw/native/indexed physical baselines differ')
    for item in gate['physical_system'].values():
        stream.identity(item)
    selected = selected_cache_producer(args)
    producer = generation['execution']['producer']
    stream.require(stream.stable_producer_identity(selected) == stream.stable_producer_identity(producer), 'Selected utility binary/build/library differs from the indexed small gate')
    reuse = indexed.get('stream_builtin_key_reuse')
    stream.require(type(reuse) is bool and generation.get('stream_builtin_key_reuse') is reuse,
                   'Builtin key reuse must be an explicit observed generation option')
    observed = stream.read(stream.identity(indexed['observed_proof']))
    stream.require(observed.get('kind') == 'ns_exo_mesh_stream' and observed.get('phase') == 'prewrite' and
                   observed.get('passed') is True and observed.get('reader_backend') == 'indexed' and
                   observed.get('stream_builtin_key_reuse') is reuse and
                   stream.same(generation['prewrite_stream'], indexed['observed_proof']), 'Key reuse gate lacks its actual same-conversion prewrite observation')
    return {'gate': stream.fp(path), 'producer_identity_stable': stream.stable_producer_identity(producer),
            'stream_builtin_key_reuse': reuse, 'small_scope_only': True}


def proc_identity(pid):
    try:
        text = Path('/proc') .joinpath(str(pid), 'stat').read_text()
        fields = text[text.rfind(')') + 2:].split()
        return {'pid': pid, 'ppid': int(fields[1]), 'session': int(fields[3]),
                'start_ticks': int(fields[19]), 'state': fields[0]}
    except (OSError, ValueError, IndexError):
        return None


class OwnedProcesses:
    """Follow owned local descendants across start_new_session boundaries.

    PID reuse is checked by /proc start ticks before every signal. A remote MPI
    rank is not a local descendant; drun/scheduler termination remains its owner.
    """
    def __init__(self, pid):
        self.root = pid
        self.known = {}
        self.errors = []
        first = proc_identity(pid)
        if first:
            self.known[pid] = dict(first, depth=0)
        else:
            self.errors.append('Owned root process identity was not observable')

    def snapshot(self):
        pending = list(self.known)
        visited = set()
        while pending:
            pid = pending.pop()
            if pid in visited:
                continue
            visited.add(pid)
            observed = proc_identity(pid)
            previous = self.known.get(pid)
            if not observed or not previous or observed['start_ticks'] != previous['start_ticks']:
                continue
            self.known[pid] = dict(observed, depth=previous['depth'])
            try:
                tasks = list((Path('/proc') / str(pid) / 'task').iterdir())
                stream.require(len(tasks) <= 4096, 'Owned process has too many threads for bounded cleanup tracking')
                children = set()
                for task in tasks:
                    try:
                        children.update(int(x) for x in (task / 'children').read_text().split())
                    except (FileNotFoundError, ProcessLookupError):
                        pass  # The thread exited between procfs observations.
                for child in children:
                    identity = proc_identity(child)
                    if identity:
                        self.known[child] = dict(identity, depth=previous['depth'] + 1)
                        pending.append(child)
            except (FileNotFoundError, ProcessLookupError):
                pass
            except PermissionError as exc:
                self.errors.append(str(exc))

    def running(self):
        result = []
        for pid, previous in self.known.items():
            current = proc_identity(pid)
            if current and current['start_ticks'] == previous['start_ticks'] and current['state'] != 'Z':
                result.append(dict(current, depth=previous['depth']))
        return result

    def stop(self, process):
        try:
            self.snapshot()
        except Exception as exc:
            self.errors.append(type(exc).__name__ + ': ' + str(exc))
        before = self.running()
        signals = []
        for number, seconds in [(signal.SIGTERM, 5), (signal.SIGKILL, 5)]:
            for observed in sorted(self.running(), key=lambda row: row['depth'], reverse=True):
                current = proc_identity(observed['pid'])
                if current and current['start_ticks'] == observed['start_ticks'] and current['state'] != 'Z':
                    try:
                        os.kill(observed['pid'], number)
                        signals.append({'pid': observed['pid'], 'start_ticks': observed['start_ticks'], 'signal': int(number)})
                    except ProcessLookupError:
                        pass
            deadline = time.monotonic() + seconds
            while self.running() and time.monotonic() < deadline:
                process.poll()  # Reap the owned wrapper promptly.
                try:
                    self.snapshot()
                except Exception as exc:
                    self.errors.append(type(exc).__name__ + ': ' + str(exc))
                time.sleep(0.1)
            if not self.running():
                break
        if process.poll() is None and self.root not in self.known:
            # Popen retains ownership of its direct child even when procfs is
            # unavailable. Descendant cleanup remains explicitly unverified.
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
        process.wait(timeout=5)
        remaining = self.running()
        return {'scope': 'Observed owned local descendants, matched by PID and start ticks; remote ranks are delegated to the owned launcher/scheduler',
                'before': before, 'signals': signals, 'remaining_running': remaining,
                'known': list(self.known.values()), 'tracking_errors': self.errors,
                'passed': not remaining and not self.errors, 'remote_process_exit_independently_verified': False}


class AllocationRunner:
    def __init__(self, args, output):
        self.args, self.output = args, output
        self.started = args.controller_started_monotonic
        self.steps = []
        self.allowed_source_links = getattr(args, 'allowed_source_links', {})
        self.progress = (output / 'controller-progress.jsonl').open('x', encoding='utf-8')

    def remaining(self):
        return self.args.total_seconds - (time.monotonic() - self.started)

    def run(self, name, command, seconds):
        timeout = min(seconds, int(self.remaining()) - 60)
        stream.require(timeout >= 1, 'Allocation-wide deadline exhausted before ' + name)
        initial_bytes, initial_files = tree_bytes(self.args.scratch_root, self.allowed_source_links)
        stream.require(initial_bytes <= self.args.disk_limit_bytes, 'Aggregate scratch cap already exceeded before ' + name)
        command = [str(timeout) if x == '{timeout}' else str(x) for x in command]
        remaining_binary_budget = self.args.disk_limit_bytes - initial_bytes - 16 * 1024**2
        for option in ['--disk-limit-bytes', '--stream-total-max-bytes']:
            if option in command:
                index = command.index(option) + 1
                stream.require(remaining_binary_budget >= 1048576, 'No remaining binary scratch budget before ' + name)
                command[index] = str(min(int(command[index]), remaining_binary_budget))
        stream.save(self.output / (name + '-command.json'), command)
        started = time.monotonic()
        error, monitor_exception = None, None
        with (self.output / (name + '.log')).open('x') as log:
            process = subprocess.Popen(command, cwd=ROOT, env=os.environ.copy(), stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            owned = OwnedProcesses(process.pid)
            try:
                next_snapshot = 0
                while process.poll() is None:
                    owned.snapshot()
                    now = time.monotonic()
                    if now - started > timeout:
                        error = 'stage_timeout'
                    if now >= next_snapshot:
                        size, files = tree_bytes(self.args.scratch_root, self.allowed_source_links)
                        sample = {'stage': name, 'elapsed_seconds': now - self.started, 'remaining_seconds': self.remaining(),
                                  'aggregate_scratch_bytes': size, 'files': files, 'cap_bytes': self.args.disk_limit_bytes,
                                  'direct_child_pid': process.pid, 'direct_child_scope': 'controller subprocess; not all MPI ranks'}
                        self.progress.write(json.dumps(sample) + '\n'); self.progress.flush()
                        next_snapshot = now + self.args.progress_seconds
                        if size > self.args.disk_limit_bytes:
                            error = 'aggregate_scratch_cap'
                    if error:
                        break
                    time.sleep(0.5)
            except BaseException as exc:
                error = 'controller_monitor_exception'
                monitor_exception = type(exc).__name__ + ': ' + str(exc)
            finally:
                # Always clean up even if stat/progress/monitoring itself fails.
                try:
                    owned.snapshot()
                except Exception as exc:
                    owned.errors.append(type(exc).__name__ + ': ' + str(exc))
                if error or process.poll() is None or owned.running():
                    cleanup = owned.stop(process)
                    if error is None:
                        error = 'owned_descendants_outlived_wrapper'
                else:
                    cleanup = {'passed': not owned.errors, 'known': list(owned.known.values()), 'tracking_errors': owned.errors,
                               'remaining_running': [], 'remote_process_exit_independently_verified': False}
                if not cleanup['passed'] and error is None:
                    error = 'local_process_cleanup_unverified'
        try:
            final_bytes, final_files = tree_bytes(self.args.scratch_root, self.allowed_source_links)
        except Exception as exc:
            final_bytes, final_files = None, None
            error = 'final_aggregate_scan_failed'
            monitor_exception = type(exc).__name__ + ': ' + str(exc)
        if final_bytes is not None and final_bytes > self.args.disk_limit_bytes:
            error = 'aggregate_scratch_cap_after_exit'
        result = {'name': name, 'passed': process.returncode == 0 and error is None, 'command': command,
                  'exit_code': process.returncode, 'error': error, 'wall_seconds': time.monotonic() - started,
                  'stage_deadline_seconds': timeout, 'allocation_remaining_seconds': self.remaining(),
                  'aggregate_before': {'bytes': initial_bytes, 'files': initial_files},
                  'aggregate_after': {'bytes': final_bytes, 'files': final_files}, 'process_cleanup': cleanup,
                  'effective_new_binary_budget_bytes': remaining_binary_budget, 'monitor_exception': monitor_exception}
        self.steps.append(result)
        stream.save(self.output / (name + '-execution.json'), result)
        stream.require(result['passed'], 'Stage ' + name + ' failed; all data retained, no fallback or automatic extra attempt')
        return result


def baseline(args):
    oracle, _ = stream.load_sorted(args.oracle, 'oracle')
    prewrite, _ = stream.load_sorted(args.prewrite, 'prewrite')
    stream.require(stream.same(oracle['input'], prewrite['input']) and
                   oracle['labels_registry'] == prewrite['labels_registry'] and oracle['counts'] == prewrite['counts'] and
                   oracle['records'] == prewrite['records'] and oracle['bucket_bits'] == prewrite['bucket_bits'], 'Baseline metadata mismatch')
    compared = 0
    for kind in stream.WIDTHS:
        for a, b in zip(oracle['streams'][kind], prewrite['streams'][kind]):
            compared += stream.exact_files(a, b)
    result = {'schema_version': 1, 'kind': 'ns_exo_mesh_stream_baseline', 'passed': True,
              'scope': 'raw-to-same-conversion-prewrite-equivalence-only', 'comparison_method': 'exhaustive-bytewise',
              'bytes_compared': compared, 'oracle': stream.fp(args.oracle), 'prewrite': stream.fp(args.prewrite)}
    stream.save(args.output, result)
    return result


def command_plan(args, header, source):
    output = args.campaign_root.resolve() if args.action == 'plan' else args.output.resolve()
    py = os.environ.get('BENCH_PYTHON', sys.executable)
    oracle_script = str(args.oracle_script.resolve())
    cache_script = str(args.cache_script.resolve())
    shared = ['--buffer-mib', str(args.buffer_mib), '--disk-limit-bytes', str(args.disk_limit_bytes),
              '--bucket-bits', str(args.bucket_bits), '--progress-seconds', str(args.progress_seconds), '--timeout', '{timeout}']
    if args.action in ['prepare', 'plan']:
        cache_output = args.cache_output.resolve()
        raw = args.reuse_oracle.resolve() if args.reuse_oracle else output / 'oracle/sorted.json'
        commands = []
        if not args.reuse_oracle:
            commands.append(('oracle', [py, oracle_script, 'oracle', '--driver', str(args.oracle_driver.resolve()),
                             '--source', source['path'], '--output', str(output / 'oracle')] + shared, args.oracle_seconds))
        commands += [('conversion', [py, cache_script, 'generate', '--driver', str(args.cache_driver.resolve()), '--platform', 'szcs',
                      '--ranks', '1', '--source', source['path'], '--output', str(cache_output), '--exodus-reader', args.source_backend,
                      '--indexed-max-work-bytes', str(args.indexed_max_work_bytes), '--indexed-chunk-entries', str(args.indexed_chunk_entries),
                      '--stream', '--scratch', str(output / 'prewrite-raw'), '--stream-max-bytes', str(args.producer_rank_max_bytes),
                      '--stream-total-max-bytes', str(args.disk_limit_bytes), '--stream-buffer-bytes', str(args.producer_buffer_mib * 1024**2),
                      '--stream-progress-seconds', str(args.progress_seconds), '--timeout', '{timeout}'], args.conversion_seconds),
                     ('sort-prewrite', [py, oracle_script, 'sort', '--driver', str(args.oracle_driver.resolve()),
                      '--input', str(cache_output / 'prewrite-stream.json'), '--output', str(output / 'prewrite-sorted')] + shared, args.sort_seconds),
                     ('baseline', [py, str(Path(__file__).resolve()), 'baseline', '--oracle', str(raw), '--prewrite', str(output / 'prewrite-sorted/sorted.json'),
                      '--output', str(output / 'baseline.json')], args.comparison_seconds)]
        if args.key_reuse:
            for name, command, seconds in commands:
                if name == 'conversion':
                    command.append('--stream-builtin-key-reuse')
        return commands, raw
    prepared = stream.read(args.prepared)
    raw, prewrite = prepared['oracle_sorted']['path'], prepared['prewrite_sorted']['path']
    readers = [str(path.resolve()) for path in args.previous_reader] + [str(output / 'reader-sorted/sorted.json')]
    expected = sorted([stream.read(path)['ranks'] for path in args.previous_reader] + [args.ranks])
    commands = [('reader', [py, cache_script, 'probe', '--driver', str(args.cache_driver.resolve()), '--platform', 'szcs', '--ranks', str(args.ranks),
                 '--input', prepared['cache']['path'], '--format', 'hdf5', '--output', str(output / 'reader'), '--stream', '--scratch', str(output / 'reader-raw'),
                 '--stream-max-bytes', str(args.reader_rank_max_bytes), '--stream-total-max-bytes', str(args.disk_limit_bytes),
                 '--stream-buffer-bytes', str(args.producer_buffer_mib * 1024**2), '--stream-progress-seconds', str(args.progress_seconds), '--timeout', '{timeout}'], args.reader_seconds),
                ('sort-reader', [py, oracle_script, 'sort', '--driver', str(args.oracle_driver.resolve()), '--input', str(output / 'reader/stream.json'), '--output', str(output / 'reader-sorted')] + shared, args.sort_seconds)]
    compare = [py, oracle_script, 'compare', '--oracle', raw, '--prewrite', prewrite]
    for path in readers:
        compare += ['--reader', path]
    compare += ['--expected-reader-ranks', ','.join(map(str, expected)), '--output', str(output / 'comparison.json')]
    if args.key_reuse:
        commands[0][1].append('--stream-builtin-key-reuse')
    commands += [('comparison', compare, args.comparison_seconds), ('admission', [py, oracle_script, 'admit', '--comparison', str(output / 'comparison.json'),
                  '--generation', prepared['generation']['path'], '--output', str(output / 'admission.json')], 120)]
    return commands, Path(raw)


def campaign(args):
    if args.action != 'plan':
        # Validate original spelling before resolve/mkdir/save can follow an
        # output ancestor. Existing input/source links have no exemption here.
        no_link_ancestors(args.output, args.scratch_root)
        if args.action == 'prepare':
            no_link_ancestors(args.cache_output, args.scratch_root)
    if args.action == 'reader':
        prepared = stream.read(args.prepared)
        stream.require(prepared.get('kind') == 'ns_exo_mesh_stream_prepared' and prepared.get('passed') is True, 'Valid prepared baseline required')
        for key in ['source_exodus', 'cache', 'generation', 'oracle_sorted', 'prewrite_sorted', 'baseline']:
            stream.identity(prepared[key])
        generation = stream.read(prepared['generation']['path'])
        stream.require(stream.stable_producer_identity(selected_cache_producer(args)) ==
                       stream.stable_producer_identity(generation['execution']['producer']),
                       'Selected reader utility differs from prepared producer; refuse before expensive load')
        source = prepared['source_exodus']
        args.source_backend = prepared['source_backend']
        args.key_reuse = prepared['stream_builtin_key_reuse']
        for path in args.previous_reader:
            prior, _ = stream.load_sorted(path, 'reader')
            stream.require(stream.same(prior['input'], prepared['cache']), 'Previous reader proof belongs to another cache')
    else:
        source = stream.fp(args.source)
        args.key_reuse = False
    proofs = backend_gate(args) if args.backend_proof and args.action != 'reader' else {}
    if proofs:
        args.key_reuse = proofs['stream_builtin_key_reuse']
    header = metadata(source['path'])
    commands, raw_path = command_plan(args, header, source)
    observed = stream.read(raw_path) if raw_path.is_file() else None
    if observed is not None:
        stream.require(stream.same(observed.get('input', {}), source), 'Reusable raw oracle belongs to a different source file')
    model = byte_model(header, args.buffer_mib, observed, args.euler_characteristic)
    plan = {'schema_version': 1, 'kind': 'ns_exo_mesh_stream_campaign_plan', 'action': args.action,
            'source': source, 'controller': stream.fp(__file__), 'source_backend': args.source_backend,
            'stream_builtin_key_reuse': args.key_reuse, 'backend_small_proof': proofs,
            'backend_gate_status': 'passed-small-only' if proofs else ('inherited-from-prepared-baseline' if args.action == 'reader' else 'pending; execution blocked'),
            'source_loads_requested': 1 if args.action in ['prepare', 'plan'] else 0, 'MPI_conversion_ranks': 1,
            'sort_workers': 1, 'reserved_preparation_cores': 16,
            'source_oracle_reused': bool(args.reuse_oracle), 'requested_total_seconds': args.total_seconds,
            'scratch_root': str(args.scratch_root.resolve()), 'scratch_cap_bytes': args.disk_limit_bytes,
            'producer_per_rank_binary_cap_bytes': args.producer_rank_max_bytes, 'reader_per_rank_binary_cap_bytes': args.reader_rank_max_bytes,
            'aggregate_cap_scope': 'Budget monitoring and stage boundary checks, not a filesystem quota; HDF5/log writes can exceed the budget between snapshots, which must make the attempt fail.',
            'stage_binary_cap_rule': 'min(planned tool cap, aggregate cap - retained current files - 16MiB metadata reserve); exact child argv is saved before execution',
            'byte_model': model, 'steps': [{'name': name, 'command': command, 'stage_max_seconds': seconds} for name, command, seconds in commands],
            'notes': ['Stage deadlines are capped by the single allocation-wide remaining time minus 60 seconds.',
                      'No automatic backend fallback, scheduler submission, retry, overwrite, solver solve, or cleanup of failed data.',
                      'The controller-wide total_seconds includes preflight work and reserves 60 seconds for allocation bootstrap/final receipts; it is not a completion prediction.',
                      'MPI source conversion uses one replica with sixteen reserved cores and 256GiB, not sixteen MPI ranks.']}
    if args.action == 'plan':
        stream.save(args.output, plan)
        return plan
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    stream.save(output / 'plan.json', plan)
    if not args.run:
        return dict(plan, dry_run=True)
    guard(args, output)
    if args.action == 'prepare':
        stream.require(proofs, 'Large prepare needs a complete explicit small backend gate before execution')
    runner = AllocationRunner(args, output)
    try:
        for name, command, seconds in commands:
            runner.run(name, command, seconds)
        if args.action == 'prepare':
            generation = stream.read(args.cache_output / 'generation.json')
            stream.require(generation.get('single_exodus_load_for_prewrite_and_hdf5_write') is True and
                           generation.get('reader_backend') == args.source_backend, 'One-load explicit source backend proof missing')
            oracle, _ = stream.load_sorted(raw_path, 'oracle')
            result = {'schema_version': 1, 'kind': 'ns_exo_mesh_stream_prepared', 'passed': True,
                      'scope': 'source/raw/prewrite equivalence and HDF5 preparation only; no reader/PDE admission',
                      'source_exodus': source, 'cache': generation['cache'], 'source_backend': args.source_backend,
                      'stream_builtin_key_reuse': args.key_reuse,
                      'generation': stream.fp(args.cache_output / 'generation.json'), 'oracle_sorted': stream.fp(raw_path),
                      'prewrite_sorted': stream.fp(output / 'prewrite-sorted/sorted.json'), 'baseline': stream.fp(output / 'baseline.json'),
                      'backend_small_proofs': proofs, 'actual_byte_model': byte_model(header, args.buffer_mib, oracle, args.euler_characteristic),
                      'controller': stream.fp(__file__), 'steps': runner.steps, 'wall_seconds': time.monotonic() - runner.started}
            stream.save(output / 'prepared.json', result)
        else:
            result = stream.read(output / 'admission.json')
        return result
    finally:
        runner.progress.close()


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for name in ['plan', 'prepare', 'reader']:
        p = sub.add_parser(name)
        p.add_argument('--output', type=Path, required=True)
        p.add_argument('--campaign-root', type=Path, required=name == 'plan')
        p.add_argument('--cache-output', type=Path, required=name != 'reader', help='Fresh generation directory inside frozen ROOT/runs')
        p.add_argument('--source', type=Path, required=name != 'reader')
        p.add_argument('--prepared', type=Path, required=name == 'reader')
        p.add_argument('--oracle-script', type=Path, required=True)
        p.add_argument('--oracle-driver', type=Path, required=True)
        p.add_argument('--cache-script', type=Path, required=True)
        p.add_argument('--cache-driver', type=Path, required=True)
        p.add_argument('--source-backend', choices=['native', 'indexed'], default='native')
        p.add_argument('--indexed-max-work-bytes', type=int, default=1024**3)
        p.add_argument('--indexed-chunk-entries', type=int, default=65536)
        p.add_argument('--backend-proof', type=Path, action='append', default=[])
        p.add_argument('--scratch-root', type=Path, required=True)
        p.add_argument('--disk-limit-bytes', type=int, default=1024**4)
        p.add_argument('--buffer-mib', type=int, default=256)
        p.add_argument('--bucket-bits', type=int, default=6)
        p.add_argument('--euler-characteristic', type=int, help='Optional explicitly conditional byte estimate; never a measured topology claim')
        p.add_argument('--producer-buffer-mib', type=int, default=8)
        p.add_argument('--producer-rank-max-bytes', type=int, default=160 * 1024**3)
        p.add_argument('--reader-rank-max-bytes', type=int, default=8 * 1024**3)
        p.add_argument('--progress-seconds', type=float, default=30)
        p.add_argument('--total-seconds', type=int, default=7200)
        p.add_argument('--oracle-seconds', type=int, default=2400)
        p.add_argument('--conversion-seconds', type=int, default=3000)
        p.add_argument('--reader-seconds', type=int, default=2400)
        p.add_argument('--sort-seconds', type=int, default=1200)
        p.add_argument('--comparison-seconds', type=int, default=300)
        p.add_argument('--requested-memory-mib', type=int, default=262144)
        p.add_argument('--reuse-oracle', type=Path)
        p.add_argument('--previous-reader', type=Path, action='append', default=[])
        p.add_argument('--ranks', type=int, default=128)
        p.add_argument('--allocation-receipt', type=Path)
        p.add_argument('--run', action='store_true')
    p = sub.add_parser('baseline')
    p.add_argument('--oracle', type=Path, required=True)
    p.add_argument('--prewrite', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse(argv)
    args.controller_started_monotonic = time.monotonic()
    try:
        if args.action != 'baseline':
            stream.require(args.disk_limit_bytes > 0 and args.total_seconds > 60 and 1 <= args.progress_seconds <= 300,
                           'Positive disk/time budgets and bounded progress interval required')
            stream.require(not args.run or args.allocation_receipt is not None, '--run requires --allocation-receipt')
            stream.require(args.action != 'plan' or not args.run, 'plan is preview only; execution uses prepare or reader --run')
        result = baseline(args) if args.action == 'baseline' else campaign(args)
        print(json.dumps({'passed': result.get('passed'), 'action': args.action, 'output': str(args.output), 'dry_run': not getattr(args, 'run', False)}))
        return 0
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        failure = {'schema_version': 1, 'passed': False, 'error': str(exc), 'partial_retained': True}
        path = args.output / 'controller-failure.json' if args.output.is_dir() else Path(str(args.output) + '.failure.json')
        if path.parent.is_dir() and not path.exists():
            stream.save(path, failure)
        print(json.dumps(failure), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
