"""Reproducibly build the plugin's headless client from a verified upstream wheel.

No native extension is modified. Python's JSON backend replaces orjson, and
Pillow is an optional dependency for the separately imported PNG renderer.
"""

import argparse
import base64
import csv
import hashlib
import io
import json
import urllib.request
import zipfile
from email import policy
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_URL = "https://files.pythonhosted.org/packages/fe/f0/c8514b8424950acd590c31772738213fd4b8c989c62e503b954e74c16ba9/pymammotion-0.12.0-py3-none-any.whl"
UPSTREAM_SHA256 = "1ebcd9abe127673c86e88217f7ca0e8d6d24a6efc5279bc236ff7958bf0cadf5"
VERSION = "0.12.0+loxberry.1"
DIST = f"pymammotion-{VERSION}.dist-info"
FILENAME = f"pymammotion-{VERSION}-py3-none-any.whl"


def build(upstream: bytes, helper: bytes) -> bytes:
    if hashlib.sha256(upstream).hexdigest() != UPSTREAM_SHA256:
        raise ValueError("Upstream PyMammotion wheel SHA256 mismatch")
    files = {}
    changed = []
    with zipfile.ZipFile(io.BytesIO(upstream)) as source:
        for info in source.infolist():
            name = info.filename.replace("pymammotion-0.12.0.dist-info/", f"{DIST}/")
            if name.endswith(("/RECORD", "/RECORD.jws", "/RECORD.p7s")):
                continue
            data = source.read(info)
            if name.startswith("pymammotion/") and name.endswith(".py"):
                text = data.decode("utf-8")
                old_import = "from mashumaro.mixins.orjson import DataClassORJSONMixin"
                if old_import in text:
                    text = text.replace(old_import, "from pymammotion.stdlib_json import DataClassJSONMixin")
                    text = text.replace("DataClassORJSONMixin", "DataClassJSONMixin")
                    changed.append(name)
                if name == "pymammotion/data/model/device.py":
                    old = '    kwargs.setdefault("option", orjson.OPT_NON_STR_KEYS)\n    return orjson.dumps(self.to_dict(), **kwargs)'
                    if text.count(old) != 1 or text.count("import orjson\n") != 1:
                        raise ValueError("Unexpected device serializer source")
                    text = text.replace("import orjson\n", "import json\n")
                    text = text.replace(old, '    kwargs.setdefault("ensure_ascii", False)\n    kwargs.setdefault("separators", (",", ":"))\n    return json.dumps(self.to_dict(), **kwargs).encode("utf-8")')
                    text = text.replace("# Mashumaro's __init_subclass__ generates to_jsonb directly on subclasses, overwriting any\n# in-class override.  Patch after class definition so orjson can handle int dict keys\n# (e.g. HashList.area / path / obstacle which are dict[int, FrameList]).", "# Keep the JSON-bytes API with standard JSON's support for integer map keys.")
                if name in changed:
                    text = "# Modified 2026-12-31 for LoxBerry: standard JSON backend (GPL-3.0).\n" + text
                data = text.encode("utf-8")
            files[name] = data
    if len(changed) != 35:
        raise ValueError(f"Expected 35 JSON model modules, found {len(changed)}")
    if any(b"webrtc_models" in data for name, data in files.items() if name.endswith(".py")):
        raise ValueError("The upstream source now uses webrtc-models; review before making it optional")

    metadata = BytesParser(policy=policy.compat32).parsebytes(files[f"{DIST}/METADATA"])
    metadata.replace_header("Version", VERSION)
    requirements = metadata.get_all("Requires-Dist", [])
    del metadata["Requires-Dist"]
    removed = []
    for requirement in requirements:
        if requirement.startswith("orjson"):
            removed.append(requirement)
        elif requirement.startswith("pillow"):
            metadata["Requires-Dist"] = requirement + '; extra == "render"'
            removed.append(requirement)
        elif requirement.startswith("webrtc-models"):
            metadata["Requires-Dist"] = requirement + '; extra == "webrtc"'
            removed.append(requirement)
        else:
            metadata["Requires-Dist"] = requirement
    if len(removed) != 3:
        raise ValueError("Unexpected upstream optional-dependency metadata")
    metadata["Provides-Extra"] = "render"
    metadata["Provides-Extra"] = "webrtc"
    files[f"{DIST}/METADATA"] = metadata.as_bytes()
    files["pymammotion/stdlib_json.py"] = helper
    files[f"{DIST}/LOXBERRY_BUILD.json"] = json.dumps({
        "version": VERSION, "upstream_version": "0.12.0", "upstream_url": UPSTREAM_URL,
        "upstream_sha256": UPSTREAM_SHA256, "json_backend": "stdlib json + mashumaro",
        "changed_model_modules": sorted(changed), "render_extra": "pillow>=11.0.0",
        "webrtc_extra": "webrtc-models>=0.3.0 (unused by the upstream source)",
    }, indent=2).encode()
    files[f"{DIST}/LOXBERRY_CHANGES.txt"] = (
        b"Modified by Jochim VanDorpe on 2026-12-31 for the LoxBerry Mammotion plugin.\n"
        b"GPL-3.0 source modifications: use standard JSON in 35 model modules;\n"
        b"preserve JSON byte serialization; make Pillow an optional render extra\n"
        b"and the unused webrtc-models dependency an optional webrtc extra.\n"
        b"Upstream notices and licenses are preserved. No authentication, cloud,\n"
        b"transport, protobuf or command implementation is changed.\n"
        b"Build source: third_party/pymammotion/ and scripts/build_pymammotion.py\n"
    )
    records = io.StringIO(newline="")
    writer = csv.writer(records, lineterminator="\n")
    for name, data in sorted(files.items()):
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        writer.writerow((name, f"sha256={digest}", len(data)))
    writer.writerow((f"{DIST}/RECORD", "", ""))
    files[f"{DIST}/RECORD"] = records.getvalue().encode()
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED) as target:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            target.writestr(info, data)
    return result.getvalue()


def contents(wheel: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, help="Use a downloaded wheel; SHA256 is still checked")
    parser.add_argument("--output", type=Path, default=ROOT / "bin/vendor" / FILENAME)
    parser.add_argument("--check", action="store_true",
                        help="Write nothing, compare the files in the existing wheel with a new build")
    args = parser.parse_args()
    if args.upstream:
        upstream = args.upstream.read_bytes()
    else:
        with urllib.request.urlopen(UPSTREAM_URL, timeout=120) as response:
            upstream = response.read()
    helper = (ROOT / "third_party/pymammotion/stdlib_json.py").read_bytes()
    wheel = build(upstream, helper)
    if args.check:
        # Not byte for byte: the compressed size depends on the zlib of the
        # Python build, and the ZIP header on the operating system.
        old, new = contents(args.output.read_bytes()), contents(wheel)
        different = sorted(name for name in old.keys() | new.keys() if old.get(name) != new.get(name))
        if different:
            raise SystemExit(f"{args.output} differs from a new build: {', '.join(different)}")
        print(f"{args.output}: all {len(new)} files are identical to a new build")
        return
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(wheel)
    print(f"{args.output}: sha256={hashlib.sha256(wheel).hexdigest()}")


if __name__ == "__main__":
    main()
