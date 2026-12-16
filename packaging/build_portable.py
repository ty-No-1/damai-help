"""Build a clean Windows x64 ZIP using an existing offline distribution's runtimes."""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

root = Path(__file__).resolve().parents[1]
tools = root / "packaging"
release = root / "release"
out = release / "DamaiHelper-1.2.3"
archive = release / "DamaiHelper-1.2.3-Windows-x64-Portable.zip"


def stage(source):
    if source == out or out.exists():
        raise RuntimeError("Use a fresh staging directory to exclude runtime data")
    out.mkdir(parents=True, exist_ok=True)
    for folder in ("runtime", "drivers"):
        status = subprocess.call(["robocopy", str(source / folder), str(out / folder),
                                  "/E", "/MT:12", "/R:1", "/W:1", "/XJ", "/NFL", "/NDL",
                                  "/NP", "/NJH", "/NJS", "/XD", "__pycache__", ".git", ".cache",
                                  "/XF", "*.pyc", "*.log", "*.pyo", "*.pdb"])
        if status >= 8:
            raise RuntimeError(f"Cannot stage {folder}")
    for file in ("portable_launcher.py", "portable_check.py", "index.html", "server.py",
                 "rehearsal.py", "reservation.py", "purchase.py", "calibrate.py", "damai_app_v2.py", "install_phone_apks.py",
                 "LICENSE", "stop-portable.ps1", "启动演练.cmd"):
        shutil.copy2(root / file, out / file)
    for file in ("driver-manifest.json", "THIRD-PARTY-NOTICES.txt", "环境检查.cmd",
                 "安装手机组件.cmd", "停止程序.cmd"):
        shutil.copy2(source / file, out / file)
    shutil.copy2(tools / "便携版说明.txt", out / "使用说明.txt")
    mobile = out / "手机组件"
    mobile.mkdir(exist_ok=True)
    inventory = source / "手机组件" / "checksums.json"
    for entry in json.loads(inventory.read_text(encoding="utf-8")):
        apk = source / "手机组件" / entry["file"]
        if not zipfile.is_zipfile(apk) or hashlib.sha256(apk.read_bytes()).hexdigest() != entry["sha256"]:
            raise RuntimeError(f"Invalid APK {apk.name}")
        shutil.copy2(apk, mobile / apk.name)
    shutil.copy2(inventory, mobile / inventory.name)
    config = (root / "config.example.jsonc").read_text(encoding="utf-8")
    config = re.sub(r'(?m)^[ \t]*"reservation_\w+"\s*:.*\n', '', config)
    config = re.sub(r'("(?:udid|deviceName|platformVersion)"\s*:\s*)"[^"]*"', r'\1"auto"', config)
    config = re.sub(r'("(?:keyword|damai_url|item_id|sale_time)"\s*:\s*)"[^"]*"', r'\1""', config)
    config = re.sub(r'("ticket_count"\s*:\s*)\d+', r'\g<1>1', config)
    (out / "config.jsonc").write_text(config, encoding="utf-8")
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([str(csc), "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
                    "/codepage:65001", "/reference:System.Windows.Forms.dll",
                    "/out:" + str(out / "DamaiHelper.exe"), str(tools / "Portable.cs")], check=True)


def package():
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for file in sorted(out.rglob("*")):
            rel = file.relative_to(out)
            if rel.parts[0] == "logs" or any(part in ("__pycache__", ".cache") for part in rel.parts):
                continue
            if file.is_file() and file.suffix.lower() not in (".pyc", ".bak", ".log"):
                z.write(file, file.relative_to(release))
    with zipfile.ZipFile(archive) as z:
        bad = z.testzip()
        if bad:
            raise RuntimeError(f"Bad ZIP member: {bad}")
        print(f"{len(z.filelist)} files, {archive.stat().st_size / 2**20:.1f} MiB")
    with archive.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="ascii")


if __name__ == "__main__":
    stage(Path(sys.argv[1]).resolve())
    package()
