#!/usr/bin/env python3
"""Serial converter: ns-exo checkpoints -> one VTKHDF time series (no MPI, no dump).

Checkpoint layout (verified against ckptstats and the known t=2.40 pressure):
    point-major, per vertex in global (rank-major) order:
        [p]              if the vertex velocity is constrained
        [p, vx, vy, vz]  if free
    => n = NV + 3*NFREE,  NFREE = (n-NV)/3

The free/constrained mask is recovered from ONE checkpoint taken at a phase where
|p| >> |v| (late diastole), by a greedy walk that is accepted only when it
reproduces exactly NFREE free vertices and consumes exactly n values.

Usage:
  ckpt2vtkhdf_serial.py -layout DIR -ckpt DIR -o OUT.vtkhdf [-n N] [-infer FILE] [-check]
"""
import argparse, base64, json, os, struct, sys, time
import numpy as np
import h5py

VDT = np.dtype([("pid", "<i8"), ("xyz", "<f8", (3,)), ("nvcomp", "<i4"), ("npcomp", "<i4")])


def read_meta(d):
    lines = [l.strip() for l in open(os.path.join(d, "meta.txt")) if l.strip()]
    nranks = nv = nc = 0
    rnv, rnc = [], []
    for l in lines[1:]:
        p = l.split()
        if p[0] == "RANKS": nranks = int(p[1])
        elif p[0] == "NV": nv = int(p[1])
        elif p[0] == "NC": nc = int(p[1])
        elif len(p) == 2 and p[0].lstrip("-").isdigit():
            rnv.append(int(p[0])); rnc.append(int(p[1]))
    assert len(rnv) == nranks, (len(rnv), nranks)
    return nranks, nv, nc, rnv, rnc


def read_ckpt(path):
    with open(path, "rb") as f:
        cls, n = struct.unpack(">ii", f.read(8))
        a = np.fromfile(f, dtype=">f8", count=n).astype(np.float64)
    assert a.size == n, (path, a.size, n)
    return a


def infer_mask(a, NV, NFREE, thr):
    free = np.zeros(NV, dtype=bool)
    k = 0
    n = a.size
    for i in range(NV):
        if k >= n:
            return None
        k += 1                      # pressure of this vertex
        if k < n and abs(a[k]) < thr:
            k += 3                  # vx, vy, vz
            if k > n:
                return None
            free[i] = True
    if k != n or int(free.sum()) != NFREE:
        return None
    return free



