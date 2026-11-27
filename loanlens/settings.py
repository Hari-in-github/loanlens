"""Settings, read once from the environment (and a local .env file, never committed)."""

from __future__ import annotations

import json
import os
from typing import Any


def _load_dotenv() -> None:
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()

MODEL = os.environ.get("LOANLENS_MODEL", "gemini-4-hydrogen")
CHECK_MODEL = os.environ.get("LOANLENS_CHECK_MODEL", MODEL)
# A check usually takes one to two minutes; past this it is stopped and the borrower is told.
CHECK_SECONDS = int(os.environ.get("LOANLENS_CHECK_SECONDS", "300"))


def key_set() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


class LoanLensError(RuntimeError):
    """Something the check cannot do; said plainly, never defaulted."""


def parse_json(value: Any, job: str) -> Any:
    """A JSON reply (or one ADK already parsed). A fenced block is accepted; anything else is refused."""
    if isinstance(value, (dict, list)):
        return value
    text = str(value or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("\n") + 1 :] if "\n" in text else text
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise LoanLensError(f"{job}: the reply was not JSON ({exc})") from exc
