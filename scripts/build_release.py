"""Build the install ZIP from the current source tree without development files."""

import configparser
import sys
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
cfg = configparser.ConfigParser()
cfg.read(root / "plugin.cfg")
version = cfg["PLUGIN"]["VERSION"]
folder = cfg["PLUGIN"]["FOLDER"]
destination = Path(sys.argv[1]) if len(sys.argv) > 1 else root.parent / f"{folder}-{version}.zip"
files = ["plugin.cfg", "release.cfg", "prerelease.cfg", "preroot.sh", "postinstall.sh", "preupgrade.sh",
         "postupgrade.sh", "requirements.txt", "README.md", "CHANGELOG.md", "LICENSE", "scripts/build_pymammotion.py"]
for directory in ("bin", "config", "daemon", "dpkg", "icons", "templates", "webfrontend", "uninstall", "docs", "third_party"):
    files.extend(str(p.relative_to(root)) for p in (root / directory).rglob("*") if p.is_file()
                 and "__pycache__" not in p.parts)
with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
    for name in sorted(files):
        path = root / name
        relative = path.relative_to(root).as_posix()
        info = zipfile.ZipInfo(f"{folder}/{relative}")
        info.create_system = 3
        info.compress_type = zipfile.ZIP_DEFLATED
        executable = path.suffix in (".sh", ".cgi") or relative in ("daemon/daemon", "uninstall/uninstall")
        info.external_attr = (0o100755 if executable else 0o100644) << 16
        archive.writestr(info, path.read_bytes())
print(destination)
