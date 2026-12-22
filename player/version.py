"""Версия плеера: 0.12.<число коммитов> — та же нумерация, что у версии для телефона."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def from_git() -> str:
    try:
        count = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                               timeout=10, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""
    return f"0.12.{count}" if count.isdigit() else ""


def app_version() -> str:
    """В exe — из файла, который положила сборка (MusicPlayer.spec); из исходников — по git."""
    if not hasattr(sys, "_MEIPASS"):
        return from_git() or "0"
    try:
        return (Path(sys._MEIPASS) / "version.txt").read_text(encoding="utf-8").strip() or "0"
    except OSError:
        return "0"
