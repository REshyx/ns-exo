#!/usr/bin/env python3
"""Check exact source extraction without running a remesher or MPI."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'experiments/ddconf'))
import parmmg_interface_probe as probe


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--production-source',type=Path);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    data=args.production_source.read_bytes() if args.production_source else subprocess.check_output(['git','show',probe.V6_SOURCE+':src/fem/ns_exo_overlap_test.cxx'],cwd=ROOT)
    assert hashlib.sha256(data).hexdigest()==probe.V6_MAIN_SHA
    checks=[];lines=data.splitlines()
    for name,first,last in [('MeshCountCells',1561,1570),('CoarsenMeshParMMG',1900,2064)]:
        body=probe.extract_function(data,name);assert body==b'\n'.join(lines[first-1:last]);checks.append('exact_pinned_line_slice_'+name)
    sample=b'''prefix
static PetscErrorCode Example(DM dm) { /* } */
const char *x = "\\\"}"; // }
if (1) { return 0; } return 1;
}
suffix
'''
    body=probe.extract_function(sample,'Example');assert body.endswith(b'\n}') and b'suffix' not in body;checks.append('braces_in_comments_literals_are_not_structure')
    for name,text in [('missing_name',sample.replace(b'Example',b'Other')),('unbalanced',b'static PetscErrorCode Example(DM dm) {')]:
        try:probe.extract_function(text,'Example')
        except ValueError:checks.append(name)
        else:raise AssertionError(name)
    cpp=(ROOT/'verify/parmmg-interface-probe.cxx').read_text(encoding='utf-8')
    assert 'CoarsenMeshParMMG(dm, 1, PETSC_FALSE)' in cpp and 'hsiz == (PetscReal)0.23' in cpp
    assert 'iterations >= 1 && iterations <= 3' in cpp and '"wx"' in cpp;checks.append('bounded_original_one_level_hsiz_route_and_fresh_outputs')
    assert cpp.index('PetscCheck(!serialFirst')<cpp.index('CoarsenMeshParMMG(dm, 1, PETSC_FALSE)');checks.append('unsupported_serial_first_rejected_before_original_body')
    result=dict(schema_version=1,kind='ns_exo_parmmg_interface_source_controls',passed=True,checks=checks,
        production_source_sha256=probe.V6_MAIN_SHA,source=probe.fingerprint(__file__),actual_compile=False,actual_mpi_executed=False,pde_qualified=False)
    with args.output.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
