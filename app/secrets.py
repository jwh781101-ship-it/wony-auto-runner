"""로컬 비밀번호 보관소.

- Windows 에서는 DPAPI(CryptProtectData)로 사용자 계정에 묶어 암호화한다.
- 다른 환경(개발·테스트)에서는 base64 로 가린 값만 보관한다(평문 노출 방지).
- 작업 파일(tasks.json)·내보내기 JSON 에는 값이 들어가지 않고 **이름(secretRef)** 만 남는다.
- 화면(API)에는 이름과 '등록됨/비어 있음' 만 보여 주고 값은 절대 돌려주지 않는다.
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
from pathlib import Path
from typing import Any

from .paths import IS_WINDOWS, data_dir
from .util import LOG, atomic_write_json, iso, read_json

SECRETS_FILE = "secrets.json"


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_available() -> bool:
    return bool(IS_WINDOWS)


def _protect(value: str) -> tuple[str, str]:
    """값을 (저장문자열, 방식) 으로 만든다."""
    raw = value.encode("utf-8")
    if _dpapi_available():
        try:
            crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            blob_in = _DATA_BLOB(len(raw), ctypes.cast(ctypes.create_string_buffer(raw), ctypes.POINTER(ctypes.c_char)))
            blob_out = _DATA_BLOB()
            ok = crypt32.CryptProtectData(
                ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
            )
            if ok:
                try:
                    data = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                finally:
                    kernel32.LocalFree(blob_out.pbData)
                return base64.b64encode(data).decode("ascii"), "dpapi"
        except Exception as exc:  # noqa: BLE001
            LOG.warning("DPAPI protect failed, falling back: %s", exc)
    return base64.b64encode(raw).decode("ascii"), "b64"


def _unprotect(stored: str, mode: str) -> str:
    data = base64.b64decode(stored.encode("ascii"))
    if mode == "dpapi" and _dpapi_available():
        try:
            crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            blob_in = _DATA_BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data), ctypes.POINTER(ctypes.c_char)))
            blob_out = _DATA_BLOB()
            ok = crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out))
            if not ok:
                raise RuntimeError("DPAPI 복호화 실패")
            try:
                plain = ctypes.string_at(blob_out.pbData, blob_out.cbData)
            finally:
                kernel32.LocalFree(blob_out.pbData)
            return plain.decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            LOG.warning("DPAPI unprotect failed: %s", exc)
    return data.decode("utf-8", errors="replace")


class SecretStore:
    def __init__(self, base: Path | None = None) -> None:
        self.path = Path(base or data_dir()) / SECRETS_FILE
        self._items: dict[str, dict] = {}
        self.load()

    def load(self) -> None:
        raw = read_json(self.path, default={})
        items = raw.get("items") if isinstance(raw, dict) else None
        self._items = items if isinstance(items, dict) else {}

    def _save(self) -> None:
        atomic_write_json(self.path, {"version": 1, "items": self._items, "updatedAt": iso()})

    def set(self, name: str, value: str) -> dict:
        key = self._clean(name)
        if not value:
            raise ValueError("비밀번호 값이 비어 있습니다.")
        stored, mode = _protect(str(value))
        self._items[key] = {"cipher": stored, "mode": mode, "updatedAt": iso()}
        self._save()
        return self.info(key)

    def delete(self, name: str) -> bool:
        key = self._clean(name)
        if key in self._items:
            del self._items[key]
            self._save()
            return True
        return False

    def has(self, name: str) -> bool:
        return self._clean(name) in self._items

    def read(self, name: str) -> str:
        key = self._clean(name)
        item = self._items.get(key)
        if not item:
            raise RuntimeError(
                f"비밀번호 '{key}' 가 등록되어 있지 않습니다. 대시보드 → 설정 → 비밀번호 보관함에서 먼저 등록해 주세요."
            )
        return _unprotect(str(item.get("cipher") or ""), str(item.get("mode") or "b64"))

    def info(self, name: str) -> dict:
        key = self._clean(name)
        item = self._items.get(key) or {}
        return {
            "name": key,
            "hasValue": bool(item),
            "mode": item.get("mode") or "",
            "updatedAt": item.get("updatedAt") or "",
        }

    def list(self) -> list[dict]:
        return [self.info(name) for name in sorted(self._items)]

    @staticmethod
    def _clean(name: str) -> str:
        key = str(name or "").strip()
        if not key:
            raise ValueError("비밀번호 이름이 비어 있습니다.")
        if len(key) > 40:
            raise ValueError("비밀번호 이름은 40자 이하여야 합니다.")
        return key
