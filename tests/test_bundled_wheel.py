"""Verify that the shipped client artifact matches its documented source contract."""

import base64
import csv
import hashlib
import io
import json
import zipfile
from email.parser import BytesParser
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
WHEEL = ROOT / "bin/vendor/pymammotion-0.12.0+loxberry.1-py3-none-any.whl"


def test_bundle_has_complete_record_provenance_and_optional_backends():
    with zipfile.ZipFile(WHEEL) as archive:
        dist = "pymammotion-0.12.0+loxberry.1.dist-info"
        metadata = BytesParser().parsebytes(archive.read(f"{dist}/METADATA"))
        assert metadata["Name"] == "pymammotion"
        assert metadata["Version"] == "0.12.0+loxberry.1"
        requirements = [Requirement(r) for r in metadata.get_all("Requires-Dist")]
        active = {r.name.lower() for r in requirements if r.marker is None or r.marker.evaluate({"extra": ""})}
        assert not {"orjson", "pillow", "webrtc-models"} & active
        provenance = json.loads(archive.read(f"{dist}/LOXBERRY_BUILD.json"))
        assert provenance["upstream_sha256"] == "1ebcd9abe127673c86e88217f7ca0e8d6d24a6efc5279bc236ff7958bf0cadf5"
        assert any("LICENSE" in name for name in archive.namelist())
        rows = list(csv.reader(io.StringIO(archive.read(f"{dist}/RECORD").decode())))
        assert {row[0] for row in rows} == set(archive.namelist())
        for name, digest, size in rows:
            if name.endswith("/RECORD"):
                continue
            data = archive.read(name)
            actual = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            assert digest == f"sha256={actual}", name
            assert int(size) == len(data), name


def test_postinstall_expected_digest_matches_bundle():
    sha256 = hashlib.sha256(WHEEL.read_bytes()).hexdigest()
    assert f'HEADLESS_SHA256="{sha256}"' in (ROOT / "postinstall.sh").read_text()


def test_wheel_archive_is_independent_of_host_and_zlib():
    with zipfile.ZipFile(WHEEL) as archive:
        assert all(info.compress_type == zipfile.ZIP_STORED for info in archive.infolist())
        assert all(info.create_system == 3 for info in archive.infolist())
        assert all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in archive.infolist())
