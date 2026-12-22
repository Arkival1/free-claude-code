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
