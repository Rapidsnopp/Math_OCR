from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str
    gemini_model: str
    gemini_fallback_models: tuple[str, ...]
    render_dpi: int
    crop_dpi: int
    output_dir: Path

    @property
    def has_gemini(self) -> bool:
        return bool(self.gemini_api_key)


def load_settings(api_key: str | None = None, model: str | None = None) -> Settings:
    key = (api_key or "").strip() or _env("GEMINI_API_KEY") or _env("GOOGLE_API_KEY")
    primary = (model or "").strip() or _env("GEMINI_MODEL", "gemini-helium")
    fallbacks = tuple(
        m.strip()
        for m in _env(
            "GEMINI_FALLBACK_MODELS",
            "gemini-4-neon,gemini-3.8-flash,gemini-4-hydrogen",
        ).split(",")
        if m.strip() and m.strip() != primary
    )
    return Settings(
        gemini_api_key=key,
        gemini_model=primary,
        gemini_fallback_models=fallbacks,
        render_dpi=int(_env("RENDER_DPI", "180") or 180),
        crop_dpi=int(_env("CROP_DPI", "260") or 260),
        output_dir=Path(_env("OUTPUT_DIR", str(ROOT / "output"))),
    )
