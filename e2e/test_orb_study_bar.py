"""The Orb's study bar, "JARVIS studies on his own" (docs/superpowers/specs/2026-12-18-set-aside-design.md).

Paused in the middle of something it shows Resume and Cancel, and the set-aside list shows Carry on and Delete.
With the longer name and long titles, every button stays inside the panel (the real check found them sticking
out past its edge), and the name itself is never cut short.
"""

import pytest
from playwright.sync_api import expect

LONG = "Godot tilemaps and terrain painting for my platformer game"
PAUSED = {
    "state": "paused",
    "why": "paused by the owner",
    "paused": True,
    "summary": "",
    "journal": [],
    "running": True,
    "settings": {"enabled": True, "study": True, "idle_minutes": 5},
    "current": {
        "run_id": "20261218-1258-coyote-time-in-platforme-d6d8",
        "title": "Coyote time in platformers",
        "workflow": "Learn",
        "stage": "1 of 9: Plan",
        "kind": "study",
    },
    "set_aside": [
        {
            "run_id": "20261218-1300-godot-tilemaps-aaaa",
            "title": LONG,
            "workflow": "Learn",
            "stage": "3 of 9: Notes",
        }
    ],
}


@pytest.mark.parametrize("width", [1280, 900, 390])
def test_the_study_bar_buttons_stay_inside_the_panel(page, admin_base_url, width):
    page.set_viewport_size({"width": width, "height": 720})
    page.route("**/orb/api/autopilot", lambda route: route.fulfill(json=PAUSED))
    page.goto(f"{admin_base_url}/orb")
    expect(page.locator("#pilotState")).to_have_text(
        "JARVIS studies on his own: paused"
    )
    expect(page.locator("#pilotCancel")).to_be_visible()
    expect(page.locator("#asideList")).to_contain_text("Carry on")
    boxes = page.evaluate(
        """() => {
          const panel = document.querySelector('#pilot').getBoundingClientRect();
          return [...document.querySelectorAll('#pilot button')]
            .filter((b) => b.offsetParent !== null)
            .map((b) => {
              const r = b.getBoundingClientRect();
              return { text: b.textContent, inside: r.left >= panel.left && r.right <= panel.right + 0.5 };
            });
        }"""
    )
    assert [b["text"] for b in boxes] == ["Resume", "Cancel", "Carry on", "Delete"]
    assert all(b["inside"] for b in boxes), boxes
    # The whole name stays readable: the buttons move below it rather than cutting it short.
    name = page.locator("#pilotState")
    assert name.evaluate("(e) => e.scrollWidth <= e.clientWidth"), name.evaluate(
        "(e) => [e.scrollWidth, e.clientWidth]"
    )
