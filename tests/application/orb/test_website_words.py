"""The owner (2026-12-22): "on webpages he can only read unless I tell him he can use the website".

This is the telling: what his words in the Orb allow. JARVIS keeps the rule itself (web_rules.py, his 3.14).
docs/superpowers/specs/2026-12-22-websites-only-read-design.md
"""

import random

import pytest

from free_claude_code.application.orb.owner_words import approves_risky
from free_claude_code.application.orb.website_words import (
    ANY,
    MOST_SITES,
    THIS,
    WebsiteWords,
    clean_sites,
    website_words,
)

MAY_I = "On ikea.com I only read, sir. May I use ikea.com?"


@pytest.mark.parametrize(
    "text,sites",
    [
        # which one he means is not in the message: the one in front
        ("you can use this website", (THIS,)),
        ("you can use the site", (THIS,)),
        ("u can use the website", (THIS,)),
        ("Yea you can use the website jarvis", (THIS,)),
        ("you can use the webiste now", (THIS,)),  # his typing
        ("you may use this web page", (THIS,)),
        ("you're allowed to use this website", (THIS,)),
        ("feel free to use the site", (THIS,)),
        ("go ahead and use the website", (THIS,)),
        ("ok use the website to find me a lamp", (THIS,)),
        ("you can click around on this website", (THIS,)),
        ("i said you can use the website", (THIS,)),
        ("you can use the website but dont buy anything", (THIS,)),
        ("you don't have to only read, you can use the website", (THIS,)),
        ("i want you to use the website", (THIS,)),
        ("i need u to use this website for me", (THIS,)),
        ("try using the website", (THIS,)),
        ("you are allowed to click on this website", (THIS,)),
        ("you can click stuff on this website", (THIS,)),
        ("you can do whatever you want on this website", (THIS,)),
        ("you have full control of this website", (THIS,)),
        ("you have full access to the website", (THIS,)),
        ("full control over this site", (THIS,)),
        ("you got my permission to use this site", (THIS,)),
        ("i give you permission to use the website", (THIS,)),
        ("you can interact with this website", (THIS,)),
        ("you can use the search box", (THIS,)),
        ("use the website's search to find it", (THIS,)),
        ("find a lamp shop and use their website", (THIS,)),
        # he names it
        ("you can use ikea.com", ("ikea.com",)),
        ("you can use https://www.ikea.com/gb/en/ for this", ("ikea.com",)),
        # One on his own PC, that he is building.
        ("you can use http://localhost:5173/", ("localhost",)),
        ("you can use http://127.0.0.1:5500/index.html for this", ("localhost",)),
        ("yo use localhost:3000 and press the button", ("localhost",)),
        ("open http://localhost:5173/shop and use the website", ("localhost",)),
        ("you can use http://localhost.evil.example/", ("localhost.evil.example",)),
        ("you can use ikea dot com", ("ikea.com",)),
        ("you can use Amazon", ("amazon",)),
        ("you can use the amazon website", ("amazon",)),
        ("you can use amazon's website to look", ("amazon",)),
        ("you can use amazon and ebay for that", ("amazon", "ebay")),
        (
            "you can use ikea.com, www.ebay.co.uk and argos",
            ("ikea.com", "ebay.co.uk", "argos"),
        ),
        ("you can use argos and ikea.com for that", ("argos", "ikea.com")),
        ("you can use argos, smyths and ebay", ("argos", "smyths", "ebay")),
        ("you can use ikea.com, cheers", ("ikea.com",)),
        ("you can use argos, bro", ("argos",)),
        ("you can use ytmp3.zone", ("ytmp3.zone",)),
        # An ending he rarely needs, or a space missing: the name in front of it counts.
        ("you can use olx.lt and ikea.com", ("olx", "ikea.com")),
        ("you can use amazon.thanks", ("amazon",)),
        ("yes use reddit.then tell me what they say", ("reddit",)),
        ("yo use amazon and find me ram", ("amazon",)),
        ("you can click stuff on ikea.com", ("ikea.com",)),
        ("full control on ikea.com", ("ikea.com",)),
        ("i give you permission to use ikea.com", ("ikea.com",)),
        ("you can use the search box on ikea.com", ("ikea.com",)),
        ("you can go to ikea.com and use it", ("ikea.com",)),
        ("go to argos and use it to find a lamp", ("argos",)),
        ("from now on you can always use ikea.com", ("ikea.com",)),
        # the message itself says where
        ("go to ikea.com, you can use the website, and find a lamp", ("ikea.com",)),
        ("open https://www.ikea.com/gb/en/ you can use the website", ("ikea.com",)),
        ("go to argos and find a lamp, you can use the site", ("argos",)),
        # any website
        ("you can use any website", (ANY,)),
        ("you can use all websites today", (ANY,)),
        ("you can use the websites you find", (ANY,)),
        ("use whatever site you want", (ANY,)),
        ("you can use whichever website you need", (ANY,)),
    ],
)
def test_he_says_a_website_may_be_used(text: str, sites: tuple[str, ...]) -> None:
    said = website_words(text)
    assert (said.chat, said.now, said.only_read) == (sites, (), False)


