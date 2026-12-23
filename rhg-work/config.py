"""Settings of RHG Work (environment, or .env next to this file)."""
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_env():
    env = BASE_DIR / ".env"
    if not env.exists():
        return
    for raw in env.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()


def get(key, default=""):
    return os.environ.get(key) or default


def _json(key):
    """A JSON object from the environment; {} when unset. A value that cannot be read stops the start, so a wrong
    configuration is not mistaken for a missing one."""
    raw = get(key)
    if not raw:
        return {}
    v = json.loads(raw)
    if not isinstance(v, dict):
        raise ValueError(f"{key} must be a JSON object")
    return v


# "production" (sessions from Pulse) or "test" (demo people, demo data, simulated integrations)
ENV = get("WORK_ENV", "production")
TEST = ENV == "test"

APP_HOST = get("APP_HOST", "127.0.0.1")
APP_PORT = int(get("APP_PORT", "8768"))
DATA_DIR = Path(get("WORK_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = DATA_DIR / ("work-test.db" if TEST else "work.db")
PROOF_DIR = DATA_DIR / ("proofs-test" if TEST else "proofs")

IDENTITY_URL = get("IDENTITY_URL", "http://identity:8767").rstrip("/")
SERVICE_TOKEN = get("SERVICE_TOKEN")
COOKIE_NAME = get("COOKIE_NAME", "rhg_session")
PUBLIC_URL = get("WORK_PUBLIC_URL", "http://localhost:8768" if TEST else "https://dashboard.rhg.al/work").rstrip("/")
TZ = get("WORK_TZ", "Europe/Tirane")

# --- integrations: empty = "Content required"
# Teams: {"<unit code>": "<https address of the channel's Workflows webhook>"}
TEAMS_WEBHOOKS = _json("WORK_TEAMS_WEBHOOKS")
TEAMS_DIGEST_AT = get("WORK_TEAMS_DIGEST_AT", "08:15")
SHAREPOINT_HOST = get("WORK_SHAREPOINT_HOST", "revoal.sharepoint.com").lower()
# the sites documents may be linked from
SHAREPOINT_SITES = [s.strip().strip("/").lower() for s in get("WORK_SHAREPOINT_SITES").split(",") if s.strip()]

# --- MCP: reading and drafts are always on; proposals that change something wait for this switch
MCP_WRITES = get("WORK_MCP_WRITES", "on" if TEST else "off").lower() == "on"
