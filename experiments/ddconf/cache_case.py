#!/usr/bin/env python3
"""Create a fresh admitted-cache case while retaining its original physics profile."""
import argparse
import copy
import json
from pathlib import Path
import sys

import run as entry


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=entry.DEFAULT_ROOT)
    parser.add_argument('--base-manifest', default='experiments/ddconf/manifest-large-v4.json')
    parser.add_argument('--case', default='fine1-red1')
    parser.add_argument('--new-case', default='fine1-red1-cache')
    parser.add_argument('--admission', required=True)
    parser.add_argument('--cache', help='Project-relative copy of the admitted cache; defaults to the receipt path')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    try:
        root = args.root.resolve()
        base_path, base = entry.load_manifest(root, args.base_manifest)
        original = base['cases'][args.case]
        if original.get('mesh_format', 'exodus') != 'exodus' or args.new_case in base['cases']:
            raise entry.Invalid('Use an original Exodus case and a fresh case name')
        source = entry.in_root(root, original.get('bc_source_mesh', original['mesh']))
        admission_path = entry.in_root(root, args.admission)
        admission = entry.read_json(admission_path)
        cache = entry.in_root(root, args.cache or admission['cache']['path'])
        entry.check_cache_admission(root, admission_path, {'mesh': cache, 'bc_source': source})
        output = entry.in_root(root, args.output, require=False)
        provenance_path = output.with_suffix(output.suffix + '.provenance.json')
        if output.exists() or provenance_path.exists():
            raise FileExistsError('A manifest or provenance receipt already exists; use a new output')
        data = copy.deepcopy(base)
        case = copy.deepcopy(original)
        case.update({'mesh': cache.relative_to(root).as_posix(), 'mesh_format': 'petsc_hdf5',
                     'mesh_name': 'ns_exo_topology', 'bc_source_mesh': source.relative_to(root).as_posix(),
                     'mesh_cache_admission': admission_path.relative_to(root).as_posix()})
        data['cases'][args.new_case] = case
        data['title'] = base.get('title', 'ns-exo experiment') + ' / admitted cache'
        # Validate the common closure through the same public gate used by solver runs.
        _, _, closure = entry.selected_inputs(root, data, args.new_case, 'ras')
        proofs = entry.case_cache_proof_inputs(root, case)
        provenance = {'schema_version': 1, 'kind': 'ns_exo_admitted_case_manifest',
                      'passed': True, 'base_manifest': entry.file_fingerprint(base_path),
                      'original_case': args.case, 'new_case': args.new_case,
                      'admission': entry.file_fingerprint(admission_path),
                      'reader_ranks': admission['verification']['reader_ranks'],
                      'inputs': entry.input_records(closure, root), 'proof_inputs': proofs,
                      'unchanged_profiles_and_methods': data['profiles'] == base['profiles'] and data['methods'] == base['methods'],
                      'scope': 'Admitted input mapping only; no mesh construction or PDE success is inferred.'}
        output.parent.mkdir(parents=True, exist_ok=True)
        for path, value in ((output, data), (provenance_path, provenance)):
            with path.open('x', encoding='utf-8', newline='\n') as stream:
                json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
                stream.write('\n')
        print(json.dumps({'manifest': str(output), 'case': args.new_case, 'reader_ranks': provenance['reader_ranks']}))
        return 0
    except (entry.Invalid, OSError, KeyError, TypeError, ValueError) as error:
        print('ddconf-cache-case: ' + str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
