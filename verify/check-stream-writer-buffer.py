#!/usr/bin/env python3
"""Check both standalone sorters against physical records split into 128 shards.

This exercises all 192 bucket writers, full and partial buffer flushes, and
interleaved E/I/L inputs. It neither runs MPI nor establishes a speedup, a large
input admission, or PDE correctness. Keep this output even on failure.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess


def fingerprint(path):
    return {"path": str(path.resolve()), "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sha256-backend", choices=("portable", "openssl-evp"), default="portable")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    spec = importlib.util.spec_from_file_location("physical_records", Path(__file__).with_name("check-ddconf-mesh-stream.py"))
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    data = fixture.records(*fixture.box(12))
    widths = {"E": 104, "I": 128, "L": 120}
    inputs, lines = [], []
    # Actual distributed manifests interleave the three streams per rank.
    for rank in range(128):
        for kind, rows in data.items():
            path = output / ("rank-%03d-%s.bin" % (rank, kind))
            path.write_bytes(b"".join(reversed(rows[rank::128])))
            item = fingerprint(path)
            inputs.append(item)
            lines.append("%s\t%d\t%s\t%s\n" % (kind, item["bytes"], item["sha256"], path))
    plan = output / "input-plan.tsv"
    plan.write_text("".join(lines))
    registry = output / "registry.tsv"
    registry.write_text("".join("-1\t1\t" + name + "\n" for name in fixture.NAMES))
    report = {"schema_version": 1, "kind": "ns_exo_bounded_writer_small_differential",
              "passed": False, "scope": "standalone physical-record check, no MPI/PETSc/large admission/performance claim",
              "fixture": {"shards": 128, "input_files": len(inputs), "buckets_per_kind": 64,
                          "records": {k: len(v) for k, v in data.items()},
                          "input_bytes": sum(x["bytes"] for x in inputs)},
              "input_fingerprints": inputs, "runs": []}
    try:
        expected = {k: b"".join(sorted(v)) for k, v in data.items()}
        for name, driver in (("baseline", args.baseline), ("candidate", args.candidate)):
            directory = output / name
            directory.mkdir()
            command = [str(driver.resolve()), "--sha256-backend", args.sha256_backend,
                       "--mode", "sort", "--plan", str(plan), "--registry", str(registry),
                       "--output", str(directory), "--buffer-mib", "1", "--bucket-bits", "6",
                       "--disk-limit-bytes", str(256 * 1024**2)]
            with (output / (name + ".stdout")).open("x") as stdout, (output / (name + ".stderr")).open("x") as stderr:
                process = subprocess.run(command, stdout=stdout, stderr=stderr, timeout=120)
            row = {"name": name, "driver": fingerprint(driver), "command": command, "exit_code": process.returncode}
            report["runs"].append(row)
            assert process.returncode == 0, name
            result = json.loads((directory / "driver-result.json").read_text())
            assert result["passed"] and result["geometry"]["passed"] and result["bucket_bits"] == 6
            assert json.loads((directory / "cleanup-complete.json").read_text())["passed"]
            row["canonical"] = {}
            for kind, files in result["streams"].items():
                assert len(files) == 64
                records, entries = [], []
                for item in files:
                    path = Path(item["path"])
                    payload = path.read_bytes()
                    assert fingerprint(path)["sha256"] == item["sha256"]
                    assert len(payload) == item["bytes"] == item["records"] * widths[kind]
                    records.extend(payload[n:n + widths[kind]] for n in range(0, len(payload), widths[kind]))
                    entries.append({k: item[k] for k in ("bytes", "records", "record_bytes", "sha256")})
                assert b"".join(sorted(records)) == expected[kind], (name, kind)
                row["canonical"][kind] = entries
            row["passed"] = True
        assert report["runs"][0]["canonical"] == report["runs"][1]["canonical"]
        assert inputs == [fingerprint(Path(x["path"])) for x in inputs]
        report["passed"] = True
    finally:
        (output / "result.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"passed": report["passed"], "fixture": report["fixture"], "result": str(output / "result.json")}))


if __name__ == "__main__":
    main()
