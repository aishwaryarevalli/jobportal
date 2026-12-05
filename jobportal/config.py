"""Configuration loading: settings.yaml + .env secrets + your resume.

Everything user-tunable lives in config/settings.yaml. Secrets (Gmail and the JSearch key) live in a .env
file next to the project root (written from the GitHub secrets in cloud runs); it is never committed.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SETTINGS = PROJECT_ROOT / "config" / "settings.yaml"
PROFILES_DIR = PROJECT_ROOT / "config" / "profiles"


@dataclass
class Secrets:
    gmail_address: str | None = None
    gmail_app_password: str | None = None
    email_to: list[str] = field(default_factory=list)
    rapidapi_key: str | None = None

    @classmethod
    def from_env(cls) -> "Secrets":
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        to_raw = os.getenv("EMAIL_TO", "") or os.getenv("GMAIL_ADDRESS", "") or ""
        return cls(
            gmail_address=os.getenv("GMAIL_ADDRESS") or None,
            gmail_app_password=os.getenv("GMAIL_APP_PASSWORD") or None,
            email_to=[e.strip() for e in to_raw.split(",") if e.strip()],
            rapidapi_key=os.getenv("RAPIDAPI_KEY") or None,
        )


class Settings(dict):
    """A dict with attribute-style access and the output folder."""

    def __getattr__(self, item: str) -> Any:
        try:
            v = self[item]
        except KeyError as e:
            raise AttributeError(item) from e
        return Settings(v) if isinstance(v, dict) else v

    @property
    def profile(self) -> str | None:
        return self.get("_profile")

    @property
    def output_dir(self) -> Path:
        """JOBPORTAL_OUTPUT_DIR wins (used when running in the cloud), else settings.yaml. A profile gets its own
        sub-folder, so its briefings and its seen-jobs history never mix with the main one."""
        raw = os.getenv("JOBPORTAL_OUTPUT_DIR") or self["app"].get("output_dir", "out")
        p = Path(raw).expanduser()
        p = p if p.is_absolute() else PROJECT_ROOT / p
        return p / self.profile if self.profile else p

    @property
    def data_dir(self) -> Path:
        return self.output_dir / "data"


def _merge(base: dict, over: dict) -> dict:
    """Profile settings on top of the main ones: dicts merge key by key, anything else (lists, text) replaces."""
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_settings(path: str | os.PathLike | None = None, profile: str | None = None,
                  profiles_dir: str | os.PathLike | None = None) -> Settings:
    """config/settings.yaml, plus config/profiles/<profile>.yaml on top when a profile is given."""
    p = Path(path) if path else DEFAULT_SETTINGS
    with open(p, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if profile:
        prof = Path(profiles_dir or PROFILES_DIR) / f"{profile}.yaml"
        if not prof.exists():
            raise FileNotFoundError(f"No such profile: {prof}")
        with open(prof, "r", encoding="utf-8") as fh:
            data = _merge(data, yaml.safe_load(fh) or {})
        data["_profile"] = profile
    return Settings(data)

