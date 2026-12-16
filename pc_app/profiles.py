"""
Per-phone persistent settings store (stored locally in profiles.json, excluded from Git).
Allows multiple phones (e.g. an iPhone and an Android/Nothing Phone) to each keep
completely separate sensitivity, gyro axes, tile layout, theme, pen, and one-hand
preferences — even when IP addresses change between Wi-Fi and Bluetooth or QR rescans.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, Optional


class ProfileStore:
    """Thread-safe JSON store keyed by per-phone profile ID & device fingerprint."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._data: Dict[str, Dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            self._data = {}
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._data = raw
        except Exception:
            self._data = {}

    def _save_locked(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
            tmp.replace(self._path)
        except Exception:
            pass

    def get_profile(self, profile_key: str, fallback_key: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            if profile_key and profile_key in self._data:
                return dict(self._data[profile_key])
            if fallback_key and fallback_key in self._data:
                return dict(self._data[fallback_key])
            return None

    def save_profile(self, profile_key: str, settings: Dict[str, Any], fallback_key: Optional[str] = None) -> None:
        if not profile_key:
            return
        clean = dict(settings)
        with self._lock:
            self._data[profile_key] = clean
            if fallback_key and fallback_key != profile_key:
                # Also index by device fingerprint so a fresh browser/IP on the same phone finds it!
                self._data[fallback_key] = clean
            self._save_locked()
