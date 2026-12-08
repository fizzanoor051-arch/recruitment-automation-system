"""Per-client (candidate) configuration files stored in clients/<candidate_id>.json.

Client config does NOT contain secrets. It lets an admin pin a specialised resume customizer
or filters to a candidate without touching code.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from config.settings import get_settings


@dataclass
class ClientConfig:
    candidate_id: str
    customizer: str = "auto"            # "auto" or a registered customizer key
    template_id: str = ""               # resume template identifier
    preferred_ai_provider: str = ""
    filters: dict = field(default_factory=dict)
    notes: str = ""


def _path(candidate_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_\-]", "", candidate_id)
    if not safe:
        raise ValueError("Invalid candidate id")
    return get_settings().clients_dir / f"{safe}.json"


def save_client_config(cfg: ClientConfig) -> Path:
    p = _path(cfg.candidate_id)
    p.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")
    return p


def load_client_config(candidate_id: str) -> ClientConfig:
    try:
        p = _path(candidate_id)
    except ValueError:
        return ClientConfig(candidate_id=candidate_id)
    if not p.exists():
        return ClientConfig(candidate_id=candidate_id)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return ClientConfig(**{k: v for k, v in data.items() if k in ClientConfig.__dataclass_fields__})
    except (json.JSONDecodeError, TypeError):
        return ClientConfig(candidate_id=candidate_id)


def delete_client_config(candidate_id: str) -> None:
    p = _path(candidate_id)
    if p.exists():
        p.unlink()


def update_client_config(candidate_id: str, **changes) -> ClientConfig:
    """Load -> modify -> save, so template/filters/provider set elsewhere are never wiped."""
    cfg = load_client_config(candidate_id)
    for k, v in changes.items():
        if k in ClientConfig.__dataclass_fields__:
            setattr(cfg, k, v)
    save_client_config(cfg)
    return cfg
