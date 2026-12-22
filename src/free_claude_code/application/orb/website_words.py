"""What the owner's words allow JARVIS on websites.

The owner (2026-12-22): "on webpages he can only read unless I tell him he can use the website".
JARVIS keeps that rule himself (web_rules.py, his 3.14). This is where the telling is heard:

- "you can use this website", "you can use ikea.com", a yes to "May I use ikea.com?": for this chat;
- "press the blue button", a yes to "Shall I press Show map?", "just this once": for this answer;
- "don't use amazon" takes one back; "only read", "stop clicking": all that he allowed is over.

All other words allow nothing. Buying is never allowed, and sending, joining and the like still wait
for his yes (owner_words.approves_risky).
"""

import difflib
import re
from dataclasses import dataclass

from .owner_words import asks_risky, questions_in, says_yes

# "this website" and nothing says which: JARVIS takes the first one he works on, and no other.
THIS = "?"
ANY = "*"
LONG = 800  # a longer message has pasted text in it: only its start and end are his own words
MOST_NAMES = 5


@dataclass(frozen=True, slots=True)
class WebsiteWords:
    """Websites he may use, not only read: from now on in this chat, or only for this answer."""

    chat: tuple[str, ...] = ()
    now: tuple[str, ...] = ()
    stop: tuple[str, ...] = ()  # these he may no longer use
    only_read: bool = False  # all that was allowed before is over
    always: bool = False  # "always", "from now on": also in the next chats
    finds: bool = False  # "find a shop and use the website": not the one he was on


@dataclass(frozen=True, slots=True)
class _Talk:
    """What "this website", "it" and "them" can mean."""

    place: tuple[str, ...] = ()  # the websites his message names, or goes to
    goes: bool = False  # "go to argos and ..."
    told: tuple[str, ...] = ()  # the websites in JARVIS's last answer
    about: bool = False  # that answer was about a website


# ---------------------------------------------------------------- his typing
# A website on his own PC, whatever its number is: "localhost".
_THIS_PC = re.compile(
    r"(?<![\w.-])(?:https?://)?(?:localhost|127(?:\.\d{1,3}){3})(?![\w-]|\.\w)(?::\d+)?(?:/[^\s,;]*)?"
)


def _spelled(match: re.Match[str]) -> str:
    """ "webiste" -> "website": he types fast."""
    words = ("website", "websites", "webpage", "webpages")
    close = difflib.get_close_matches(match[0], words, 1, 0.8)
    return close[0] if close else match[0]


def _tidy(text: str) -> str:
    said = re.sub(r"\s*\n\s*", ". ", str(text or "").replace("\u2019", "'").strip())
    said = _THIS_PC.sub("localhost", " ".join(said.casefold().split()))
    said = re.sub(r"\s+dot\s+(?=(?:com|org|net|co|io|uk|de|tv|gg)\b)", ".", said)
    said = re.sub(r"\bweb (sites?|pages?)\b", r"web\1", said)
    return re.sub(r"\bw\w{5,9}\b", _spelled, said)


# ---------------------------------------------------------------- which website
# Endings that count without https:// or www. in front ("notes.md" and "server.py" are files, and
# "yes.it is fine" has a space missing).
_ENDINGS = """com org net io co uk de fr nl es eu ca au jp br pl se dk fi ch pt cz tv gg app dev ai info
    biz shop store blog xyz online tech club edu gov wiki games zone museum nz ie ru cn kr mx za gr hu ro ua tr
    example"""
_ENDS = frozenset(_ENDINGS.split())
# After "you can use" other endings count too ("lamps.coffee"), but not a file's.
_FILES = """py pyw js mjs ts jsx tsx json html htm css md txt csv tsv pdf doc docx xls xlsx ppt pptx odt rtf png jpg jpeg
    gif svg webp bmp ico mp mkv mov avi webm wav ogg flac zip rar tar gz exe msi bat cmd ps sh gd tscn tres godot cs cpp
    cc hpp java kt rs go rb php sql db sqlite xml yaml yml toml ini cfg conf env log blend fbx obj glb gltf stl step dwg
    psd zim gguf safetensors onnx bin iso dll lua ahk srt vtt"""
