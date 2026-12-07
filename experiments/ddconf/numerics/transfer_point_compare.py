#!/usr/bin/env python3
"""Bounded transfer-point diagnostic collection and exact-key stream comparison.

No MPI/scheduler, global matrix construction, tolerant point-key rounding or
claim of analytic reproduction. A completed comparison may expose real flags.
"""
import argparse
import hashlib
import heapq
import importlib.util
import json
import math
from pathlib import Path
import re
import struct
import time

CONTRACT = 'ns-exo-transfer-point-v1'
RECORD = struct.Struct('<4diI6B2x')
NAMES = ('owned_vertices', 'free_rows', 'zero_rows', 'initial_moved',
         'remote_queried_vertices', 'queries', 'repaired', 'projected_vertices', 'unexplained_rows')


def require(value, message):
    if not value:
        raise ValueError(message)


def read(path, limit=1024**2):
    path = Path(path); before = path.stat()
    require(path.is_file() and not path.is_symlink() and before.st_size <= limit, 'Bounded regular metadata required')
    with path.open('rb') as stream:
        data = stream.read(before.st_size + 1)
    after = path.stat()
    require(len(data) == before.st_size and stable(before) == stable(after), 'Metadata changed')
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, 'Duplicate JSON key'); result[key] = value
        return result
    def number(value):
        value = float(value); require(math.isfinite(value), 'Nonfinite JSON'); return value
    return json.loads(data, object_pairs_hook=pairs, parse_float=number,
                      parse_constant=lambda s: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))


def stable(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def fingerprint(path, limit=64*1024**2):
    path = Path(path).absolute(); before = path.stat()
    require(path.is_file() and not path.is_symlink() and before.st_size <= limit, 'File cap or regular-file rule')
    digest = hashlib.sha256(); count = 0
    with path.open('rb') as stream:
        remain = before.st_size+1
        while remain:
            block = stream.read(min(remain, 1024**2))
            if not block: break
            digest.update(block); count += len(block); remain -= len(block)
    require(count == before.st_size and stable(before) == stable(path.stat()), 'File changed while hashing')
    return dict(path=str(path), bytes=count, sha256=digest.hexdigest())


def save(path, value):
    with Path(path).open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, indent=2, allow_nan=False); stream.write('\n')


def bits(value):
    return bin(value).count('1')


def decode(data, rank, ranks):
    require(len(data) == RECORD.size and data[46:] == b'\0\0', 'Record length/reserved bytes')
    x,y,z,displacement,source,queries,free,zero,constrained,zero_weight,unknown,flags = RECORD.unpack(data)
    require(all(math.isfinite(v) and not (v == 0 and math.copysign(1,v) < 0) for v in (x,y,z,displacement)) and displacement >= 0, 'Nonfinite/noncanonical coordinate or displacement')
    require(0 <= source < ranks and queries <= ranks-1, 'Invalid source/query count')
    require(0 < free < 16 and all(0 <= v < 16 for v in (zero,constrained,zero_weight,unknown,flags)), 'Component masks/flag range')
    require(not zero & ~free and not (constrained | zero_weight | unknown) & ~zero and
            not (constrained & zero_weight or constrained & unknown or zero_weight & unknown) and
            constrained | zero_weight | unknown == zero, 'Zero reasons do not partition actual free zero rows')
    moved, queried, repaired, projected = (bool(flags & (1 << i)) for i in range(4))
    require(queried == (queries > 0) and projected == (displacement > 1e-12) and
            repaired == (source != rank) and (not repaired or (moved and queried and displacement == 0)) and
            moved == (repaired or projected), 'Search flags contradict actual final support')
    return (x,y,z,displacement,source,queries,free,zero,constrained,zero_weight,unknown,flags)


def values(record):
    flags = record[-1]
    return [1,bits(record[6]),bits(record[7]),bool(flags&1),bool(flags&2),record[5],bool(flags&4),bool(flags&8),bits(record[10])]


def blocks(path):
    with Path(path).open('rb') as stream:
        while True:
            data = stream.read(RECORD.size)
            if not data: break
            require(len(data) == RECORD.size, 'Truncated fixed record')
            yield data


def merge(paths, output):
    streams = [iter(blocks(path)) for path in paths]
    with output.open('xb') as stream:
        for data in heapq.merge(*streams, key=lambda row: row[:24]):
            stream.write(data)


