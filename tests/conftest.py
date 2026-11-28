"""Shared fixtures. All test data is synthetic (fictional organisations on
example.org domains) and is never used as real publication content."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mpc_oma.config import AppContext, load_context
from mpc_oma.db import Database

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
TODAY = "2026-01-12"


@pytest.fixture(autouse=True)
def _fixed_today(monkeypatch):
    monkeypatch.setenv("OMA_TODAY", TODAY)


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    shutil.copy(ROOT / "oma.yaml", tmp_path / "oma.yaml")
    monkeypatch.setenv("OMA_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def ctx(home) -> AppContext:
    return load_context(home)


@pytest.fixture
def db(ctx) -> Database:
    d = Database(ctx.db_path)
    yield d
    d.dispose()


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES


def write(tmp_path: Path, name: str, text: str) -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p