_FILE_ENDS = frozenset(_FILES.split())
_ADDRESS = re.compile(
    r"(?<![@\w.-])(https?://|www\.)?((?:[a-z0-9-]{1,63}\.){1,6}([a-z]{2,20}))\b(?::\d+)?(?:/[^\s,;]*)?"
)
_NAME = r"[a-z0-9][a-z0-9-]{2,30}"
# What may come after "it", or after the bare name of a website ("amazon for that", "amazon and ebay";
# "server.py" is a file).
_AFTER = (
    r"(?=\s*(?:$|[.,!?;:)](?!\w)|(?:and|or|to|for|now|if|as|like|with|not|again|too|also|today|tonight|please|"
    r"pls|plz|jarvis|sir|but|then|so|because|cause|coz|cuz|freely|when|whenever|any\s?more|instead)\b))"
)
# Names that are websites whatever is said about them: "use amazon and find me ram".
_KNOWN_NAMES = """adidas airbnb alibaba aliexpress alternate amazon argos asda asos autotrader bestbuy booking bol
    canva costco craigslist currys curseforge deliveroo depop doordash ebay etsy expedia facebook fandom gamestop
    github glassdoor gumtree homedepot ifixit ikea imdb indeed instagram itch justeat lidl localhost macys modrinth netflix
    newegg nexusmods nike overclockers pcpartpicker pinterest quora reddit rightmove roblox rockauto sainsburys
    screwfix shein skyscanner spotify target temu tesco thingiverse tiktok tripadvisor trustpilot twitch twitter
    ubereats vinted walmart wayfair wikihow wikipedia youtube zalando zillow"""
_KNOWN = frozenset(_KNOWN_NAMES.split())
# "you can use ..." and it is no website: little words, things on a PC, programs, orders (and search
# engines, which he may use anyway).
_OTHER_THINGS = """a an and any all another both each every few following for it its me more most my next no none old
    one ones other others our own same some that the their them there these this those us what whatever which with
    without your you first second third last previous whole current open new different big small long short simple plain
    just only yes sure okay thanks sir
    website websites site sites webpage webpages page pages web internet online offline network wifi vpn link links
    computer laptop machine pc phone screen screens screenshot screenshots mouse keyboard keyboards mic microphone camera
    webcam headphones speakers scanner sound voice vision video videos music photo photos pictures
    app apps program programs software tool tools plugin plugins skill skills shortcut shortcuts button buttons file files
    folder folders note notes notepad list lists table tables text word words number numbers bullet bullets color colors
    colour colours emoji emojis language slang english french german spanish time times data database memory live local
    browser browsers chrome edge firefox opera bing google duckduckgo adblock android iphone windows desktop
    advisor autopilot jarvis orb orbs opus claude gemini groq model models qwen whisper lmstudio magnitude mcp obsidian rag
    rec recorder research search studio vault workflow workflows workstation
    animation api apis bash blender code commands css discord docker download downloads excel ffmpeg git godot html java
    javascript node npm paint photoshop powerpoint powershell python react rust shell steam tailwindcss terminal
    typescript unity unreal
    buy check click compare find get give go help look make order press put read scroll see show start stop take tell
    try type use watch work write"""
_NO_SITE = frozenset(_OTHER_THINGS.split())


MOST_SITES = 50  # of the owner's own list; JARVIS reads as many
_LISTED = re.compile(r"[a-z0-9][a-z0-9-]{1,59}")
# "co.uk" would be every website of a country.
_COUNTRY = re.compile(r"(?:com?|org?|net?|gov?|gob|edu|ac)(?:\.[a-z]{2})?")