def canonical(chunks, output):
    generation = 0
    while len(chunks) > 32:
        following = []
        for i in range(0, len(chunks), 32):
            path = output.parent/('merge-%02d-%06d.bin' % (generation, i//32))
            merge(chunks[i:i+32], path); following.append(path)
        chunks = following; generation += 1
    merge(chunks, output)
    previous = None; count = 0
    for row in blocks(output):
        require(row[:24] != previous, 'Duplicate physical XYZ key; no silent point merging')
        previous = row[:24]; count += 1
    return count


def bench_counts(path, counts):
    path = Path(path); before = path.stat(); require(before.st_size <= 8*1024**2, 'Small diagnostic log required')
    with path.open('rb') as stream: raw = stream.read(before.st_size+1)
    require(len(raw) == before.st_size and stable(before) == stable(path.stat()), 'Log changed')
    text = raw.decode(errors='replace')
    def rows(prefix):
        return [dict(re.findall(r'([a-zA-Z_][a-zA-Z_0-9]*)=([^\s]+)', line)) for line in text.splitlines() if line.startswith(prefix)]
    assembly, remote, diagnostic = (rows(p) for p in ('BENCH transfer_assembly ', 'BENCH transfer_remote ', 'BENCH transfer_point_export '))
    require(len(assembly) == len(remote) == len(diagnostic) == 1, 'Original/diagnostic BENCH coverage')
    require(int(assembly[0]['owned_vertices']) == counts['owned_vertices'] and int(assembly[0]['snapped_vertices']) == counts['projected_vertices'], 'Assembly/point count mismatch')
    require(all(int(remote[0][key]) == value for key,value in dict(moved_vertices=counts['initial_moved'],queries=counts['queries'],repaired=counts['repaired'],unresolved=counts['initial_moved']-counts['repaired']).items()), 'Original remote counters differ')
    require(all(int(diagnostic[0][key]) == counts[key] for key in ('owned_vertices','free_rows','zero_rows','projected_vertices','queries','repaired')) and diagnostic[0]['passed'] == '1', 'Diagnostic BENCH differs')
    checks = rows('DDCONF_E2 ')
    require(checks and all(int(r['zero_rows']) == counts['zero_rows'] and int(r['fine_dofs']) == counts['free_rows'] for r in checks), 'Independent E2 exact-zero/free-DOF count differs')
    return dict(log=fingerprint(path,8*1024**2), assembly=assembly[0],remote=remote[0],diagnostic=diagnostic[0],
                original_reproduction_checks=checks, analytic_reproduction_passed=all(r.get('passed') == '1' for r in checks))


def csr_check(prefix, sorted_path, max_bytes=16*1024**2):
    # Existing parser is deliberately limited to the small independent oracle.
    parser = Path(__file__).parents[3]/'verify/analyze-ddconf-transfer.py'
    spec = importlib.util.spec_from_file_location('small_transfer_csr', parser)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    matrix_path = Path(str(prefix)+'-P.bin'); files = [matrix_path]
    for label in ('x','y','z','component'):
        files.append(Path(str(prefix)+'-nonaffine-'+label+'.bin'))
    require(sum(p.stat().st_size for p in files) <= max_bytes, 'Small CSR oracle input cap')
    identities = [fingerprint(p,max_bytes) for p in files]
    matrix = module.read(matrix_path); coords = [module.read(p) for p in files[1:]]
    require(all(len(v) == matrix['shape'][0] for v in coords), 'CSR/coordinate lengths differ')
    by_point = {}; coordinate_error = 0.0
    for i,(x,y,z,component) in enumerate(zip(*coords)):
        require(all(math.isfinite(v) for v in (x,y,z,component)) and component in (0,1,2,3), 'Invalid independent component coordinate')
        # DMProjectFunction exports may round a mapped dual point slightly.
        # Only this independent small CSR join uses the existing pilot's
        # round12 convention. The original-point streams remain full precision.
        key = tuple(round(v,12) for v in (x,y,z))
        free,zero,old_xyz = by_point.get(key,(0,0,(x,y,z))); bit = 1 << int(component)
        require(not free & bit, 'Duplicate independent physical DOF')
        require(max(abs(a-b) for a,b in zip(old_xyz,(x,y,z))) <= 1e-12, 'Independent projected-coordinate collision')
        by_point[key] = free | bit, zero | bit if all(value == 0 for _,value in matrix['rows'][i]) else zero, old_xyz
    seen = 0
    for row in blocks(sorted_path):
        xyz = struct.unpack_from('<3d',row); key = tuple(round(v,12) for v in xyz)
        found = by_point.pop(key,None)
        require(found is not None and found[:2] == (row[40],row[41]), 'Point free/exact-zero masks differ from independent stored CSR')
        error = max(abs(a-b) for a,b in zip(xyz,found[2]));require(error <= 1e-12,'Independent projected-coordinate mismatch');coordinate_error = max(coordinate_error,error)
        seen += 1
    require(not by_point, 'Independent free DOFs absent from diagnostic')
    require(identities == [fingerprint(p,max_bytes) for p in files], 'CSR oracle changed')
    return dict(passed=True,point_keys=seen,free_rows=matrix['shape'][0],stored_nnz=matrix['nnz'],files=identities,csr_coordinate_decimals=12,max_projected_coordinate_error=coordinate_error,
                scope='Exact stored CSR zero values and original exported free-component coordinate keys; no tolerance applied to zero')


def original_coordinates(path,sorted_path):
    original = read(path,8*1024**2)
    require(original.get('kind') == 'ns_exo_transfer_original_coordinates' and original.get('schema_version') == 1,
            'Independent original-coordinate source required')
    require(fingerprint(original['mesh']['path'],16*1024**2) == original['mesh'], 'Small original Exodus input changed')
    expected = set()
    for point in original['coordinates']:
        require(isinstance(point,list) and len(point) == 3 and all(type(v) in (int,float) and math.isfinite(v) for v in point),'Invalid original coordinate')
        key = struct.pack('<3d',*(0.0 if v == 0 else v for v in point)); require(key not in expected,'Duplicate original physical XYZ');expected.add(key)
    count = len(expected)
    for row in blocks(sorted_path):
        require(row[:24] in expected,'Emitted point is missing/duplicate in original Exodus');expected.remove(row[:24])
        require(row[40]&8, 'This complete-point oracle is restricted to free-pressure fixtures')
    require(not expected and count > 0, 'Original vertices missing from stream')
    return dict(passed=True,point_count=count,original=fingerprint(path,8*1024**2),mesh=original['mesh'],scope='Exact full-precision raw Exodus coordinate set; free-pressure fixtures only')


def collect(args):
    start = time.monotonic(); args.output.mkdir(parents=True,exist_ok=False)
    ranks = sorted(args.directory.glob('rank-*.json')); require(len(ranks) == args.ranks, 'Missing/extra rank manifest')
    totals = [0]*9; references = []; chunks = []; pending = []; expected_global = None; raw_bytes = 0
    def flush():
        if not pending: return
        pending.sort(key=lambda row: row[:24]); path = args.output/('chunk-%06d.bin' % len(chunks))
        with path.open('xb') as stream:
            for row in pending: stream.write(row)
        chunks.append(path); pending.clear()
    for rank,path in enumerate(ranks):
        require(path.name == 'rank-%06d.json' % rank, 'Rank identity/order mismatch')
        manifest_fp = fingerprint(path); manifest = read(path)
        require(manifest.get('schema_version') == 1 and manifest.get('kind') == 'ns_exo_transfer_point_rank' and manifest.get('passed') is True and
                manifest.get('contract') == CONTRACT and manifest.get('rank') == rank and manifest.get('ranks') == args.ranks and
                manifest.get('field_components') == [3,1] and manifest.get('record_bytes') == RECORD.size, 'Rank schema/source scope')
        require(manifest['stream'] == 'rank-%06d.bin' % rank and manifest['stream_bytes'] % RECORD.size == 0, 'Stream path/length')
        stream_path = args.directory/manifest['stream']; before = stream_path.stat()
        require(not stream_path.is_symlink() and before.st_size == manifest['stream_bytes'] <= manifest['byte_caps']['rank'] and raw_bytes+before.st_size <= args.max_total_bytes, 'Stream/global size cap')
        raw_bytes += before.st_size; digest = hashlib.sha256(); local = [0]*9
        for data in blocks(stream_path):
            digest.update(data); record = decode(data,rank,args.ranks); local = [a+b for a,b in zip(local,values(record))]
            pending.append(data)
            if len(pending) == args.sort_records: flush()
        require(stable(before) == stable(stream_path.stat()), 'Producer stream changed during read')
        counts = dict(zip(NAMES,local)); require(counts == manifest['counts'] and local[0]*RECORD.size == before.st_size and local[1] == manifest['owned_rows'][1]-manifest['owned_rows'][0] and local[8] == 0, 'Rank payload/counters/zero explanation differ')
        require(all(math.isfinite(manifest[k]) and manifest[k] >= 0 for k in ('diagnostic_wall_seconds','diagnostic_cpu_seconds','diagnostic_payload_per_wall_Bps')) and manifest['process_since_start_hwm_bytes'] > 0, 'Cost/HWM evidence absent')
        if expected_global is None: expected_global = manifest['global_counts']
        require(expected_global == manifest['global_counts'] and manifest['global_exact_zero_rows'] == expected_global['zero_rows'], 'Rank collective counts differ')
        totals = [a+b for a,b in zip(totals,local)]
        references.append(dict(manifest=manifest_fp,stream=dict(path=str(stream_path.absolute()),bytes=before.st_size,sha256=digest.hexdigest()),cost={k:manifest[k] for k in ('diagnostic_wall_seconds','diagnostic_cpu_seconds','diagnostic_payload_per_wall_Bps','process_since_start_hwm_bytes')}))
    flush(); counts = dict(zip(NAMES,totals)); require(expected_global == counts and counts['projected_vertices'] == counts['initial_moved']-counts['repaired'], 'All-rank original point coverage differs')
    sorted_path = args.output/'canonical.bin'; count = canonical(chunks,sorted_path); require(count == counts['owned_vertices'], 'Sort record loss')
    result = dict(schema_version=1,kind='ns_exo_transfer_point_group',contract=CONTRACT,passed=True,ranks=args.ranks,counts=counts,
                  rank_artifacts=references,canonical=fingerprint(sorted_path,args.max_total_bytes),bench=bench_counts(args.log,counts),
                  independent_CSR=csr_check(args.csr_prefix,sorted_path),original_coordinates=original_coordinates(args.original_coordinates,sorted_path),collection_wall_seconds=time.monotonic()-start,
                  scope='Owned original points/free components/final local-projection provenance and exact assembled E-zero rows; no PDE/performance or global-outside claim')
    save(args.output/'result.json',result); return result


def compare(args):
    left,right = (read(p) for p in (args.reference,args.actual))
    for group in (left,right):
        require(group.get('kind') == 'ns_exo_transfer_point_group' and group.get('contract') == CONTRACT and group.get('passed') is True, 'Completed diagnostic group required')
        require(fingerprint(group['canonical']['path'],args.max_total_bytes) == group['canonical'], 'Canonical file drift')
    differences = dict(free_component_points=0,zero_row_points=0,projected_points=0,remote_repaired_points=0,displacement_points=0)
    li,ri = iter(blocks(left['canonical']['path'])),iter(blocks(right['canonical']['path'])); count = 0;max_difference = 0
    while True:
        a,b = next(li,None),next(ri,None)
        if a is None or b is None: require(a is b, 'Different point sets'); break
        require(a[:24] == b[:24], 'Different/renumbered physical point sets'); count += 1
        differences['free_component_points'] += a[40] != b[40]; differences['zero_row_points'] += a[41] != b[41]
        differences['projected_points'] += bool(a[45]&8) != bool(b[45]&8);differences['remote_repaired_points'] += bool(a[45]&4) != bool(b[45]&4)
        da,db = struct.unpack_from('<d',a,24)[0],struct.unpack_from('<d',b,24)[0]
        differences['displacement_points'] += da != db; max_difference = max(max_difference,abs(da-db))
    require(differences['free_component_points'] == 0, 'Actual free-component sets differ')
    result = dict(schema_version=1,kind='ns_exo_transfer_point_comparison',passed=True,comparison_completed=True,point_count=count,
                  reference=fingerprint(args.reference),actual=fingerprint(args.actual),differences=differences,
                  max_displacement_difference=max_difference,identical_projected_and_zero_sets=all(differences[k] == 0 for k in ('zero_row_points','projected_points')),
                  scope='Full coordinate-key merge. Flag/zero differences retained; not an E-value equality or geometry-outside proof')
    save(args.output,result);return result


def main():
    parser=argparse.ArgumentParser(description=__doc__); sub=parser.add_subparsers(dest='action',required=True)
    c=sub.add_parser('collect');c.add_argument('--directory',type=Path,required=True);c.add_argument('--ranks',type=int,required=True);c.add_argument('--log',type=Path,required=True);c.add_argument('--csr-prefix',type=Path,required=True);c.add_argument('--original-coordinates',type=Path,required=True);c.add_argument('--sort-records',type=int,default=32768);c.add_argument('--output',type=Path,required=True)
    c=sub.add_parser('compare');c.add_argument('--reference',type=Path,required=True);c.add_argument('--actual',type=Path,required=True);c.add_argument('--output',type=Path,required=True)
    for command in sub.choices.values():command.add_argument('--max-total-bytes',type=int,default=64*1024**2)
    args=parser.parse_args();require(0 < args.max_total_bytes <= 1024**3,'Finite cap required')
    if args.action == 'collect':require(0 < args.ranks <= 1024 and 1 <= args.sort_records <= 65536,'Bounded rank/chunk limits')
    try: result=collect(args) if args.action == 'collect' else compare(args)
    except (OSError,ValueError,KeyError,TypeError,struct.error) as error:
        failure=dict(kind='ns_exo_transfer_point_failure',passed=False,error=type(error).__name__+': '+str(error),scope='Original files/partial output retained; no repaired result')
        path=args.output/'failure.json' if args.action == 'collect' else Path(str(args.output)+'.failure.json')
        if path.parent.exists() and not path.exists():save(path,failure)
        print(json.dumps(failure));return 1
    print(json.dumps(dict(passed=result['passed'],kind=result['kind'])));return 0


if __name__ == '__main__':raise SystemExit(main())
