"""Build the portable x64 comparison archive from Git and pinned vendor zips."""
import argparse
import hashlib
import io
import json
import subprocess
import urllib.request
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[2]
BASE = "d1e3421fe9102d160e09a892da9ea69c30536514"
VENDORS = {
    "https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip":
        "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964",
    ("https://files.pythonhosted.org/packages/f5/a6/6228daf3b34fcc1a168870ccb88caa62eebf29b526970da7ec22ed2571c7/"
     "pyyaml-6.0.5-cp314-cp314-win_amd64.whl"):
        "141dbb7ddd9207ca020721adc8e4ab8ace1e05303a9c92d0d22f1a40201d30e1",
}
PACKAGE = "TidyC-Scan-Compare"
CORE = ("__init__", "analyzer", "files", "models", "paths", "policy", "safety", "scanner", "utils")
RULES = ("safe_cleanup", "app_signatures", "heuristic_patterns")


def sources(root):
    tool = root / "scripts" / "scan_compare"
    files = {"Start.cmd": (tool / "Start.cmd").read_bytes(), "LICENSE": (root / "LICENSE").read_bytes()}
    for script in ("compare.py", "windows_job.py", "report.py"):
        files["app/" + script] = (tool / script).read_bytes()

    names = [f"core/{key}.py" for key in CORE] + [f"rules/{key}.yaml" for key in RULES]
    names.append("scripts/powershell/scan_system.ps1")
    digest = hashlib.sha256()
    for name in names:
        old = subprocess.check_output(["git", "show", f"{BASE}:{name}"], cwd=root)
        new = (root / name).read_bytes()
        if name.endswith(".ps1"):
            old = old.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        if name.startswith("rules/") and old != new:
            raise ValueError("Rule sets differ. Use an identical rule set for comparison.")
        files[f"app/A/{name}"], files[f"app/B/{name}"] = old, new
        digest.update(name.encode() + b"\0" + new)
    files["app/build.json"] = json.dumps(dict(baseline=BASE, candidate=digest.hexdigest(),
                                              python="3.14.11", pyyaml="6.0.5")).encode()
    return files


def checked_zip(path, expected):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f"Checksum mismatch: {path.name}")
    return ZipFile(io.BytesIO(raw))


def build(archives, output):
    files = sources(ROOT)
    for url, expected in VENDORS.items():
        path = archives / url.rsplit("/", 1)[1]
        if not path.exists():
            archives.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(url, timeout=120) as response:
                path.write_bytes(response.read())
        with checked_zip(path, expected) as vendor:
            for info in vendor.infolist():
                if not info.is_dir():
                    files["runtime/" + info.filename] = vendor.read(info)
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w") as archive:
        for name, content in sorted(files.items()):
            archive.writestr(ZipInfo(f"{PACKAGE}/{name}"), content, compress_type=ZIP_DEFLATED)
    print(output)
    print("SHA256", hashlib.sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--archives", type=Path, default=ROOT / "build" / "scan-compare")
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / (PACKAGE + "-Windows-x64.zip"))
    args = parser.parse_args()
    build(args.archives, args.output)