def read_inlet_sidecar(path, vstart, pmin):
    """Per-step inlet values written by the solver into ckpt_NNNNNN.json.

    Blob: int32 nranks | int32 count[nranks] | for each rank count*4 doubles
    (local point id, vx, vy, vz).  Returns (vertex_index, values) or None.
    """
    js = os.path.splitext(path)[0] + ".json"
    if not os.path.exists(js):
        return None
    try:
        with open(js, "r") as fh:
            meta = json.load(fh)
    except Exception:
        return None
    b = meta.get("inlet")
    if not b:
        return None
    raw = base64.b64decode(b)
    nr = int(np.frombuffer(raw, dtype="<i4", count=1, offset=0)[0])
    counts = np.frombuffer(raw, dtype="<i4", count=nr, offset=4).astype(np.int64)
    off = 4 + 4 * nr
    n = int(counts.sum())
    if n == 0:
        return None
    rec = np.frombuffer(raw, dtype="<f8", count=n * 4, offset=off).reshape(n, 4)
    vid = np.empty(n, dtype=np.int64)
    pos = 0
    for r in range(nr):
        c = int(counts[r])
        if c:
            vid[pos:pos + c] = vstart[r] + (rec[pos:pos + c, 0].astype(np.int64) - pmin[r])
            pos += c
    return vid, rec[:, 1:4]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-layout", required=True)
    ap.add_argument("-ckpt", required=True)
    ap.add_argument("-o", required=True)
    ap.add_argument("-n", type=int, default=0)
    ap.add_argument("-infer", default="")
    ap.add_argument("-check", action="store_true")
    args = ap.parse_args()

    nranks, nv, nc, rnv, rnc = read_meta(args.layout)
    files = sorted(f for f in os.listdir(args.ckpt) if f.startswith("ckpt_") and f.endswith(".bin"))
    if args.n: files = files[:args.n]
    print("layout: %d ranks, nv=%d nc=%d, frames=%d" % (nranks, nv, nc, len(files)), flush=True)

    probe = args.infer or os.path.join(args.ckpt, max(files))
    a = read_ckpt(probe)
    assert (a.size - nv) % 3 == 0, (a.size, nv)
    nfree = (a.size - nv) // 3
    print("probe %s: n=%d nfree=%d" % (os.path.basename(probe), a.size, nfree), flush=True)
    free = None
    for thr in [5000.0, 2000.0, 1000.0, 500.0, 2e4, 1e4]:
        t0 = time.time()
        m = infer_mask(a, nv, nfree, thr)
        print("  mask thr=%-8g -> %s (%.1fs)" % (thr, "OK" if m is not None else "no", time.time() - t0), flush=True)
        if m is not None:
            free = m; break
    if free is None:
        print("could not infer mask", file=sys.stderr); return 1
    # packed index of each vertex: i + 3 * (#free before i)
    starts = np.arange(nv, dtype=np.int64) + 3 * np.concatenate(([0], np.cumsum(free)[:-1]))
    fidx = np.where(free)[0]
    vidx = starts[fidx]
    print("mask: free=%d constrained=%d" % (fidx.size, nv - fidx.size), flush=True)

    # layout: coordinates + cells
    xs = []
    pmin = np.zeros(nranks, dtype=np.int64)
    for r in range(nranks):
        with open(os.path.join(args.layout, "rank_%04d.vert.bin" % r), "rb") as f:
            n = struct.unpack("<q", f.read(8))[0]
            assert n == rnv[r]
            b = np.fromfile(f, dtype=VDT, count=n)
        xs.append(b["xyz"].astype(np.float64))
        pmin[r] = b["pid"].min() if n else 0
    xyz = np.concatenate(xs)
    del xs
    vstart = np.zeros(nranks + 1, dtype=np.int64)
    np.cumsum(rnv, out=vstart[1:])
    print("vertices read", flush=True)

    conn = np.zeros(4 * nc, dtype=np.int32)
    k = 0
    for r in range(nranks):
        with open(os.path.join(args.layout, "rank_%04d.cell.bin" % r), "rb") as f:
            n = struct.unpack("<q", f.read(8))[0]
            a2 = np.fromfile(f, dtype="<i8", count=4 * n).astype(np.int64)
        vr = a2 >> 32
        vp = a2 & 0xffffffff
        gid = vstart[vr] + (vp - pmin[vr])
        conn[k:k + 4 * n] = gid.astype(np.int32)
        k += 4 * n
    print("cells read", flush=True)

    if args.check:
        for fn in files[:2]:
            a = read_ckpt(os.path.join(args.ckpt, fn))
            p = a[starts]
            v = np.zeros((nv, 3))
            v[fidx] = a[vidx[:, None] + np.array([1, 2, 3])]
            print("%s p[0:5]=%s p_mean=%.1f |v|max=%.2f v[0]=%s" % (
                fn, np.array2string(p[:5], precision=1), p.mean(), np.abs(v).max(),
                np.array2string(v[0], precision=3)))
        return

    # inlet profile table (682 inlet vertices x 80 phases, extracted once from a
    # validated in-solver export); the checkpoints carry no boundary dofs.
    inlet_idx = prof_tab = None
    pp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "inlet_profile_wholebody.npz")
    if os.path.exists(pp):
        z = np.load(pp)
        inlet_idx, prof_tab = z["inlet"], z["prof"]
        print("inlet profile: %d vertices x %d phases" % (inlet_idx.size, prof_tab.shape[0]), flush=True)

    steps = len(files)
    with h5py.File(args.o, "w") as h5:
        # VTKHDF version 2 layout (what ParaView 6 requires): per-step NumberOf*
        # arrays and Steps/PointOffsets, like the in-solver -vtkhdf_file export.
        g = h5.create_group("VTKHDF")
        g.attrs.create("Type", np.bytes_("UnstructuredGrid"))
        g.attrs.create("Version", np.array([2, 0], dtype=np.int32))
        g.create_dataset("NumberOfPoints", data=np.full(steps, nv, dtype=np.int64))
        g.create_dataset("NumberOfCells", data=np.full(steps, nc, dtype=np.int64))
        g.create_dataset("NumberOfConnectivityIds", data=np.full(steps, conn.size, dtype=np.int64))
        g.create_dataset("Points", data=xyz.astype(np.float32))
        g.create_dataset("Connectivity", data=conn)
        g.create_dataset("Offsets", data=(4 * np.arange(nc + 1, dtype=np.int32)))
        g.create_dataset("Types", data=np.full(nc, 10, dtype=np.uint8))
        del conn
        pd = g.create_group("PointData")
        dv = pd.create_dataset("velocity", shape=(steps * nv, 3), dtype=np.float32, chunks=(nv, 3))
        dp = pd.create_dataset("pressure", shape=(steps * nv,), dtype=np.float32, chunks=(nv,))
        sg = g.create_group("Steps")
        sg.attrs["NSteps"] = np.array([steps], dtype=np.int64)
        vals = sg.create_dataset("Values", data=np.zeros(steps, dtype=np.float64))
        off = np.arange(steps, dtype=np.int64) * nv
        for n in ("PointOffsets", "CellOffsets", "ConnectivityIdOffsets", "PartOffsets"):
            sg.create_dataset(n, data=np.zeros(steps, dtype=np.int64))
        offs = sg.create_group("PointDataOffsets")
        offs.create_dataset("velocity", data=off)
        offs.create_dataset("pressure", data=off)
        for k, fn in enumerate(files):
            a = read_ckpt(os.path.join(args.ckpt, fn))
            p = a[starts]
            v = np.zeros((nv, 3), dtype=np.float64)
            tgt = fidx + 1
            ok = tgt < nv
            v[tgt[ok]] = a[vidx[ok][:, None] + np.array([1, 2, 3])]
            side = read_inlet_sidecar(os.path.join(args.ckpt, fn), vstart, pmin)
            if side is not None:
                v[side[0]] = side[1]
            elif prof_tab is not None:
                ph = int(round(((float(fn.split("_")[1].split(".")[0]) * 0.01) % 0.8) / 0.01)) % 80
                v[inlet_idx] = prof_tab[(ph - 1) % 80]
            dv[k * nv:(k + 1) * nv] = v.astype(np.float32)
            dp[k * nv:(k + 1) * nv] = p.astype(np.float32)
            vals[k] = float(fn.split("_")[1].split(".")[0]) * 0.01
            if k % 10 == 0 or k + 1 == steps:
                print("  frame %d/%d %s p_mean=%.1f |v|max=%.2f" % (
                    k + 1, steps, fn, p.mean(), np.abs(v).max()), flush=True)
    print("wrote %s" % args.o, flush=True)


if __name__ == "__main__":
    main()

