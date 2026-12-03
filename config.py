"""CareShield configuration.

DEMO ONLY: the hard-coded login below exists purely for demonstration.
Production deployments need proper authentication (hashed passwords, SSO/MFA,
rate limiting, HTTPS). Values can be overridden through environment variables / .env.
"""
import os
import secrets
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # python-dotenv is optional
    pass

BASE_DIR = Path(__file__).resolve().parent

DATABASE_PATH = os.environ.get("CARESHIELD_DB", str(BASE_DIR / "data" / "careshield.db"))

# Demo credentials (server side only, never sent to the browser).
DEMO_EMPLOYEE_ID = os.environ.get("CARESHIELD_EMPLOYEE_ID", "devadathsb")
DEMO_PASSWORD = os.environ.get("CARESHIELD_PASSWORD", "5663")

# Session signing key. Persisted to data/.secret_key so sessions survive restarts.
def _load_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = BASE_DIR / "data" / ".secret_key"
    key_file.parent.mkdir(exist_ok=True)
    if key_file.exists():
        return key_file.read_text().strip()
    key = secrets.token_hex(32)
    key_file.write_text(key)
    return key

SECRET_KEY = _load_secret_key()

# EXAMPLE response-time targets in hours (demonstration values, NOT official company deadlines).
RESPONSE_TARGET_HOURS = {
    "P1": float(os.environ.get("SLA_P1_HOURS", 4)),
    "P2": float(os.environ.get("SLA_P2_HOURS", 24)),
    "P3": float(os.environ.get("SLA_P3_HOURS", 72)),
    "P4": float(os.environ.get("SLA_P4_HOURS", 120)),
}

# Optional AI assistance (server side only).
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5")

STATUSES = ["Registered", "Assigned", "In Progress", "Waiting for Information", "Resolved", "Closed"]
OPEN_STATUSES = STATUSES[:4]
