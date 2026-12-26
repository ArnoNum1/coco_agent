"""Write-only local credential store with environment fallback (dsh-inspired).

The canonical store is `$COCO_HOME/.credentials.yaml` (version 1, refs + records).
Resolution precedence: stored override > launch environment > project .env > home .env.
`describe()` never returns the raw value; only configured/source/writable/masked.
"""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

_REF_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class CredentialError(RuntimeError):
    """Raised when a credential ref or store file is invalid."""


def mask_credential(value: str | None) -> str:
    """dsh-style masked preview: keep identifier + first 5/last 4 only if >=8 codepoints hidden."""
    if not value:
        return "••••••••"
    chars = list(value)
    split = len(chars)
    for idx, ch in enumerate(chars):
        if ch in "-_":
            split = idx
            break
    if split > 0 and split < len(chars):
        ident = "".join(chars[: split + 1])
        rest = chars[split + 1 :]
    else:
        ident = ""
        rest = chars
    hidden = len(rest) - 9
    if hidden >= 8:
        return ident + "".join(rest[:5]) + "…" + "".join(rest[-4:])
    return "•" * max(8, len(chars))


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-" + uuid4().hex[:8])
    tmp.write_text(text, encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def _parse_dotenv(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export ") :].strip()
        key, raw = stripped.split("=", 1)
        key = key.strip()
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            continue
        value = raw.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value
    return values


class CredentialStore:
    """File-backed write-only credentials with env fallback and hot reload."""

    def __init__(self, home: Path, project_root: Path | None = None) -> None:
        self.home = home.expanduser().resolve()
        self.project_root = (project_root or Path.cwd()).expanduser().resolve()
        self.path = self.home / ".credentials.yaml"
        self._lock = threading.RLock()
        self._refs: dict[str, str] = {}
        self._records: dict[str, dict[str, Any]] = {}
        self._extra: dict[str, Any] = {}
        self._mtime: float | None = None
        self._launch_env: dict[str, str] = dict(os.environ)
        self._project_env: dict[str, str] = _parse_dotenv(self.project_root / ".env")
        self._home_env: dict[str, str] = _parse_dotenv(self.home / ".env")
        self.reload(force=True)

    def reload(self, *, force: bool = False) -> bool:
        """Reload the credential file when its mtime changed; returns True if reloaded."""
        with self._lock:
            if not self.path.exists():
                if self._mtime is not None or force:
                    self._refs = {}
                    self._records = {}
                    self._extra = {}
                    self._mtime = None
                return force
            mtime = self.path.stat().st_mtime
            if not force and self._mtime == mtime:
                return False
            try:
                doc = yaml.safe_load(self.path.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                raise CredentialError(f"凭据文件无法解析：{exc}") from exc
            if doc is None:
                doc = {}
            if not isinstance(doc, dict):
                raise CredentialError("凭据文件根节点必须是映射")
            version = doc.get("version", 1)
            if version != 1:
                raise CredentialError(f"不支持的凭据文件版本：{version}")
            refs = doc.get("refs") or {}
            records = doc.get("records") or {}
            if not isinstance(refs, dict) or not isinstance(records, dict):
                raise CredentialError("凭据文件 refs/records 必须是映射")
            cleaned: dict[str, str] = {}
            for key, value in refs.items():
                ref = str(key)
                if not _REF_RE.match(ref):
                    raise CredentialError(f"非法凭据引用名：{ref}")
                if not isinstance(value, str) or not value:
                    raise CredentialError(f"凭据引用 {ref} 的值必须是非空字符串")
                cleaned[ref] = value
            self._refs = cleaned
            self._records = {str(k): v for k, v in records.items() if isinstance(v, dict)}
            self._extra = {str(k): v for k, v in doc.items() if k not in {"version", "refs", "records"}}
            self._mtime = mtime
            return True

    def _save(self) -> None:
        with self._lock:
            doc: dict[str, Any] = {"version": 1, "refs": dict(self._refs)}
            if self._records:
                doc["records"] = self._records
            for key, value in self._extra.items():
                doc.setdefault(key, value)
            _write_text_atomic(self.path, yaml.safe_dump(doc, allow_unicode=True, sort_keys=False))
            try:
                self._mtime = self.path.stat().st_mtime
            except OSError:
                self._mtime = None

    @staticmethod
    def _check_ref(ref: str) -> str:
        cleaned = str(ref or "").strip()
        if not _REF_RE.match(cleaned):
            raise CredentialError(f"凭据引用名不合法：{ref}")
        return cleaned

    def _lookup(self, ref: str) -> tuple[str | None, str]:
        if ref in self._refs:
            return self._refs[ref], "storage"
        if ref in self._launch_env and self._launch_env[ref]:
            return self._launch_env[ref], "env"
        if ref in self._project_env and self._project_env[ref]:
            return self._project_env[ref], "project_env"
        if ref in self._home_env and self._home_env[ref]:
            return self._home_env[ref], "home_env"
        return None, "none"

    def resolve(self, ref: str) -> str:
        with self._lock:
            self.reload()
            value, _ = self._lookup(self._check_ref(ref))
            return value or ""

    def describe(self, ref: str) -> dict[str, Any]:
        ref = self._check_ref(ref)
        with self._lock:
            self.reload()
            value, source = self._lookup(ref)
            info: dict[str, Any] = {
                "ref": ref,
                "configured": bool(value),
                "source": source,
                "writable": True,
                "env_var": ref,
            }
            if source == "storage" and value:
                info["masked"] = mask_credential(value)
            return info

    def set(self, ref: str, value: str) -> dict[str, Any]:
        ref = self._check_ref(ref)
        if not isinstance(value, str) or value == "":
            raise CredentialError("凭据值不能为空")
        with self._lock:
            self.reload()
            self._refs[ref] = value
            self._save()
            return self.describe(ref)

    def unset(self, ref: str) -> dict[str, Any]:
        ref = self._check_ref(ref)
        with self._lock:
            self.reload()
            existed = ref in self._refs
            if existed:
                self._refs.pop(ref, None)
                self._save()
            info = self.describe(ref)
            info["removed"] = existed
            return info

    def stored_refs(self) -> dict[str, str]:
        with self._lock:
            self.reload()
            return dict(self._refs)