def sites_in(text: str) -> tuple[str, ...]:
    """The websites whose address is in the text: "https://www.ikea.com/gb/en/" -> "ikea.com"."""
    found = [
        host.removeprefix("www.")
        for start, host, end in _ADDRESS.findall(text)
        if start or end in _ENDS
    ]
    if _THIS_PC.search(text):
        found.append("localhost")
    return tuple(dict.fromkeys(found))


def clean_sites(values: object) -> list[str]:
    """The owner's own list ("Websites he may always use") as he types or pastes it: an address becomes its
    website, a name (amazon) and "*" stay, anything else is left out. JARVIS reads the same list (his
    web_rules.py), so what is kept here is what he goes by."""
    found: list[str] = []
    for value in values if isinstance(values, list) else ():
        text = value.strip().casefold() if isinstance(value, str) else ""
        if _THIS_PC.fullmatch(text):
            site = "localhost"
        elif address := _ADDRESS.fullmatch(text):
            site = address[2].removeprefix("www.")
        else:
            site = text if text == ANY or _LISTED.fullmatch(text) else ""
        if site and site not in found and not _COUNTRY.fullmatch(site):
            found.append(site)
    return found[:MOST_SITES]


def _names(text: str, sure: bool = False) -> tuple[str, ...]:
    """ "amazon, ebay.com and argos for that" -> amazon, ebay.com, argos: the websites it starts with.
    `sure`: of names without an ending only well-known ones, and "the argos website"."""
    found: list[str] = []
    lone = False  # after a plain comma, and the list doesn't go on: "ikea.com, sir"
    while len(found) < MOST_NAMES:
        address = _ADDRESS.match(text)
        name = address or re.match(
            rf"(?:the\s+)?({_NAME})(?:'s)?(\s+(?:web)?(?:site|page|shop|store)\b)?{_AFTER}",
            text,
        )
        if not name:
            break
        sites = sites_in(address[0]) if address else ()
        if not sites:
            word, surely = name[1] or "", False
            if not address:
                surely = bool(name[2])
            elif address[3] not in _FILE_ENDS:
                word = address[2].split(".")[-2]  # "olx.lt", "amazon.thanks"
            if word in _NO_SITE or len(word) < 3 or word.endswith("ing"):
                break
            if (sure or lone) and not surely and word not in _KNOWN:
                break
            sites = (word,)
        found += sites
        text = text[name.end() :]
        more = re.match(r"\s*(?:,\s*(?:(?:and|or)\s+)?|(?:and|or)\s+)", text)
        if not more:
            break
        text = text[more.end() :]
        lone = more[0].strip() == "," and not re.match(
            rf"{_NAME}\s*(?:,|and\b|or\b)", text
        )
    return tuple(found)


_SITES = r"(?:web)?(?:sites|pages)\b"
_IT = re.compile(
    rf"(?:(?P<many>them|those|these|both|all\s+of\s+(?:them|those|these))|it|that|this|(?:this|that)\s+one){_AFTER}"
)
_ANY_SITE = re.compile(
    r"(?:any|all|every|other|more|whatever|whichever|what\s?ever)\s+(?:of\s+)?(?:(?:the|these|those|other)\s+)?"
    r"(?:web)?(?:site|page)s?\b"
)
_THESE_SITES = re.compile(
    rf"(?:(?:the\s+)?|(?P<these>(?:these|those|both|(?:the|these|those)\s+\w+)\s+)){_SITES}"
)
_SEARCH_BOX = re.compile(
    r"(?:(?:the|its|their|this|that)\s+)?(?:(?:website|site|page)(?:'s)?\s+search(?:\s*(?:box|bar|field))?|search\s*(?:box|bar|field))\b"
    r"(?:\s+(?:on|of|in|at)\s+(?P<on>.+))?"
)
# "the website", not "the website builder" or "the page title".
_THIS_SITE = re.compile(
    r"(?:(?:this|the|that|a|your|my|their|its|his|her)\s+)?(?:(?:same|whole|current|open)\s+)?(?:website|site|webpage|page)\b(?!'s)"
    r"(?!\s+(?:studio|builder|maker|template|theme|layout|design|style|code|html|css|files?|folder|project|names?|titles?|text|"
    r"links?|address|url|map|logo|pictures?|images?|colou?rs?|fonts?|(?:you|i|we)\s+(?:made|built|wrote|created|sent))\b)"
)


