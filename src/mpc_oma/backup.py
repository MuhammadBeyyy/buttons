"""Backup and restore.

A backup is a zip file containing a consistent copy of the SQLite database
(made with SQLite's online backup API), ``oma.yaml``, the publication output
folder, and a ``manifest.json`` with SHA-256 checksums. Restore verifies the
manifest, the checksums, the database integrity and every path inside the
archive (no absolute paths or ``..``) before replacing anything, and always
takes a safety backup of the current state first.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from mpc_oma import __version__
from mpc_oma.config import CONFIG_FILENAME, AppContext

MANIFEST = "manifest.json"
DB_NAME = "oma.db"


class BackupError(Exception):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_copy(src: Path, dest: Path) -> None:
    src_conn = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    dst_conn = sqlite3.connect(dest)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()


def create_backup(ctx: AppContext, label: str = "") -> Path:
    ctx.backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    suffix = f"-{label}" if label else ""
    target = ctx.backups_dir / f"oma-backup-{stamp}{suffix}.zip"
    n = 1
    while target.exists():
        target = ctx.backups_dir / f"oma-backup-{stamp}{suffix}-{n}.zip"
        n += 1
    files: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp_db = Path(tmp) / DB_NAME
        if ctx.db_path.exists():
            _sqlite_copy(ctx.db_path, tmp_db)
        else:
            sqlite3.connect(tmp_db).close()
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(tmp_db, f"data/{DB_NAME}")
            files[f"data/{DB_NAME}"] = _sha256(tmp_db)
            if ctx.config_path.exists():
                zf.write(ctx.config_path, CONFIG_FILENAME)
                files[CONFIG_FILENAME] = _sha256(ctx.config_path)
            if ctx.output_dir.exists():
                for f in sorted(ctx.output_dir.rglob("*")):
                    if f.is_file() and not f.is_symlink() and f.name != ".gitkeep":
                        arc = "output/" + f.relative_to(ctx.output_dir).as_posix()
                        zf.write(f, arc)
                        files[arc] = _sha256(f)
            manifest = {
                "app": "mpc-oma",
                "version": __version__,
                "created": datetime.now().isoformat(timespec="seconds"),
                "files": files,
            }
            zf.writestr(MANIFEST, json.dumps(manifest, indent=2))
    return target


def _safe_member(name: str) -> bool:
    p = PurePosixPath(name)
    return not p.is_absolute() and ".." not in p.parts and not name.startswith(("/", "\\")) and ":" not in p.parts[0]


def verify_backup(path: Path) -> dict:
    if not path.is_file():
        raise BackupError(f"{path} does not exist")
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise BackupError(f"{path.name} is not a valid backup archive") from exc
    with zf:
        names = zf.namelist()
        if MANIFEST not in names:
            raise BackupError("Backup has no manifest.json; it was not created by MPC OMA")
        for n in names:
            if not _safe_member(n):
                raise BackupError(f"Unsafe path inside backup: {n}")
        manifest = json.loads(zf.read(MANIFEST))
        if manifest.get("app") != "mpc-oma":
            raise BackupError("Manifest does not belong to MPC OMA")
        if f"data/{DB_NAME}" not in manifest.get("files", {}):
            raise BackupError("Backup does not contain a database")
        if sum(i.file_size for i in zf.infolist()) > 2 * 1024 ** 3:
            raise BackupError("Backup expands to an unsafe size")
        for arc, digest in manifest["files"].items():
            if arc not in names:
                raise BackupError(f"Backup is missing {arc}")
            if hashlib.sha256(zf.read(arc)).hexdigest() != digest:
                raise BackupError(f"Checksum mismatch for {arc}: backup is damaged")
    return manifest


def restore_backup(ctx: AppContext, path: Path) -> tuple[dict, Path]:
    """Restore database, config and output folder. Returns (manifest, safety backup path)."""
    manifest = verify_backup(path)
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        with zipfile.ZipFile(path) as zf:
            for arc in manifest["files"]:
                dest = tmpdir / arc
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(zf.read(arc))
        db_file = tmpdir / "data" / DB_NAME
        conn = sqlite3.connect(db_file)
        try:
            ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
        if ok != "ok":
            raise BackupError(f"Database in backup failed the integrity check: {ok}")
        if "opportunities" not in tables:
            raise BackupError("Database in backup does not contain MPC OMA tables")

        safety = create_backup(ctx, label="before-restore")

        ctx.db_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_target = ctx.db_path.with_suffix(".restoring")
        _sqlite_copy(db_file, tmp_target)
        tmp_target.replace(ctx.db_path)
        if (tmpdir / CONFIG_FILENAME).exists():
            shutil.copy2(tmpdir / CONFIG_FILENAME, ctx.config_path)
        restored_out = tmpdir / "output"
        if restored_out.exists():
            for f in restored_out.rglob("*"):
                if f.is_file():
                    dest = ctx.output_dir / f.relative_to(restored_out)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dest)
    return manifest, safety


def list_backups(ctx: AppContext) -> list[Path]:
    return sorted(ctx.backups_dir.glob("oma-backup-*.zip"), reverse=True)