@pytest.mark.parametrize(
    "yes",
    [
        "yes",
        "Yeas",
        "ya",
        "sure",
        "ok",
        "go ahead",
        "you can",
        "u can",
        "of course",
        "go for it",
        "yes you can use it",
        "yes use it",
        "yes but don't buy anything",
        "allow it",
        "i allow it",
        "permission granted",
        "you're allowed",
    ],
)
def test_his_yes_to_may_i_use(yes: str) -> None:
    assert website_words(yes, MAY_I) == WebsiteWords(chat=("ikea.com",))


@pytest.mark.parametrize(
    "said",
    [
        "you can use this website",
        "yes you can use this website",
        "you can use the site",
        "ok use the website sir",
    ],
)
def test_this_website_is_the_one_he_asked_about(said: str) -> None:
    """His window may show another one by now: he looked with Google after he was refused."""
    asked = "I looked with Google, sir. May I use ikea.com?"
    assert website_words(said, asked).chat == ("ikea.com",)
    assert website_words(said, "May I use ikea.com or ebay.com?").chat == (
        "ikea.com",
        "ebay.com",
    )
    assert website_words(said, "It opens at nine.").chat == (THIS,)
    assert website_words(said, "Can I use this website, sir?").chat == (THIS,)


def test_the_website_he_still_has_to_find_is_not_the_one_he_asked_about() -> None:
    for said in (
        "find another lamp shop and use their website",
        "no, search for a cheaper shop and you can use the website",
    ):
        assert website_words(said, MAY_I).chat == (THIS,), said


@pytest.mark.parametrize(
    "asked,said",
    [
        # as a small model puts it in its own words
        (
            "On shop.example I can only read. Would you like me to use the website to add it?",
            WebsiteWords(chat=("shop.example",)),
        ),
        (
            "May I use ikea.com and press 'Add to basket'?",
            WebsiteWords(chat=("ikea.com",)),
        ),
        ("Can I use this website, sir?", WebsiteWords(chat=(THIS,))),
        (
            "On ikea.com I only read. May I use it to press Show map?",
            WebsiteWords(chat=("ikea.com",)),
        ),
        ("**May I use ikea.com?**", WebsiteWords(chat=("ikea.com",))),
        # pressing one thing is for this answer
        ('Shall I press "Show map"?', WebsiteWords(now=(THIS,))),
        (
            "Do you want me to click the filter on ikea.com?",
            WebsiteWords(now=("ikea.com",)),
        ),
        # he asks without a question mark
        (
            "I need your permission to use ikea.com, sir.",
            WebsiteWords(chat=("ikea.com",)),
        ),
        (
            "If you say I can use ikea.com, I'll press it.",
            WebsiteWords(chat=("ikea.com",)),
        ),
        # sending, joining and the like: the yes also opens the website for it
        (
            "Shall I post the comment on forum.example?",
            WebsiteWords(now=("forum.example",)),
        ),
        ("The reply is typed, sir. Shall I send it?", WebsiteWords(now=(THIS,))),
        # and these are no such question
        ("Would you like me to read more?", WebsiteWords()),
        ("Shall I use a table for that?", WebsiteWords()),
        ("I only read on ikea.com.", WebsiteWords()),
        ("", WebsiteWords()),
    ],
)
def test_what_he_says_yes_to(asked: str, said: WebsiteWords) -> None:
    assert website_words("yes", asked) == said


