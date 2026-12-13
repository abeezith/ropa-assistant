"""User settings (%APPDATA%\\ROPA-Assistant\\settings.json), org defaults and API keys.

API keys live only in Windows Credential Manager (via keyring) - never in files.
Org defaults (grievance channel, breach playbook, ...) live in ROPA_org_defaults.json next to the
master register so the DPO maintains one copy for everybody; a local copy is the fallback.
"""
from __future__ import annotations

import getpass
import json
import os
import shutil
import sys

APP_DIR_NAME = "ROPA-Assistant"
KEYRING_SERVICE = "PF-ROPA-Assistant"
ORG_DEFAULTS_NAME = "ROPA_org_defaults.json"


def resource_path(*parts):
    """Path to bundled files (works in PyInstaller one-file and from source)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, *parts)


def app_dir():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    p = os.path.join(base, APP_DIR_NAME)
    os.makedirs(p, exist_ok=True)
    return p


DEFAULT_SETTINGS = {
    "provider": "anthropic",
    "models": {},                 # provider -> model override
    "base_urls": {},              # provider -> base url override
    "custom_residency": "outside_india",
    "fallbacks": [],              # ordered provider ids
    "allow_cross_border_fallback": False,
    "mask_pii": True,             # always on for cloud providers; optional for local
    "budget_chars": {"cloud": 45000, "local": 14000},
    "ollama_num_ctx": 16384,
    "concurrency": {"cloud": 3, "local": 1},
    "ocr": True,
    "ocr_max_pages": 25,
    "max_file_mb": 60,
    "master_path": "",
    "template_path": "",
    "owner_name": "",
    "owner_role": "",
    "owner_email": "",
    "recent_folders": [],
    "log_outbound": True,
}


def load_settings():
    p = os.path.join(app_dir(), "settings.json")
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as fh:
                saved = json.load(fh)
            for k, v in saved.items():
                if isinstance(v, dict) and isinstance(s.get(k), dict):
                    s[k].update(v)
                else:
                    s[k] = v
        except Exception:
            pass
    if not s.get("owner_name"):
        try:
            s["owner_name"] = getpass.getuser()
        except Exception:
            pass
    return s


def save_settings(s):
    p = os.path.join(app_dir(), "settings.json")
    clean = {k: v for k, v in s.items() if "key" not in k.lower() or k == "keys_set"}
    clean.pop("keys_set", None)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(clean, fh, indent=2)
    os.replace(tmp, p)


def template_path(s):
    """Return (path, kind). kind: 'template' (chosen or found next to the register), 'bundled', 'master' (schema
    read from the register itself) or None. The organisation's template is not shipped in the public build."""
    import glob
    p = s.get("template_path")
    if p and os.path.exists(p):
        return p, "template"
    mp = s.get("master_path") or ""
    if mp:
        for c in sorted(glob.glob(os.path.join(os.path.dirname(mp) or ".", "ROPA_Template*.xlsx"))):
            return c, "template"
    for c in sorted(glob.glob(resource_path("assets", "ROPA_Template*.xlsx"))):
        return c, "bundled"
    if mp and os.path.exists(mp):
        return mp, "master"
    return None, None


# ---------------------------------------------------------------- keys

_keyring = None


def _kr():
    global _keyring
    if _keyring is None:
        import keyring
        if sys.platform == "win32":
            try:  # explicit backend: entry-point discovery is unreliable inside PyInstaller builds
                from keyring.backends.Windows import WinVaultKeyring
                keyring.set_keyring(WinVaultKeyring())
            except Exception:
                pass
        _keyring = keyring
    return _keyring


def get_key(provider):
    env = os.environ.get(f"ROPA_{provider.upper()}_API_KEY")
    if env:
        return env
    try:
        return _kr().get_password(KEYRING_SERVICE, provider) or ""
    except Exception:
        return ""


def set_key(provider, key):
    _kr().set_password(KEYRING_SERVICE, provider, key.strip())


def delete_key(provider):
    try:
        _kr().delete_password(KEYRING_SERVICE, provider)
    except Exception:
        pass


def keyring_backend_name():
    try:
        return type(_kr().get_keyring()).__name__
    except Exception as e:
        return f"unavailable ({e})"


# ---------------------------------------------------------------- org defaults

def org_defaults_path(s):
    mp = s.get("master_path")
    if mp:
        d = os.path.dirname(mp)
        if d and os.path.isdir(d):
            return os.path.join(d, ORG_DEFAULTS_NAME)
    return os.path.join(app_dir(), ORG_DEFAULTS_NAME)


def load_org_defaults(s):
    p = org_defaults_path(s)
    if not os.path.exists(p):
        src = resource_path("assets", "org_defaults.json")
        try:
            shutil.copyfile(src, p)
        except Exception:
            with open(src, "r", encoding="utf-8") as fh:
                return json.load(fh), src
    with open(p, "r", encoding="utf-8") as fh:
        return json.load(fh), p


def save_org_defaults(s, data):
    p = org_defaults_path(s)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, p)
    return p
