#!/usr/bin/env python3
"""Build the source-and-input bundle, excluding run history and PETSc binaries."""
import argparse
from datetime import datetime
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path)
args = parser.parse_args()
output = (args.output or root / "dist" / ("ns-exo-source-inputs-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".tar.gz")).resolve()
if output.exists():
    raise FileExistsError("Choose a new output filename: " + str(output))
subprocess.run([sys.executable, str(root / "tools/check-inputs.py")], check=True)
selected = []
for name in ("src", "recipes", "cases", "geometry", "tools", "config"):
    for directory, folders, files in os.walk(str(root / name), followlinks=False):
        folders[:] = sorted(name for name in folders if name not in ("logs", "vtk", "__pycache__"))
        selected.append(Path(directory))
        selected.extend(Path(directory) / name for name in sorted(files) if not name.endswith(".pyc"))
selected += [root / name for name in ("Makefile", "dawn-env.sh", "PORTABLE.md", ".gitignore")]
output.parent.mkdir(parents=True, exist_ok=True)
temporary = output.with_name("." + output.name + ".partial")
if temporary.exists():
    raise FileExistsError(str(temporary))
checksums = []
generated_mtime = int((root / "PORTABLE.md").stat().st_mtime)
def checksum(path):
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1048576), b""):
            value.update(block)
    return value.hexdigest()
with tarfile.open(str(temporary), "w:gz", compresslevel=6) as archive:
    for path in sorted(set(selected)):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            target = path.resolve()
            if os.path.commonpath([str(root), str(target)]) != str(root):
                raise ValueError("External package link: " + str(path))
        archive.add(str(path), arcname="ns-exo/" + relative, recursive=False)
        if path.is_file():
            checksums.append(checksum(path) + "  " + relative)
    categories = set((root / "recipes").glob("work*/[01][0-9]_*"))
    categories.update((root / "recipes").glob("work6-*"))
    for path in sorted(categories):
        for name in ("logs", "vtk"):
            info = tarfile.TarInfo("ns-exo/" + str(path.relative_to(root)) + "/" + name)
            info.type = tarfile.DIRTYPE
            info.mode = 0o775
            info.mtime = generated_mtime
            archive.addfile(info)
    for name in ("runs", "build"):
        info = tarfile.TarInfo("ns-exo/" + name)
        info.type = tarfile.DIRTYPE
        info.mode = 0o775
        info.mtime = generated_mtime
        archive.addfile(info)
    readme = (root / "PORTABLE.md").read_bytes()
    info = tarfile.TarInfo("ns-exo/README.md")
    info.size = len(readme)
    info.mode = 0o664
    info.mtime = generated_mtime
    archive.addfile(info, io.BytesIO(readme))
    checksums.append(hashlib.sha256(readme).hexdigest() + "  README.md")
    manifest = ("\n".join(checksums) + "\n").encode()
    info = tarfile.TarInfo("ns-exo/PACKAGE.sha256")
    info.size = len(manifest)
    info.mode = 0o664
    info.mtime = generated_mtime
    archive.addfile(info, io.BytesIO(manifest))
os.replace(str(temporary), str(output))
sha = checksum(output)
output.with_name(output.name + ".sha256").write_text(sha + "  " + output.name + "\n")
print("Bundle: " + str(output))
print("Bytes: " + str(output.stat().st_size))
print("SHA256: " + sha)