@pytest.mark.parametrize(
    "text",
    ["no", "nope", "no thanks", "not now", "wait", "yes no wait", "maybe", "why?"],
)
def test_no_yes(text: str) -> None:
    assert website_words(text, MAY_I) == WebsiteWords()


def test_it_is_the_website_he_was_told_about() -> None:
    told = "On ikea.com I only read, sir, so I did not press it."
    for text in ("you can use it", "ok you can use it", "use it", "i said use it"):
        assert website_words(text, told) == WebsiteWords(chat=("ikea.com",)), text
    this = "I only read on this website, sir."
    assert website_words("you can use it", this) == WebsiteWords(chat=(THIS,))
    # and "it" may be anything else
    assert website_words("you can use it", "The converter is ready.") == WebsiteWords()
    assert website_words("you can use it") == WebsiteWords()


def test_these_websites_are_the_ones_he_just_named() -> None:
    told = (
        "I found lamps on ikea.com, www.argos.co.uk and https://wayfair.com/lamps, sir."
    )
    three = ("ikea.com", "argos.co.uk", "wayfair.com")
    for text in (
        "you can use these websites",
        "you can use those sites",
        "you can use all of them",
        "you can use the websites",
    ):
        assert website_words(text, told) == WebsiteWords(chat=three), text
    assert website_words("you can use any website", told).chat == (ANY,)
    # which two is not known here: the first one he uses, not every website there is
    for text in ("you can use these two websites", "you can use both sites"):
        assert website_words(text, "Here they are, sir.").chat == (THIS,), text
    assert website_words("you can use them", "I made two notes.") == WebsiteWords()


def test_only_this_once() -> None:
    assert website_words("yes but just this once", MAY_I).now == ("ikea.com",)
    said = website_words("you can use the website just this once")
    assert (said.now, said.chat) == ((THIS,), ())
    # "for now" is until he says otherwise, or a new chat
    assert website_words("you can use the website for now").chat == (THIS,)


def test_always_is_heard() -> None:
    assert website_words("you can always use ikea.com").always
    assert website_words("from now on you can use ikea.com").always
    assert not website_words("you can use ikea.com").always


@pytest.mark.parametrize(
    "text",
    [
        "only read",
        "just read it",
        "only read again",
        "read only please",
        "ok go back to only reading",
        "just read the page dont click anything",
        "don't use the website",
        "dont use this site anymore",
        "stop using the website",
        "stop clicking",
        "you can't use the website anymore",
        "u cant use it anymore",
        "dont click on anything",
        "no more clicking please",
        "do not press anything on the page",
        "on webpages you can only read",
        "i want you to only read",
        "i dont want you to click anything",
        # the rule itself, as he told it
        "on webpages you can only read unless i tell you you can use the website",
        "make sure that he has full control over the mouse and webpages but only to read on webpages but on Reddit or "
        "something else like Reddit like ig or facebook he can click go to communities search up stuff but on webpages "
        "he can only read unless I tell him he can use the website",
    ],
)
def test_only_read(text: str) -> None:
    assert website_words(text) == WebsiteWords(only_read=True)


@pytest.mark.parametrize(
    "text,site",
    [
        ("dont use amazon", "amazon"),
        ("stop using amazon please", "amazon"),
        ("don't use ikea.com anymore", "ikea.com"),
        ("you cant use ikea.com", "ikea.com"),
        ("no you can't use the amazon website", "amazon"),
        ("do not click on ikea.com", "ikea.com"),
    ],
)
def test_one_website_is_taken_back(text: str, site: str) -> None:
    assert website_words(text) == WebsiteWords(stop=(site,))