def _websites(what: str, talk: _Talk, sure: bool = False) -> tuple[str, ...]:
    """Which websites the words after "use" mean; () when they are about something else."""
    what = re.split(r"[.!?;](?:\s|$)|\b(?:but|unless)\b", what, maxsplit=1)[0].strip()
    if it := _IT.match(what):
        if talk.goes:
            return talk.place
        if it["many"]:
            return talk.told
        return (talk.told if len(talk.told) == 1 else (THIS,)) if talk.about else ()
    if _ANY_SITE.match(what):
        return (ANY,)
    if some := _THESE_SITES.match(what):
        return talk.place or talk.told or ((THIS,) if some["these"] else (ANY,))
    if box := _SEARCH_BOX.match(what):
        return (_websites(box["on"], talk) if box["on"] else ()) or (THIS,)
    if _THIS_SITE.match(what):
        return sites_in(what) or talk.place or (THIS,)
    return _names(what, sure) or sites_in(what)


_GOING_TO = re.compile(r"\b(?:go\s+(?:on|to|on\s+to)|visit|open(?:\s+up)?)\s+(.{3,80})")


def _talk(said: str, last_reply: str) -> _Talk:
    going = _GOING_TO.findall(said)
    names = tuple(n for words in going for n in (sites_in(words) or _names(words))[:1])
    reply = _tidy(last_reply[-2000:])
    told = sites_in(reply)
    about = bool(told) or bool(
        re.search(r"\bonly\s+read|\b(?:web)?(?:site|page)s?\b", reply)
    )
    place = sites_in(said) or tuple(dict.fromkeys(names))
    return _Talk(place, bool(names), told, about)


# ---------------------------------------------------------------- telling him
_WHAT = r"\s+(?P<what>.{1,160})"
_USE = rf"(?:use|using|control|operate|interact\s+with){_WHAT}"
_HE = r"(?:you|u|ya|he|jarvis)"
_HIM = r"(?:you|u|him|jarvis)"
_MAY = (
    rf"\b(?:{_HE}(?:'re|\s+are|\s+r|\s+is)?\s+(?:(?:now|also|always|just)\s+)?"
    r"(?:can|may|(?:allowed|free|welcome)\s+to)(?!\s*(?:not\b|n't|only\b))"
    rf"|(?:{_HE}(?:'ve|\s+have|\s+has)?(?:\s+got)?|i\s+give\s+{_HIM})\s+(?:my\s+|full\s+)?permission\s+to"
    rf"|i\s+(?:let|allow)\s+{_HIM}(?:\s+to)?|let\s+(?:him|jarvis)"
    r"|feel\s+free\s+to|go\s+ahead\s+and|it'?s\s+(?:ok|okay|fine)\s+to)\s+"
    r"(?:(?:now|also|always|just|please|totally|freely|actually|go\s+ahead\s+and)\s+)*"
)
_MAY_USE = re.compile(rf"(?:{_MAY}|\bi\s+(?:want|need)\s+{_HIM}\s+to\s+){_USE}")
_MAY_CLICK = re.compile(
    rf"{_MAY}(?:click|press|tap|type|do)\b(?:\s+\S+){{0,4}}?\s+(?:on|in|at|with){_WHAT}"
)
_FULL_CONTROL = re.compile(
    rf"\b(?:full|complete|total)\s+(?:control|access|permission)\s+(?:of|over|on|to|in|for|with){_WHAT}"
)
_JUST_USE = re.compile(
    r"(?:^|[.!,;:]\s*|\b(?:and|then|now|please|pls|plz|just|also|so|ok|okay|yo|jarvis|yes|yea|yeah|yeas|sure|said)\s+)"
    rf"(?:use|try\s+using|try\s+to\s+use){_WHAT}"
)
_CAN_YOU_USE = re.compile(
    rf"\b(?:can|could|will|would)\s+(?:you|u)\s+(?:please\s+|just\s+)?use{_WHAT}"
)
# "who said you can use the website", "unless i tell you you can use it", "ask before you use it"
_NOT_SAID = re.compile(
    r"\b(?:unless|until|if|when|didn'?t|did\s+not|never|no|not|don'?t|who|why|which|how|whether)\b"
    r"|\bwhat\b(?!\s+i\s+(?:said|say|mean|meant))|(?<!you )(?<!u )(?<!that )(?<!it )\bbefore\b"
)
_ONCE = re.compile(
    r"\b(?:just|only)\s+(?:for\s+)?(?:this\s+)?(?:once|one\s+time|this\s+time)\b|\bthis\s+once\b"
)
_ALWAYS = re.compile(r"\b(?:always|from\s+now\s+on|forever|permanently|every\s+time)\b")
# "yes but don't buy anything" is a yes.
_BUT_NOT = re.compile(
    r"\b(?:don'?t|do\s+not|never|no)\s+(?:buy|pay|order|purchas|spend|send|post|delet|sign|log|join|comment|lik)"
    r"\w*\b[^.!?;,]*"
)


