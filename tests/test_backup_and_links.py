"""Backup / restore and the optional link checker (no real network used)."""

from __future__ import annotations

import io
import json
import urllib.error
import zipfile

import pytest
from sqlalchemy import select

from mpc_oma.backup import BackupError, create_backup, restore_backup, verify_backup
from mpc_oma.config import LinkCheckConfig
from mpc_oma.db import Database, Opportunity
from mpc_oma.linkcheck import PoliteChecker, check_url
from mpc_oma.pipeline import import_paths, process_pending


def test_backup_and_restore(ctx, db, fixtures):
    import_paths(ctx, db, [fixtures / "chatgpt_research.md"])
    process_pending(ctx, db)
    backup = create_backup(ctx)
    manifest = verify_backup(backup)
    assert "data/oma.db" in manifest["files"]

    import_paths(ctx, db, [fixtures / "perplexity_table.md"])
    process_pending(ctx, db)
    with db.session() as s:
        assert len(s.scalars(select(Opportunity)).all()) == 8
    db.dispose()

    _, safety = restore_backup(ctx, backup)
    assert safety.exists()
    d2 = Database(ctx.db_path)
    with d2.session() as s:
        assert len(s.scalars(select(Opportunity)).all()) == 5
    d2.dispose()


def test_tampered_backup_rejected(ctx, db, tmp_path):
    backup = create_backup(ctx)
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(backup) as src, zipfile.ZipFile(bad, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "data/oma.db":
                data = data[:-10] + b"0123456789"
            dst.writestr(item, data)
    with pytest.raises(BackupError, match="Checksum"):
        verify_backup(bad)


def test_unsafe_paths_rejected(tmp_path):
    bad = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("manifest.json", json.dumps({"app": "mpc-oma", "files": {"data/oma.db": "x"}}))
        z.writestr("../../etc/evil", "x")
    with pytest.raises(BackupError, match="Unsafe"):
        verify_backup(bad)
    not_zip = tmp_path / "nope.zip"
    not_zip.write_text("hello")
    with pytest.raises(BackupError):
        verify_backup(not_zip)


class FakeResp:
    def __init__(self, code=200, url="https://ok.example.org/apply"):
        self.status, self._url = code, url

    def getcode(self):
        return self.status

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_link_check_reachable_and_redirect():
    cfg = LinkCheckConfig(enabled=True, respect_robots_txt=False)
    r = check_url("https://ok.example.org/apply", cfg, opener=lambda req, timeout: FakeResp())
    assert r.reachable and r.status_code == 200
    r = check_url("https://ok.example.org/apply", cfg, opener=lambda req, timeout: FakeResp(url="https://other.example.com/"))
    assert "different site" in r.note


def test_link_check_errors_and_malformed():
    cfg = LinkCheckConfig(enabled=True, respect_robots_txt=False)

    def boom(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO())

    r = check_url("https://gone.example.org/x", cfg, opener=boom)
    assert not r.reachable and r.status_code == 404
    assert not check_url("notaurl", cfg).reachable


def test_polite_checker_cap_and_cache():
    cfg = LinkCheckConfig(enabled=True, respect_robots_txt=False, max_links_per_run=1, delay_between_requests_seconds=0)
    calls = []
    chk = PoliteChecker(cfg, sleep=lambda s: None, opener=lambda req, timeout: calls.append(req) or FakeResp())
    assert chk.check("https://a.example.org/1").reachable
    assert chk.check("https://a.example.org/1").reachable  # cached, no new request
    assert chk.check("https://a.example.org/2") is None      # per-run cap reached
    assert len(calls) == 1