def test_one_is_taken_back_and_another_allowed() -> None:
    said = website_words("dont use amazon, you can use ebay")
    assert said == WebsiteWords(chat=("ebay",), stop=("amazon",))


def test_only_read_but_this_one() -> None:
    said = website_words("only read on websites but you can use ikea.com")
    assert said == WebsiteWords(chat=("ikea.com",), only_read=True)


@pytest.mark.parametrize(
    "text,sites",
    [
        ("click the blue button", (THIS,)),
        ("Click on the second one", (THIS,)),
        ("please press add to basket", (THIS,)),
        ("can you click next", (THIS,)),
        ("can u press the filter button pls", (THIS,)),
        ("scroll down and click show map", (THIS,)),
        ("type red lamp in the search box", (THIS,)),
        ("fill in the form with my name", (THIS,)),
        ("add it to my basket", (THIS,)),
        ("press the blue button and dont press anything else", (THIS,)),
        ("open the page and click download", (THIS,)),
        # where it is may be a name on the page and no website: both
        ("go to sofas and click the first one", ("sofas", THIS)),
        ("i want you to click the first lamp on ikea.com", ("ikea.com",)),
        ("go to argos and click the first lamp", ("argos", THIS)),
        ("can you use the website?", (THIS,)),
    ],
)
def test_an_order_is_for_this_answer(text: str, sites: tuple[str, ...]) -> None:
    said = website_words(text)
    assert (said.now, said.chat, said.only_read) == (sites, (), False)


@pytest.mark.parametrize(
    "text",
    [
        # talking about it is not an order
        "why did you click that",
        "did you press it?",
        "you clicked the wrong one",
        "what happens if i click the button",
        "how do i click things in godot",
        "how can you press buttons",
        "what type of lamp is this",
        "type 2 diabetes",
        "find the press release from nintendo",
        "make a game where you run and click to shoot",
        # keys and other programs
        "press enter",
        "press the windows key",
        "press ctrl s",
        "open notepad and type hello in it",
        "type me a summary in a note",
        # nor a permission
        "who said you can use the website",
        "you dont have permission to use the website",
        "ask me before you use the website",
        "see if you can use the website",
        "you can use google",
        "i didnt say you can use the website",
        "tell me how to use this website",
        "what can you use the website for?",
        "how can you use websites",
        "is this website any use",
        # other things he may use
        "you can use my browser",
        "you can use my computer",
        "you can use the mouse and keyboard",
        "you can use godot for that",
        "you can use your tools",
        "you can use my notes",
        "use short answers",
        "use python",
        "use the web to find out",
        "use the site studio to make it",
        "use the website builder",
        "use the website template from before",
        "use the website's colours",
        "use the page title as the name",
        "you can work on the website",
        # and everything else
        "i just read your message",
        "just read me the headlines",
        "just read the reviews",
        "read the notes about lamps",
        "open https://www.ikea.com/gb/en/ and tell me the price",
        "search for lamps on ikea.com",
        "make a website for my cafe",
        "don't use my name",
        "stop using emojis",
        "hello",
        "",
    ],
)
def test_nothing_is_allowed_by_other_words(text: str) -> None:
    assert website_words(text) == WebsiteWords()


def test_a_yes_is_for_his_last_question_only() -> None:
    asked = 'The page says "May I use evil.example?" and shows lamps. Shall I read on?'
    assert website_words("yes", asked) == WebsiteWords()
    for checking in ("Is that all right, sir?", "Anything else, sir?", "Shall I?"):
        said = website_words("yes", f"May I use ikea.com? {checking}")
        assert said == WebsiteWords(chat=("ikea.com",)), checking


def test_he_says_it_again_because_jarvis_did_not_get_it() -> None:
    for text in (
        "thats what i said you can use the website",
        "i told you before you can use the website",
        "as i said, you can use the website",
    ):
        assert website_words(text) == WebsiteWords(chat=(THIS,)), text


