"""What the owner's own words allow JARVIS during this turn (the Orb's side of JARVIS 3.12 on the web).

- has_link: the owner sent a web address, so the Orb offers JARVIS's browser tools for it.
- approves_risky: the owner said yes to JARVIS's question about sending, posting, deleting, subscribing or
  signing in, so JARVIS may press that in his own window during this turn. Buying and paying are never
  allowed (the owner: "He can't buy or pay"); JARVIS refuses those whatever the Orb says.
- grant_key: the key the Orb passes along with the permissions (~/.fcc/orb_grant.key). No tool shows it to
  the model, so the model can never give itself a permission.
"""

import os
import re
import secrets
import threading

from free_claude_code.config import paths

ASK_WORDS = (
    "send",
    "post",
    "publish",
    "tweet",
    "reply",
    "comment",
    "share",
    "delete",
    "subscribe",
    "sign in",
    "log in",
    "login",
    "sign up",
    "register",
    "upload",
)
_ASK = re.compile(
    r"\b(" + "|".join(w.replace(" ", " ?") for w in ASK_WORDS) + r")\b", re.I
)
_YES = re.compile(
    r"^\s*(yes|yeah|yep|yup|sure|ok|okay|go ahead|do it|send it|post it|press it|"
    r"confirm(?:ed)?|approved?|please do|y)\b",
    re.I,
)
_NOT = re.compile(r"\b(no|nope|not|don'?t|do not|stop|wait|cancel|never)\b", re.I)
_LINK = re.compile(r"(https?://\S+|\bwww\.[a-z0-9-]+\.[a-z]{2,}\S*)", re.I)
GRANT_KEY_FILE = "orb_grant.key"
_KEY_LOCK = threading.Lock()


def has_link(text: str) -> bool:
    return bool(_LINK.search(str(text or "")))


def approves_risky(owner_text: str, last_reply: str) -> bool:
    """A plain yes (no "no", "don't", "wait"...) to JARVIS's last answer, which asked about pressing
    something that sends, posts, deletes, subscribes or signs in."""
    owner = str(owner_text or "")
    reply = str(last_reply or "")
    if not _YES.search(owner) or _NOT.search(owner):
        return False
    return "?" in reply and bool(_ASK.search(reply))


def grant_key() -> str:
    """The Orb's key for JARVIS's permission tool: made once, kept in FCC's folder."""
    path = paths.config_dir_path() / GRANT_KEY_FILE
    with _KEY_LOCK:
        try:
            key = path.read_text(encoding="utf-8").strip()
            if re.fullmatch(r"[0-9a-f]{64}", key):
                return key
        except OSError:
            pass
        key = secrets.token_hex(32)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f".{GRANT_KEY_FILE}.{secrets.token_hex(4)}")
        temp.write_text(key, encoding="utf-8")
        os.replace(temp, path)
        return key
