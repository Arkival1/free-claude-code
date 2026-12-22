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
    r"^\s*(?:(?:ye+(?:a+h?s?|s+|p|h)?|ya+h?|yup|yh|sure|ok|okay|alright|absolutely|of course|go ahead|go for it|do it|"
    r"use it|send it|post it|press it|confirm(?:ed)?|approved?|please do|y|(?:i )?allow(?:ed)?(?: it)?|"
    r"(?:permission )?granted|(?:you're|you are|ur|u r) allowed)\b"
    # "you can" and nothing more ("you can use python" is about something else)
    r"|(?:you|u) (?:can|may)(?: (?:do|use|press|click|send|post|join|like|follow|delete) (?:it|that|them))?\W*$)",
    re.I,
)
_NOT = re.compile(r"\b(no|nope|not|don'?t|do not|stop|wait|cancel|never)\b", re.I)
_LINK = re.compile(r"(https?://\S+|\bwww\.[a-z0-9-]+\.[a-z]{2,}\S*)", re.I)
GRANT_KEY_FILE = "orb_grant.key"
_KEY_LOCK = threading.Lock()


def has_link(text: str) -> bool:
    return bool(_LINK.search(str(text or "")))


# The owner's own browser (his logins and tabs) only when his words ask for it; otherwise JARVIS's window.
_OWN_BROWSER = re.compile(
    r"\b(my|own)\s+(web\s+)?(browser|chrome|edge|firefox|opera|brave|tabs?|account)\b"
    r"|\b(logged|signed)\s+in\b",
    re.I,
)


def wants_own_browser(text: str) -> bool:
    return bool(_OWN_BROWSER.search(str(text or "")))


def links_in(text: str) -> list[str]:
    """The links in the owner's message (a full stop or bracket after one is not part of it)."""
    return [m.rstrip(".,;:!?)]}'\"") for m in _LINK.findall(str(text or ""))]


def _page(address: str) -> str:
    text = str(address or "").strip().casefold()
    text = re.sub(r"^[a-z][a-z0-9+.-]*://", "", text).removeprefix("www.")
    return text.split("#", 1)[0].rstrip("/")


def same_page(address: str, links: list[str]) -> bool:
    """address is one of links: http/https, www., a trailing slash or a #part make no difference."""
    page = _page(address)
    return bool(page) and any(page == _page(link) for link in links)


def says_yes(text: str) -> bool:
    """A plain yes: no "no", "don't" or "wait" in it."""
    return bool(_YES.search(text)) and not _NOT.search(text)


# Joining, following, liking, voting: others see it, so JARVIS asks first (his 3.14). These are everyday
# words too ("Would you like...", "Shall I follow the link?"), so they count only in his question.
_SOCIAL = r"(?:join|(?:un)?follow|(?:dis|un)?like|(?:(?:up|down)[ -]?)?vote|react|re-?post|retweet|connect|block|report)"
_ASK_SOCIAL = re.compile(
    rf"\b(?:press|click|tap|hit)\b[^?]{{0,40}}\b{_SOCIAL}\b"
    r"|\b(?:(?:up|down)[ -]?vote|re-?post|retweet)\b|\bjoin\b"
    r"|\b(?:un)?follow\b(?! (?:the|that|this|a|your|up)\b)"
    r"|(?<!you )(?<!you'd )\blike (?:it|this|that|the|his|her|their)\b"
    r"|\badd\b[^?]{1,40}\bfriend\b",
    re.I,
)


def asks_risky(reply: str) -> bool:
    """Does JARVIS ask here about sending, posting, joining, liking, deleting, subscribing or signing in?"""
    if "?" not in reply:
        return False
    parts = re.split(r"(?<=[.!?])\s+|\n+", reply)
    questions = " ".join(p for p in parts if p.rstrip("*_`\"')] ").endswith("?"))
    return bool(_ASK.search(reply) or _ASK_SOCIAL.search(questions))


def approves_risky(owner_text: str, last_reply: str) -> bool:
    """A plain yes to JARVIS's last answer, which asked about pressing something of that kind."""
    return says_yes(str(owner_text or "")) and asks_risky(str(last_reply or ""))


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