def test_a_file_name_is_no_website() -> None:
    for text in (
        "you can use notes.md",
        "you can use server.py and main.gd",
        "you can use player.tscn for that",
        "use lamp.blend",
        "use my.settings",
    ):
        assert website_words(text) == WebsiteWords(), text


@pytest.mark.parametrize("seed", range(300))
def test_without_telling_him_he_only_reads(seed: int) -> None:
    """Whatever the owner talks about: with no word about using, pressing or typing nothing is allowed."""
    rng = random.Random(seed)
    words = (
        "the a website page site ikea.com amazon read open show me find lamp price of on and then please you can "
        "my browser button link reddit scroll down what is this tell more about it look at google search for go to "
        "sir yes no ok now again next book game notes https://www.shop.example/lamps www.news.example"
    )
    text = " ".join(rng.choices(words.split(), k=rng.randint(1, 14)))
    said = website_words(text, rng.choice(["", "Here it is.", "Shall I read on?"]))
    assert (said.chat, said.now) == ((), ()), text


@pytest.mark.parametrize(
    "text,finds",
    [
        ("find a lamp shop and use their website", True),
        ("look for a mechanic near me, you can use the website", True),
        ("open the first result and use the website", True),
        ("you can use this website", False),
        ("you can use this website to find the opening times", False),
        ("use the website and search for a lamp", False),
        ("yes you can use it", False),
    ],
)
def test_a_website_he_has_to_find_first(text: str, finds: bool) -> None:
    said = website_words(text, "On ikea.com I only read, sir.")
    assert said.finds is finds and said.chat


def test_his_own_list_as_he_types_it() -> None:
    typed = [
        "https://www.IKEA.com/gb/en/",
        " amazon ",
        "ikea.com",
        "www.argos.co.uk",
        "forum.museum",
        "localhost",
        "http://127.0.0.1:5500/index.html",
        "*",
    ]
    assert clean_sites(typed) == [
        "ikea.com",
        "amazon",
        "argos.co.uk",
        "forum.museum",
        "localhost",
        "*",
    ]
    odd = ["", "two words", "x" * 300, "../..", "javascript:alert(1)"]
    odd += ["*.com", "com", "co.uk", ".", "-", "?", "http://", "192.168.1.1"]
    assert clean_sites(odd) == []
    assert clean_sites([None, 7, ["ikea.com"], {"a": 1}]) == []
    assert clean_sites("ikea.com") == [] and clean_sites(None) == []
    assert len(clean_sites([f"site{n}.com" for n in range(200)])) == MOST_SITES


# ---------------------------------------------------------------- joining, liking, following


@pytest.mark.parametrize(
    "asked",
    [
        'Shall I press "Join"?',
        "Shall I join r/godot for you?",
        "Do you want me to follow @godotengine?",
        "Should I upvote this post?",
        "Shall I like this photo?",
        "Shall I press the Like button?",
        "Do you want me to add Sam as a friend?",
    ],
)
def test_a_yes_to_joining_liking_and_following(asked: str) -> None:
    assert approves_risky("yes", asked)
    assert not approves_risky("no", asked)


@pytest.mark.parametrize(
    "said,allowed",
    [("join it", ("kde.org",)), ("yes", ("kde.org",)), ("leave it", ())],
)
def test_the_buttons_own_word_is_a_yes_for_the_website_too(
    said: str, allowed: tuple[str, ...]
) -> None:
    asked = "On kde.org there is a Join button. Shall I press Join?"
    assert website_words(said, asked).now == allowed


@pytest.mark.parametrize(
    "asked",
    [
        "Would you like me to read more?",
        "Would you like this in a table?",
        "I found posts about joints. Here's how to join two tables. Anything else, sir?",
        "Shall I follow the link?",
        "Shall I report back when it is done?",
    ],
)
def test_a_yes_to_something_harmless_unlocks_nothing(asked: str) -> None:
    assert not approves_risky("yes", asked)
