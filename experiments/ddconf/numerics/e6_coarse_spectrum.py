"""Measure transfer and Galerkin singular values from small, closed E6 exports."""
import argparse
from pathlib import Path

import numpy as np
import scipy
from scipy.linalg import svdvals
from scipy.sparse import csr_matrix

from compare_dofs import keyed_dofs
from compare_frozen import read_csr
from e6_small_fe import GEOMETRIES
from e6_small_fe_replay import checked_archive
from transfer_point_compare import fingerprint,read,require,save


def csr(path):
    nr,nc,lengths,indices,values=read_csr(path)
    indptr=np.r_[0,np.cumsum(lengths)]
    return csr_matrix((np.asarray(values),np.asarray(indices),indptr),shape=(nr,nc))


def spectrum(values,shape):
    s=np.sort(values)[::-1]
    require(s.size==min(shape) and np.isfinite(s).all() and s[0]>0, 'Incomplete singular value spectrum')
    threshold=max(shape)*np.finfo(float).eps*s[0]
    return dict(shape=list(shape),sigma_max=float(s[0]),sigma_min=float(s[-1]),smallest_five=s[-5:].tolist(),
                numerical_rank_threshold=float(threshold),below_numerical_rank_threshold=int(np.count_nonzero(s<=threshold)),
                below_relative_1e_12=int(np.count_nonzero(s<=1e-12*s[0])),
                sigma_min_over_max=float(s[-1]/s[0]))


def measure(root,geometry,method,ranks):
    path=root/'execution-001'/f'transfer-{method}-p{ranks}'
    public=root/'ns-exo/runs/ddconf'/geometry.campaign/f'linear-e6-{method}-p{ranks}'
    opfile=public/'frozen-jacobian.bin'
    transferfile=path/'transfer-P.bin'
    e=csr(transferfile)
    j=csr(opfile)
    rows=list(keyed_dofs(path/'transfer-nonaffine')[0])
    cols=list(keyed_dofs(path/'transfer-coarse-sample')[0])
    fine_order=list(keyed_dofs(public/'frozen-rhs')[0])
    require(e.shape==(geometry.fine_dofs,geometry.coarse_dofs) and
            len(cols)==e.shape[1] and len(rows)==e.shape[0] and j.shape==(len(rows),len(rows)), 'Space mismatch')
    index={key:i for i,key in enumerate(rows)}
    require(index.keys()==set(fine_order), 'Different fine equation and transfer DOFs')
    e=e[[index[k] for k in fine_order],:].tocsr()
    e.eliminate_zeros()
    f=np.array([k[0] for k in fine_order])
    c=np.array([k[0] for k in cols])
    rpos,cpos=e.nonzero()
    require(np.array_equal(f[rpos],c[cpos]), 'Transfer contains cross-component coefficients')
    blocks=[]
    for i in range(4):
        block=e[f==i,:][:,c==i].toarray()
        require(block.shape[0]>=block.shape[1]>0,'Cannot combine block singular values')
        blocks.append(svdvals(block,overwrite_a=True,check_finite=True))
    product=(e.T @ (j @ e)).tocsr()
    result=read(public/'result.json')
    original=result['records']['linear'][0]
    return dict(method=method,ranks=ranks,public_accepted=result['passed'],
                observed_iterations=int(original['iterations']),reported_true_residual=float(original['true_residual']),
                inputs=dict(J=fingerprint(opfile)['sha256'],E=fingerprint(transferfile)['sha256'],
                            original_public_result=fingerprint(public/'result.json')['sha256']),
                exact_zero_rows=int(np.count_nonzero(e.getnnz(axis=1)==0)),exact_zero_columns=int(np.count_nonzero(e.getnnz(axis=0)==0)),
                transfer=spectrum(np.concatenate(blocks),e.shape),
                galerkin=spectrum(svdvals(product.toarray(),overwrite_a=True,check_finite=True),product.shape))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive',type=Path,required=True)
    p.add_argument('--replay',type=Path,required=True)
    p.add_argument('--ranks',type=int,choices=(1,2,4),nargs='+',default=[1])
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    replay=read(args.replay)
    require(replay.get('replay_completed') and not replay['performance_qualified'],'Expected independent closed FE replay')
    archive=checked_archive(args.archive,replay['archive']['index_sha256'])
    require(archive==replay['archive'] and len(set(args.ranks))==len(args.ranks),'Archive or rank selection differs')
    geometry=GEOMETRIES[replay['geometry']]
    output=[measure(args.archive,geometry,m,n) for n in args.ranks for m in ('V','P')]
    save(args.output,dict(kind='ns_exo_small_FE_singular_values',geometry=geometry.name,original_archive=archive,
         numpy=np.__version__,scipy=scipy.__version__,replay_sha256=fingerprint(args.replay)['sha256'],observations=output,
         scope='Double-precision SVD of captured transfer and independently reconstructed E^T J E in unscaled physical units; diagnostic for the captured discrete operators.'))