def _clause(said: str, at: int) -> str:
    """The words before `at` in the same sentence."""
    return re.split(r"[.!?;,]\s", said[:at])[-1]


def _said(
    pattern: re.Pattern[str], said: str, talk: _Talk, sure: bool = False
) -> list[str]:
    """The websites this way of saying it allows."""
    return [
        site
        for match in pattern.finditer(said)
        if not _NOT_SAID.search(_clause(said, match.start()))
        for site in _websites(match["what"], talk, sure)
    ]


def _allowed(said: str, talk: _Talk) -> tuple[str, ...]:
    """ "you can use ...", "use the website"."""
    found = _said(_MAY_USE, said, talk)
    # Of these only what is surely a website: "use python" and "you can click on the lamp" are not.
    for pattern in (_MAY_CLICK, _FULL_CONTROL, _JUST_USE):
        found += _said(pattern, said, talk, sure=True)
    return tuple(dict.fromkeys(found))


# ---------------------------------------------------------------- "only read", "don't use amazon"
_ONLY_READ = re.compile(
    r"(?<!\bi )(?<!'ve )(?<!\bwe )\b(?:only|just)\s+(?:to\s+|be\s+)?read(?:ing)?\b"
    r"(?=\s*(?:$|[.,!?;]|(?:again|now|please|pls|it|them|that|there|here|on|in|from|for|and|but|don'?t|do|until|unless|when|"
    r"mode|access|jarvis|sir|(?:(?:the|this|that|any|these|those)\s+)?(?:web)?(?:site|page)s?)\b))"
    r"|\bread[\s-]only\b"
)
_NOT_ONLY = re.compile(
    r"\b(?:don'?t|do\s+not|not|no\s+need)\s+(?:(?:have|need)\s+)?(?:to\s+)?(?:only|just)\s+(?:be\s+)?read(?:ing)?\b"
)
_NO_MORE = (
    rf"\b(?:(?:don'?t|do\s+not|never)(?:\s+(?:ever|want\s+{_HIM}\s+to))?|stop|quit|no\s+more"
    r"|(?:you|u)\s+(?:can'?t|cannot|can\s+not|may\s+not|mustn'?t|(?:are\s+not|aren'?t|not)\s+allowed\s+to))\s+"
    r"(?:(?:even|just|please|actually)\s+)?"
)
_PRESSING = r"(?:click|press|typ|touch|tap)(?:e|p?ing)?"
_STOP = re.compile(
    rf"{_NO_MORE}(?:"
    r"us(?:e|ing)\s+(?:(?:the|this|that|any|these|those|other)\s+)*(?:website|site|webpage|page)s?\b"
    r"|us(?:e|ing)\s+(?:it|them|that)\s+(?:any\s?more|again|now)\b"
    rf"|{_PRESSING}(?:\s+(?:on\s+)?(?:anything|things|stuff|buttons|around|(?:the|this|that)\s+(?:website|site|webpage|page))(?!\s+else))?"
    r"\s*(?:$|[.!?,;]|(?:any\s?more|now|please|pls|there|here|and|just|jarvis|sir|"
    r"(?:on|in)\s+(?:here|there|it|(?:(?:the|this|that|any)\s+)?(?:web)?(?:site|page)s?))\b))"
)
_STOP_ONE = re.compile(
    rf"{_NO_MORE}(?:us(?:e|ing)|{_PRESSING}(?:\s+\S+){{0,3}}?\s+(?:on|in|at)){_WHAT}"
)


