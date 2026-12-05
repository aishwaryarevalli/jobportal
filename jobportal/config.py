"""Configuration loading: settings.yaml + .env secrets + your resume.

Everything user-tunable lives in config/settings.yaml. Secrets (passwords, API keys) live in a .env
file next to the project root, and the resume in config/resume.md; neither is ever committed.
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
RESUME_FILE = PROJECT_ROOT / "config" / "resume.md"


@dataclass
class Secrets:
    gmail_address: str | None = None
    gmail_app_password: str | None = None
    email_to: list[str] = field(default_factory=list)
    anthropic_api_key: str | None = None
    rapidapi_key: str | None = None

    @classmethod
    def from_env(cls) -> "Secrets":
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        to_raw = os.getenv("EMAIL_TO", "") or os.getenv("GMAIL_ADDRESS", "") or ""
        return cls(
            gmail_address=os.getenv("GMAIL_ADDRESS") or None,
            gmail_app_password=os.getenv("GMAIL_APP_PASSWORD") or None,
            email_to=[e.strip() for e in to_raw.split(",") if e.strip()],
            anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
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


def load_settings(path: str | os.PathLike | None = None, profile: str | None = None) -> Settings:
    """config/settings.yaml, plus config/profiles/<profile>.yaml on top when a profile is given."""
    p = Path(path) if path else DEFAULT_SETTINGS
    with open(p, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if profile:
        prof = PROFILES_DIR / f"{profile}.yaml"
        if not prof.exists():
            raise FileNotFoundError(f"No such profile: {prof}")
        with open(prof, "r", encoding="utf-8") as fh:
            data = _merge(data, yaml.safe_load(fh) or {})
        data["_profile"] = profile
    return Settings(data)


def load_resume(profile: str | None = None) -> str:
    """The resume text: config/resume.md (config/resume_<profile>.md for a profile), or the RESUME_TEXT
    (RESUME_TEXT_<PROFILE>) environment variable in cloud runs."""
    p = PROJECT_ROOT / "config" / (f"resume_{profile}.md" if profile else "resume.md")
    if p.exists():
        return p.read_text(encoding="utf-8")
    var = f"RESUME_TEXT_{profile.upper()}" if profile else "RESUME_TEXT"
    text = os.getenv(var, "")
    if not text.strip():
        raise FileNotFoundError(f"No resume found: put it in {p} (plain text) or set {var}")
    return text
