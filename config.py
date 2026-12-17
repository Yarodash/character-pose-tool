"""Settings: everything can be changed in a .env file next to this one; only FAL_KEY is needed, and the site can store it there itself."""
import os
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _read_env():
    path = HERE / ".env"
    for line in path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else ():
        name, eq, value = line.strip().partition("=")
        if eq and not name.startswith("#") and value.strip():
            name, value = name.strip(), value.strip().strip("\"'")
            if name == "FAL_KEY":  # the key saved on the site wins over an older one of the system
                os.environ[name] = value
            os.environ.setdefault(name, value)
    if "FAL_KEY" not in os.environ and os.name == "nt":  # a console opened before the key was stored does not have it
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as env:
                os.environ["FAL_KEY"] = winreg.QueryValueEx(env, "FAL_KEY")[0]
        except OSError:
            pass


def save_key(value):
    """Keep the key in .env, the other lines stay as they are, and use it from now on."""
    path = HERE / ".env"
    old = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    rest = [line for line in old if line.partition("=")[0].strip() != "FAL_KEY"]
    tmp = HERE / ".env.tmp"
    tmp.write_text("\n".join([*rest, f"FAL_KEY={value}"]) + "\n", encoding="utf-8")
    replace(tmp, path)
    os.environ["FAL_KEY"] = value


_read_env()
_get = os.environ.get

DATA = Path(_get("FLOW_DATA") or HERE / "data")        # runs, pictures, the money ledger
LEDGER = Path(_get("FLOW_LEDGER") or DATA / "spent.json")
LIMIT_USD = float(_get("FAL_LIMIT_USD") or 10)          # a hard stop: no paid call is sent beyond it
PORT = int(_get("FLOW_PORT") or 7870)

# Models. The two LLM steps go through fal's OpenRouter endpoint, so any model of its catalogue can be named here.
TEXT_MODEL = _get("TEXT_MODEL") or "anthropic/claude-sonnet-5.5"     # writes the prompts, sees no pictures
CHECK_MODEL = _get("CHECK_MODEL") or "anthropic/claude-sonnet-5.5"   # looks at the composition
COMPOSER = "google/nano-banana-3"
PAINTER = "blackforestlabs/flux-3/klein/base/edit-image/lora"
TRAINER = "blackforestlabs/flux-3/klein/base/trainer"


def replace(tmp, path):
    """Put a finished file in place. Windows refuses while anyone (an antivirus, a backup) has the old one open: wait a little."""
    for n in range(40):
        try:
            return tmp.replace(path)
        except PermissionError:
            if n == 39:
                raise
            time.sleep(0.1)


SIZES = {"portrait": (2560, 3840), "landscape": (3840, 2560), "square": (3840, 3840)}
RATIO = {"portrait": "2:3", "landscape": "3:2", "square": "1:1"}
TONE = 0.6           # strength of the colour step, 0 = off
LORA_SCALE = float(_get("LORA_SCALE") or 1.0)
