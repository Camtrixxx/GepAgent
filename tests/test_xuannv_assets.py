"""Asset integrity, resumable sync and extraction; no account/network required."""
import hashlib
import io
import json
from pathlib import Path
import tarfile

import pytest

from gep_core import xuannv
from gep_core.xuannv_encoder import safe_extract, write_encoder_config, SOURCE_ORDER
from scripts.sync_xuannv import manifest_entries, sync_all


def entry(path, data):
    return {"path": path, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def test_encoder_config_keeps_trained_sensor_positions_after_relocation(tmp_path):
    import yaml
    config = {"model": {"input_sources": {name: {"channels": channels}
              for name, channels in zip(SOURCE_ORDER, [12, 2, 7, 3, 1])}},
              "paths": {"data_root": "/relocated/影像"}}
    path = tmp_path/"config.yaml"
    write_encoder_config(path, config)
    restored = yaml.safe_load(path.read_text())
    # Alphabetical YAML serialization silently binds source_embeddings rows to
    # different sensors while all checkpoint tensor names/shapes still match.
    assert tuple(restored["model"]["input_sources"]) == SOURCE_ORDER
    assert restored["paths"]["data_root"] == config["paths"]["data_root"]


def test_sync_resumes_valid_files_repairs_corruption_and_writes_complete_receipt(tmp_path):
    content = {"models/a": b"model", "products/b": b"grid", "code/c": b"source"}
    entries = [entry(k, v) for k, v in content.items()]
    (tmp_path/"models").mkdir()
    (tmp_path/"models/a").write_bytes(content["models/a"])
    (tmp_path/"products").mkdir()
    (tmp_path/"products/b").write_bytes(b"bad!")
    calls = []
    def download(name):
        calls.append(name)
        p = tmp_path/name
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(content[name])
    assert sync_all(tmp_path, entries, download, workers=2)
    assert sorted(calls) == ["code/c", "products/b"]
    receipt = json.loads((tmp_path/"complete_receipt.json").read_text())
    assert receipt["checked_files"] == 3 and receipt["verified_bytes"] == 15
    assert sync_all(tmp_path, entries, None, check=True)


def test_failed_integrity_check_removes_stale_success_receipt(tmp_path):
    (tmp_path/"complete_receipt.json").write_text("stale")
    assert not sync_all(tmp_path, [entry("missing", b"x")], None, check=True)
    assert not (tmp_path/"complete_receipt.json").exists()
    assert json.loads((tmp_path/"sync_progress.json").read_text())["failed_files"]


@pytest.mark.parametrize("names", [["../outside"], ["/absolute"], ["same", "same"]])
def test_manifest_rejects_escaping_and_duplicate_paths(tmp_path, monkeypatch, names):
    p = tmp_path/"manifest.json"
    p.write_text(json.dumps({"files": [entry(n, b"a") for n in names]}))
    monkeypatch.setattr(xuannv, "MANIFEST_SHA256", xuannv.sha256(p))
    with pytest.raises(ValueError):
        manifest_entries(tmp_path)


def archive(tmp_path, members):
    p = tmp_path/"input.tar.gz"
    with tarfile.open(p, "w:gz") as tar:
        for name, value in members:
            item = tarfile.TarInfo(name)
            if value is None:
                item.type = tarfile.SYMTYPE
                item.linkname = "../outside"
                tar.addfile(item)
            else:
                item.size = len(value)
                tar.addfile(item, io.BytesIO(value))
    return p


def test_extract_regular_files_records_real_digests(tmp_path):
    p = archive(tmp_path, [("sub/a", b"abc"), ("b", b"xyz")])
    report = safe_extract(p, tmp_path/"out")
    assert report["bytes"] == 6 and (tmp_path/"out/sub/a").read_bytes() == b"abc"
    assert report["files"]["b"] == hashlib.sha256(b"xyz").hexdigest()


@pytest.mark.parametrize("members", [[("../escape", b"x")], [("/escape", b"x")],
                                     [("link", None)], [("same", b"a"), ("same", b"b")]])
def test_unsafe_archive_is_rejected_and_own_partial_output_removed(tmp_path, members):
    with pytest.raises(xuannv.DatasetError):
        safe_extract(archive(tmp_path, members), tmp_path/"out")
    assert not (tmp_path/"out").exists()


def test_extraction_limit_and_existing_destination(tmp_path):
    p = archive(tmp_path, [("a", b"1234")])
    with pytest.raises(xuannv.DatasetError):
        safe_extract(p, tmp_path/"out", max_bytes=3)
    out = tmp_path/"out"
    out.mkdir()
    (out/"precious").write_text("keep")
    with pytest.raises(FileExistsError):
        safe_extract(p, out)
    assert (out/"precious").read_text() == "keep"
