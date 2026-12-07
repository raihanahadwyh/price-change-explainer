# settings.py
# One place that reads the settings, for developers and for the installed program.
#
# Order (SUBMISSION.md 3.3 rule 6):
#   1. environment variables (developers; a .env file in the project folder is loaded into them)
#   2. settings.json in the user's own data folder (written by the first-run screen)
#      Windows: %APPDATA%\PriceChangeExplainer\settings.json
#
# Setting names are the same as in .env.example.

import json
import os
import sys
from pathlib import Path

APP_NAME = "PriceChangeExplainer"
NAMES = ["LLM_PROVIDER", "LLM_API_KEY", "LLM_MODEL", "LLM_TIMEOUT_SECONDS",
         "LLM_PRICE_INPUT_PER_1M", "LLM_PRICE_OUTPUT_PER_1M",
         "EXPORTS_DIR", "COMPANY_FILES_DIR", "USE_SAMPLE_DATA"]
# Model chosen in submission/evaluation.md; prices from https://developers.openai.com/api/docs/pricing (read 2026-12-07)
DEFAULTS = {"LLM_PROVIDER": "openai", "LLM_MODEL": "gpt-6-luna", "LLM_TIMEOUT_SECONDS": "60",
            "LLM_PRICE_INPUT_PER_1M": "0.10", "LLM_PRICE_OUTPUT_PER_1M": "0.50", "USE_SAMPLE_DATA": "0"}


def is_installed():
    # True when running from the PyInstaller build
    return getattr(sys, "frozen", False)


def app_root():
    # Where the program's own files are (prompts/, sample_data/, config/)
    if is_installed():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[1]


def user_folder():
    # The user's own data folder, outside the install folder
    base = os.getenv("APPDATA") or str(Path.home() / ".config")
    folder = Path(base) / APP_NAME
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def settings_file():
    return user_folder() / "settings.json"


def work_folder():
    # Where cleaned data, answers and logs go
    if os.getenv("WORK_DIR"):
        return Path(os.getenv("WORK_DIR"))
    return user_folder() if is_installed() else app_root()


def load_dotenv():
    env = app_root() / ".env"
    if is_installed() or not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def read_file():
    path = settings_file()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def get(name, default=None):
    load_dotenv()
    if os.getenv(name):
        return os.getenv(name)
    value = read_file().get(name)
    if value not in (None, ""):
        return str(value)
    return DEFAULTS.get(name, default)


def save(values):
    # Only known setting names are written; nothing else can be put in the file
    current = read_file()
    for key, value in values.items():
        if key in NAMES:
            current[key] = value
    settings_file().write_text(json.dumps(current, indent=2), encoding="utf-8")


def masked_key():
    key = get("LLM_API_KEY") or ""
    return f"••••••••{key[-4:]}" if len(key) > 8 else ""


def is_set_up():
    data_ok = get("USE_SAMPLE_DATA") == "1" or (get("EXPORTS_DIR") and get("COMPANY_FILES_DIR"))
    ai_ok = bool(get("LLM_API_KEY")) or get("LLM_PROVIDER") in ("off", "fake")
    return bool(data_ok and ai_ok)


def data_folders():
    # (exports folder, company files folder) chosen by the user, or the built-in sample
    if get("USE_SAMPLE_DATA") == "1":
        sample = app_root() / "sample_data"
        return sample / "exports", sample / "company_files"
    return Path(get("EXPORTS_DIR") or ""), Path(get("COMPANY_FILES_DIR") or "")
