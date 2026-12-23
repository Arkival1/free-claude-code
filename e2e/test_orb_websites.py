"""The Orb's settings: "Websites he may always use" (docs/superpowers/specs/2026-12-22-websites-only-read-design.md).

The owner: "on webpages he can only read unless I tell him he can use the website".
"""

import pytest
from playwright.sync_api import expect


@pytest.mark.parametrize("width", [1280, 390])
def test_he_types_a_website_and_it_stays(page, admin_base_url, width):
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{admin_base_url}/orb")
    page.locator("#gear").click()
    box, said = (
        page.get_by_label("Websites he may always use"),
        page.locator("#webSitesInfo"),
    )
    box.fill("https://www.ikea.com/gb/en/ ebay.co.uk, Amazon\ntwo words")
    box.blur()
    expect(said).to_have_text("Saved. He may always use: ikea.com, ebay.co.uk, amazon")
    expect(box).to_have_value("ikea.com\nebay.co.uk\namazon")
    # It fits in the panel, and the line about it is right below it.
    inside = box.evaluate(
        """(e) => {
          const panel = document.querySelector('#panel').getBoundingClientRect(), r = e.getBoundingClientRect();
          return r.left >= panel.left && r.right <= panel.right && r.width > 200;
        }"""
    )
    assert inside
    page.locator("#liveView").click()  # another switch leaves the list alone
    page.locator("#liveView").click()
    page.reload()
    page.locator("#gear").click()
    expect(box).to_have_value("ikea.com\nebay.co.uk\namazon")
    box.fill("")
    box.blur()
    expect(said).to_have_text("Saved. No website: he only reads.")


def test_the_list_is_still_there_when_the_page_asks_again(page, admin_base_url):
    """The page asks the server how things are when the settings open and every 15 seconds. It took
    the list from an answer without one: the box went empty, and the next website he typed would
    have replaced all the others."""
    page.goto(f"{admin_base_url}/orb")
    box = page.get_by_label("Websites he may always use")
    page.locator("#gear").click()
    box.fill("ikea.com")
    box.blur()
    said = page.locator("#webSitesInfo")
    expect(said).to_have_text("Saved. He may always use: ikea.com")
    # The gold orb's menu switches Live view off: the page sees that when it asks again.
    page.request.post(f"{admin_base_url}/orb/api/live_view", data={"live_view": False})
    page.locator("#gear").click()
    page.locator("#gear").click()
    expect(page.locator("#liveView")).not_to_be_checked()
    expect(box).to_have_value("ikea.com")


def test_an_older_answer_does_not_undo_what_he_just_changed(page, admin_base_url):
    def answered(method):
        return page.expect_response(
            lambda r: r.url.endswith("/orb/api/web") and r.request.method == method
        )

    with answered("GET"):
        page.goto(f"{admin_base_url}/orb")
    box, switch = (
        page.get_by_label("Websites he may always use"),
        page.locator("#ownerBrowser"),
    )
    older = []
    page.route(
        "**/orb/api/web",
        lambda route: older.append((route, route.fetch())),
        times=1,
    )
    page.locator("#gear").click()
    for _ in range(200):
        if older:
            break
        page.wait_for_timeout(20)
    route, answer = older[0]  # from before his changes, and it comes after them
    box.fill("ikea.com")
    with answered("POST"):
        box.blur()
    with answered("POST"):
        switch.uncheck()
    page.wait_for_timeout(100)
    with answered("GET"):
        route.fulfill(response=answer)
    page.wait_for_timeout(200)
    expect(box).to_have_value("ikea.com")
    expect(switch).not_to_be_checked()
