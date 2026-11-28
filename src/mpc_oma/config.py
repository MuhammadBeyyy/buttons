"""Configuration loading and application paths.

The application home (the folder that holds ``oma.yaml``) is resolved in this
order:

1. The ``OMA_HOME`` environment variable.
2. The nearest folder at or above the current directory containing ``oma.yaml``.
3. The project folder this package was installed from (editable installs).
4. The current directory.
"""

from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

CONFIG_FILENAME = "oma.yaml"


class PathsConfig(BaseModel):
    database: str = "data/oma.db"
    incoming: str = "input/incoming"
    archive: str = "archive"
    output: str = "output"
    backups: str = "backups"
    logs: str = "logs"


class ImportConfig(BaseModel):
    max_file_size_mb: float = 20
    move_from_incoming_after_import: bool = True
    process_after_import: bool = True


class DuplicateConfig(BaseModel):
    likely_threshold: float = 88
    possible_threshold: float = 72
    new_cycle_gap_days: int = 120


class ValidationConfig(BaseModel):
    require_official_source: bool = False
    aggregator_domains: list[str] = Field(default_factory=list)
    shortener_domains: list[str] = Field(default_factory=list)


class PublicationConfig(BaseModel):
    font: str = "Calibri"
    accent_color: str = "1F4E3D"
    exclude_expired: bool = True


class LinkCheckConfig(BaseModel):
    enabled: bool = False
    timeout_seconds: float = 10
    delay_between_requests_seconds: float = 2
    max_links_per_run: int = 100
    respect_robots_txt: bool = True
    user_agent: str = "MPC-OMA-LinkCheck/1.0"


class Settings(BaseModel):
    organisation_name: str = "MPC Ummah Opportunity"
    publication_title: str = "Weekly Opportunities Report"
    timezone: str = "Africa/Lagos"
    paths: PathsConfig = Field(default_factory=PathsConfig)
    import_: ImportConfig = Field(default_factory=ImportConfig, alias="import")
    duplicates: DuplicateConfig = Field(default_factory=DuplicateConfig)
    validation: ValidationConfig = Field(default_factory=ValidationConfig)
    publication: PublicationConfig = Field(default_factory=PublicationConfig)
    link_check: LinkCheckConfig = Field(default_factory=LinkCheckConfig)

    model_config = {"populate_by_name": True}


class AppContext:
    """Resolved settings plus absolute paths for one application home."""

    def __init__(self, home: Path, settings: Settings) -> None:
        self.home = home.resolve()
        self.settings = settings

    def path(self, relative: str) -> Path:
        p = Path(relative)
        return p if p.is_absolute() else self.home / p

    @property
    def db_path(self) -> Path:
        return self.path(self.settings.paths.database)

    @property
    def incoming_dir(self) -> Path:
        return self.path(self.settings.paths.incoming)

    @property
    def archive_dir(self) -> Path:
        return self.path(self.settings.paths.archive)

    @property
    def output_dir(self) -> Path:
        return self.path(self.settings.paths.output)

    @property
    def backups_dir(self) -> Path:
        return self.path(self.settings.paths.backups)

    @property
    def logs_dir(self) -> Path:
        return self.path(self.settings.paths.logs)

    @property
    def config_path(self) -> Path:
        return self.home / CONFIG_FILENAME

    def ensure_dirs(self) -> None:
        for d in (
            self.db_path.parent,
            self.incoming_dir,
            self.archive_dir,
            self.output_dir,
            self.backups_dir,
            self.logs_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)

    def today(self) -> date:
        """Today's date in the configured time zone (``OMA_TODAY`` overrides)."""
        override = os.environ.get("OMA_TODAY")
        if override:
            return date.fromisoformat(override)
        try:
            from zoneinfo import ZoneInfo

            return datetime.now(ZoneInfo(self.settings.timezone)).date()
        except Exception:  # missing tz database: fall back to local time
            return date.today()


def find_home(start: Path | None = None) -> Path:
    env = os.environ.get("OMA_HOME")
    if env:
        return Path(env).expanduser()
    cur = (start or Path.cwd()).resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / CONFIG_FILENAME).is_file():
            return candidate
    project_root = Path(__file__).resolve().parents[2]
    if (project_root / CONFIG_FILENAME).is_file():
        return project_root
    return cur


def load_settings(home: Path) -> Settings:
    cfg_file = home / CONFIG_FILENAME
    data: dict[str, Any] = {}
    if cfg_file.is_file():
        with cfg_file.open("r", encoding="utf-8") as fh:
            loaded = yaml.safe_load(fh)  # safe_load: never executes content
        if loaded is not None and not isinstance(loaded, dict):
            raise ValueError(f"{cfg_file} must contain a YAML mapping")
        data = loaded or {}
    return Settings.model_validate(data)


def load_context(home: Path | None = None) -> AppContext:
    home = home or find_home()
    ctx = AppContext(home, load_settings(home))
    ctx.ensure_dirs()
    return ctx
