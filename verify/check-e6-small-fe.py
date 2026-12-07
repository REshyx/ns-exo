"""Pure controller/refusal controls; optional closed real geometry replay."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('small_e6',ROOT/'experiments/ddconf/numerics/e6_small_fe.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--closed-inputs',type=Path)
    parser.add_argument('--geometry',choices=tuple(tool.GEOMETRIES),default=tool.Y30.name)
    args = parser.parse_args()
    geometry = tool.GEOMETRIES[args.geometry]
    checks = []
    def check(name, value):
        assert value,name
        checks.append(dict(name=name,passed=True))
    def reject(name, function):
        try:
            function()
        except (ValueError,OSError,KeyError,TypeError):
            checks.append(dict(name=name,passed=True))
            return
        raise AssertionError(name)
    with tempfile.TemporaryDirectory() as directory:
        d = Path(directory)
        for name,raw in [('duplicate',b'{"a":1,"a":2}'),('nonfinite',b'{"a":1e999}'),('nan',b'{"a":NaN}')]:
            p = d/name
            p.write_bytes(raw)
            reject(name,lambda p=p:tool.read(p))
        p = d/'too-large'
        p.write_bytes(b'x'*1025)
        reject('metadata-pre-read-cap',lambda:tool.read(p,1024))
        require_file = d/'empty-closure.json'
        tool.save(require_file,dict(kind='ns_exo_e6_y30_k32_closed_inputs',geometry_archive_index_sha256=tool.GEOMETRY_INDEX,files=[]))
        reject('closure-cannot-drop-required-proofs',lambda:tool.validate_geometry(d,tool.read(require_file)))
        reject('wrong-original-geometry-index',lambda:tool.validate_geometry(d,dict(kind='ns_exo_e6_y30_k32_closed_inputs',geometry_archive_index_sha256='0'*64)))
        reject('fresh-output-cannot-overwrite',lambda:tool.save(require_file,{}))
    entry = tool.load_module('original_entry',ROOT/'experiments/ddconf/run.py')
    for phase,methods,ranks_list in [('mesh',['e6-'+m for m in tool.METHODS],[1]),('linear',['ras']+['e6-'+m for m in tool.METHODS],tool.RANKS)]:
        for ranks in ranks_list:
            for method in methods:
                command = tool.public_args(Path('/isolated/ns-exo'),Path('/isolated/ns-exo/runs/inputs/manifest.json'),'dry-run',phase,method,ranks,geometry)
                parsed = entry.parse_arguments(command[3:])
                check('official-parser-'+phase+'-'+method+'-p'+str(ranks),parsed.case==geometry.manifest_case and parsed.campaign==geometry.campaign and parsed.ranks==ranks and parsed.method==method and parsed.frozen_export==(phase=='linear') and parsed.role=='validation')
    left = dict(options={'-mesh':'fine.e','-bc_config':'BC.json','-nu':'.03','-dt':'.001','-ksp_rtol':'1e-4'},metadata={'shared_configuration_sha256':'fixed','executable':{'sha256':tool.BINARY}})
    right = copy.deepcopy(left)
    right['options'].update({'-mesh_coarse':'new-coarse.e','-mesh_coarse_repart':'wrap','-bench_coarse_weight':'1','-log_view':':new.log'})
    tool.same_fine_operator(left,right)
    check('only-declared-coarse-and-output-differences',True)
    for flag in ('-mesh','-bc_config','-nu','-dt','-ksp_rtol'):
        bad = copy.deepcopy(right)
        bad['options'][flag] = 'changed'
        reject('physics-or-input-change-'+flag,lambda bad=bad:tool.same_fine_operator(left,bad))
    for key in ('shared_configuration_sha256','executable'):
        bad = copy.deepcopy(right)
        bad['metadata'][key] = 'different' if key!='executable' else {'sha256':'0'*64}
        reject('different-'+key,lambda bad=bad:tool.same_fine_operator(left,bad))
    if args.closed_inputs:
        closure = tool.read(args.closed_inputs/'closure.json')
        records = tool.validate_geometry(args.closed_inputs,closure,geometry)
        check('closed-2192519-real-original-geometries',set(records)==set(tool.METHODS))
        other = next(g for g in tool.GEOMETRIES.values() if g != geometry)
        reject('other-case-originals',lambda:tool.validate_geometry(args.closed_inputs,closure,other))
        reject('wrong-coarse-digest',lambda:tool.validate_geometry(args.closed_inputs,closure,geometry._replace(coarse_sha=other.coarse_sha)))
        reject('wrong-predicted-DOF',lambda:tool.validate_geometry(args.closed_inputs,closure,geometry._replace(coarse_dofs=other.coarse_dofs)))
    tool.save(args.output,dict(kind='ns_exo_e6_small_FE_controller_controls',passed=True,checks=checks,
        scope='Metadata/source controls and optional closed geometry replay, no compute or FE qualification',
        new_MPI=0,new_scheduler_queries=0,new_submissions=0,sources=[tool.fp(Path(__file__)),tool.fp(Path(tool.__file__))]))
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':
    main()