def _taken_back(said: str) -> tuple[str, ...]:
    """The websites of "don't use amazon"."""
    found = [
        site
        for match in _STOP_ONE.finditer(said)
        for what in re.split(r"[.!?;,](?:\s|$)|\bbut\b", match["what"], maxsplit=1)[:1]
        for site in _names(what) or sites_in(what)
    ]
    return tuple(dict.fromkeys(found))


# ---------------------------------------------------------------- an order to press or type
_ORDER = re.compile(
    r"(?:^|[.!,;:]\s*|\b(?:and|then|now|please|pls|plz|just|also|so|ok|okay|jarvis|yes|yea|yeah|yeas|to)\s+"
    r"|\b(?:can|could|will|would)\s+(?:you|u)\s+|\b(?:you|u)\s+(?:can|may|should|must|need\s+to|have\s+to)\s+)"
    r"(?:(?:please|just|now|go|and|ahead)\s+)*"
    r"(?:(?:click|tap|tick|untick)\b"
    r"|press\b(?!\s+(?:release|conference|kit|review|coverage)s?\b)(?!\s+(?:the\s+)?(?:enter|return|esc|escape|space|spacebar|tab|"
    r"shift|ctrl|control|alt|delete|backspace|windows|win|f\d+|arrow|page\s?(?:up|down)|\w+\s+key)\b)"
    r"|hit\s+(?:the\s+)?(?:\S+\s+){0,3}?(?:button|link|tab)\b"
    r"|fill\s+(?:in|out)\b.{0,60}\b(?:form|field|fields|box|boxes|page|details|it)\b|fill\s+(?:it|this|that)\s+(?:in|out)\b"
    r"|type\s+(?!of\b|is\b|\d|me\b|up\b|out\b).{1,200}?\b(?:there|here|(?:in|into|on)\s+(?:(?:the|that|this|its|their|a)\s+)?(?:\w+\s+)?"
    r"(?:search|box|field|form|bar|website|site|webpage|page|input|chat|comments?))\b"
    r"|(?:add|put)\s+.{1,80}?\b(?:to|in|into)\s+(?:(?:the|my|your|a|ur)\s+)?(?:shopping\s+)?"
    r"(?:basket|cart|bag|trolley|wish\s?list|favou?rites)\b)"
)
# "why did you ...", "how do i click", "when i press", "make a game where you run and click"
_NO_ORDER = re.compile(
    r"\b(?:why|how|what|when|who|where|whether|if|did|does|make|build|create|write|code|design|learn|game)\b"
)


# "find a lamp shop and use their website"
_FINDS = re.compile(
    r"\b(?:find|search|google|look\s+(?:for|up)|pick|choose|open|go\s+(?:to|on))\b.*?\b(?:use|using)\b"
)


