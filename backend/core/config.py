"""Unified configuration, local profile overrides, providers registry, and .env secrets manager."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any

import yaml


def resolve_workspace_root() -> Path:
    """Resolve repository workspace root cleanly on both Docker (/workspace) and local host."""
    env_root = os.environ.get("JOBPILOT_WORKSPACE") or os.environ.get("APP_WORKSPACE_DIR")
    if env_root:
        return Path(env_root).resolve()
    here = Path(__file__).resolve().parents[2]
    return here


WORKSPACE_ROOT: Path = resolve_workspace_root()
CONFIG_DIR: Path = WORKSPACE_ROOT / "config"
DATA_DIR: Path = WORKSPACE_ROOT / "data"
UPLOADS_DIR: Path = DATA_DIR / "uploads"
OUT_DIR: Path = WORKSPACE_ROOT / "out"
TEMPLATE_DIR: Path = WORKSPACE_ROOT / "template"
ENV_FILE: Path = WORKSPACE_ROOT / ".env"

SETTINGS_DEFAULT_PATH: Path = CONFIG_DIR / "settings.json"
PROFILE_LOCAL_PATH: Path = CONFIG_DIR / "profile.local.json"
PROVIDERS_DEFAULT_PATH: Path = CONFIG_DIR / "providers.yaml"
PROVIDERS_LOCAL_PATH: Path = CONFIG_DIR / "providers.local.yaml"


def resolve_db_path() -> Path:
    """Resolve live SQLite path (Docker Linux volume /data/sqlite or local data/jobs_ledger.sqlite)."""
    env_db = os.environ.get("JOBPILOT_DB_PATH")
    if env_db:
        return Path(env_db)
    docker_path = Path("/data/sqlite/jobs_ledger.sqlite")
    if docker_path.parent.exists():
        return docker_path
    return DATA_DIR / "jobs_ledger.sqlite"


def resolve_backup_path() -> Path:
    """Resolve SQLite backup snapshot path inside workspace/data/backup."""
    env_bkp = os.environ.get("JOBPILOT_BACKUP_PATH")
    if env_bkp:
        return Path(env_bkp)
    return DATA_DIR / "backup" / "jobs_ledger_backup.sqlite"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def load_env_file(env_path: Path | None = None) -> dict[str, str]:
    """Parse key=value pairs from .env without polluting process environment."""
    target = env_path or ENV_FILE
    result: dict[str, str] = {}
    if not target.is_file():
        return result
    for raw in target.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        k = key.strip()
        v = val.strip()
        if len(v) >= 2 and ((v[0] == '"' and v[-1] == '"') or (v[0] == "'" and v[-1] == "'")):
            v = v[1:-1]
        if k:
            result[k] = v
    return result


def get_secret(name: str, *, env_path: Path | None = None) -> str:
    """Resolve secret from process env first, then .env fallback (supports case-insensitive aliases)."""
    candidates = [name]
    if name == "GEMINI_API_KEY":
        candidates.extend(["Gemini_API_KEY", "GOOGLE_API_KEY"])
    for cand in candidates:
        val = os.environ.get(cand, "").strip()
        if val and not val.startswith("replace-with-") and not val.startswith("nvapi-replace-"):
            return val
    file_env = load_env_file(env_path)
    for cand in candidates:
        val = file_env.get(cand, "").strip()
        if val and not val.startswith("replace-with-") and not val.startswith("nvapi-replace-"):
            return val
    return ""


def set_secret(name: str, value: str, *, env_path: Path | None = None) -> None:
    """Atomically upsert a secret into local .env and current process env."""
    target = env_path or ENV_FILE
    clean_val = value.strip()
    os.environ[name] = clean_val
    lines = target.read_text(encoding="utf-8").splitlines() if target.is_file() else []
    updated = False
    out_lines: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k == name:
                out_lines.append(f"{name}={clean_val}")
                updated = True
                continue
        out_lines.append(raw)
    if not updated:
        out_lines.append(f"{name}={clean_val}")
    _atomic_write_text(target, "\n".join(out_lines) + "\n")


def load_settings(
    *,
    default_path: Path | None = None,
    local_path: Path | None = None,
) -> dict[str, Any]:
    """Load merged settings (generic repo defaults + local gitignored profile overrides)."""
    dpath = default_path or SETTINGS_DEFAULT_PATH
    lpath = local_path or PROFILE_LOCAL_PATH
    base = json.loads(dpath.read_text(encoding="utf-8")) if dpath.is_file() else {}
    if lpath.is_file():
        local = json.loads(lpath.read_text(encoding="utf-8"))
        if isinstance(local, dict):
            return _deep_merge(base, local)
    return base


def save_local_settings(
    patch: dict[str, Any],
    *,
    local_path: Path | None = None,
    replace: bool = False,
) -> dict[str, Any]:
    """Persist user overrides cleanly into config/profile.local.json without dirtying tracked defaults."""
    lpath = local_path or PROFILE_LOCAL_PATH
    existing = {}
    if not replace and lpath.is_file():
        try:
            existing = json.loads(lpath.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    merged_local = copy.deepcopy(patch) if replace else _deep_merge(existing, patch)
    _atomic_write_text(lpath, json.dumps(merged_local, indent=2, ensure_ascii=False) + "\n")
    return load_settings(local_path=lpath)


def load_providers_config(
    *,
    default_path: Path | None = None,
    local_path: Path | None = None,
) -> dict[str, Any]:
    """Load merged BYO provider registry and per-stage model routing."""
    dpath = default_path or PROVIDERS_DEFAULT_PATH
    lpath = local_path or PROVIDERS_LOCAL_PATH
    base = yaml.safe_load(dpath.read_text(encoding="utf-8")) if dpath.is_file() else {}
    base = base if isinstance(base, dict) else {"providers": {}, "routing": {}}
    if lpath.is_file():
        local = yaml.safe_load(lpath.read_text(encoding="utf-8"))
        if isinstance(local, dict):
            return _deep_merge(base, local)
    return base


def save_local_providers_config(
    patch: dict[str, Any],
    *,
    local_path: Path | None = None,
    replace: bool = False,
) -> dict[str, Any]:
    """Persist provider & routing customizations cleanly into config/providers.local.yaml."""
    lpath = local_path or PROVIDERS_LOCAL_PATH
    existing = {}
    if not replace and lpath.is_file():
        try:
            loaded = yaml.safe_load(lpath.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except Exception:
            existing = {}
    merged_local = copy.deepcopy(patch) if replace else _deep_merge(existing, patch)
    _atomic_write_text(lpath, yaml.safe_dump(merged_local, sort_keys=False, allow_unicode=True))
    return load_providers_config(local_path=lpath)
