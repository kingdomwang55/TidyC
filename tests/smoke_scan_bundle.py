"""Exercise both packaged scanners on Windows with a known old file."""
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from zipfile import ZipFile


def main():
    archive = Path(__file__).resolve().parents[1] / "dist" / "TidyC-Scan-Compare-Windows-x64.zip"
    with tempfile.TemporaryDirectory(prefix="TidyC 测试 ") as folder:
        root = Path(folder)
        with ZipFile(archive) as bundle:
            bundle.extractall(root)
        app = root / "TidyC-Scan-Compare"
        assert (app / "Start.cmd").is_file()
        local = root / "Local"
        roaming = root / "Roaming"
        roaming.mkdir()
        sample = local / "Temp" / "comparison-probe.tmp"
        sample.parent.mkdir(parents=True)
        sample.write_bytes(b"read only")
        old = time.time() - 3 * 86400
        os.utime(sample, (old, old))
        result = subprocess.run(
            [str(app / "runtime" / "python.exe"), "-I", "-B", "-X", "utf8",
             "app/compare.py", "--pairs", "1"],
            cwd=app, env=dict(os.environ, LOCALAPPDATA=str(local), APPDATA=str(roaming)),
            timeout=720,
        )
        report, = (app / "Results").glob("*/summary.json")
        assert report.with_name("report.html").is_file()
        data = json.loads(report.read_text(encoding="utf-8"))
        # Live Windows caches may change between scans on the hosted runner.
        assert (result.returncode, data["status"]) in {(0, "ok"), (2, "different")}, data["message"]
        assert [row["side"] for row in data["samples"]] == ["A", "B"]
        assert all(row["candidate_count"] >= 1 for row in data["samples"])
        assert sample.read_bytes() == b"read only"
        print("Both packaged scanners completed and preserved the test file.")


if __name__ == "__main__":
    main()