def _ordered(said: str) -> bool:
    """He tells JARVIS to press or type something."""
    return any(
        not _NO_ORDER.search(_clause(said, order.start()))
        for order in _ORDER.finditer(said)
    )


# ---------------------------------------------------------------- JARVIS asked first
_WANTS_A_YES = re.compile(
    r"\b(?:permission|allow|may\s+i|let\s+me|tell\s+me|say|your\s+(?:yes|ok|okay|word|go[\s-]ahead))\b"
)
# After the real question: "Is that all right, sir?", "Anything else?"
_JUST_CHECKING = re.compile(
    r"(?:(?:(?:is|would|will)\s+(?:that|this|it)\s+(?:be\s+)?)?(?:ok|okay|fine|all\s?right)\b[^?]{0,30}"
    r"|(?:or\s+)?(?:is\s+there\s+)?anything\s+else\b[^?]{0,40}"
    r"|(?:(?:shall|should|may)\s+i|sir|yes\s+or\s+no)(?:,?\s+sir)?)\?"
)


def _asked(reply: str) -> tuple[str, tuple[str, ...]]:
    """JARVIS's last question: ("use", websites), ("press", websites), or ("", ())."""
    sentences = re.split(r"(?<=[.!?])\s+", _tidy(reply[-2000:]))
    for index in range(len(sentences) - 1, -1, -1):
        sentence = sentences[index].strip("*_`\"')(] ")
        asks = sentence.endswith("?")
        if not (asks or _WANTS_A_YES.search(sentence)) or _JUST_CHECKING.fullmatch(
            sentence
        ):
            continue
        # The question may leave the name out: then the last one he wrote before it.
        place = sites_in(sentence) or sites_in(" ".join(sentences[:index]))[-1:]
        use = re.search(r"\b(?:use|using)\s+(.{1,160})", sentence)
        if use and (
            sites := _websites(use[1], _Talk(place, False, place, bool(place)))
        ):
            return "use", sites
        if not asks:
            continue
        if asks_risky(sentence) or re.search(
            r"\b(?:press|click|tap|tick|type|fill)\b|\badd\b.{0,80}\b(?:basket|cart|bag|trolley)\b",
            sentence,
        ):
            return "press", place or (THIS,)
        break  # his last question was about something else
    return "", ()


# ---------------------------------------------------------------- the whole message
def website_words(text: str, last_reply: str = "") -> WebsiteWords:
    """What the owner's message (after JARVIS's last answer) allows on websites."""
    pasted = len(text or "") > LONG
    said = _tidy(f"{text[:250]}\n{text[-250:]}" if pasted else text)
    talk = _talk(said, last_reply or "")
    allowed = _allowed(said, talk)
    stop = _taken_back(said)
    if _ONLY_READ.search(_NOT_ONLY.sub(" ", said)) or (_STOP.search(said) and not stop):
        named = tuple(s for s in allowed if s not in (THIS, ANY))
        return WebsiteWords(chat=named, stop=stop, only_read=True)
    asked, sites = _asked(last_reply or "")
    yes = bool(asked) and says_yes(
        _BUT_NOT.sub("", said), questions_in(last_reply or "")
    )
    finds = THIS in allowed and bool(_FINDS.search(said))
    this_one = allowed == (THIS,) and not finds
    if asked == "use" and (this_one or (yes and not allowed)):
        allowed = sites  # the one JARVIS asked about
    if allowed:
        if _ONCE.search(said):
            return WebsiteWords(now=allowed, stop=stop)
        return WebsiteWords(
            chat=allowed, stop=stop, always=bool(_ALWAYS.search(said)), finds=finds
        )
    now = _said(_CAN_YOU_USE, said, talk)
    if not now and asked == "press" and yes:
        now = list(sites)
    if not now and not pasted and _ordered(said):
        now = [*(sites_in(said) or (*talk.place, THIS))]
    return WebsiteWords(now=tuple(dict.fromkeys(now)), stop=stop)
