# Using the PC and searching
Look, act, check, every step. Surest first: (1) keyboard and address bar (desktop_hotkey "address_bar",
desktop_type, desktop_hotkey "enter"); (2) named controls (desktop_ui_controls, desktop_click_named,
desktop_type_into, desktop_menu); (3) screenshots last: desktop_screenshot, zoom if small, then
desktop_click_box_image with the picture's own pixels. After every click or key, look again and say if it
worked. Failed twice? Change method. Dropdowns: down + enter. Scrolling: page_down. Pop-ups: escape or Close.
Search any engine or site: browser_search(query, site) gives you the results; website_read(url) reads one.
Shops and sites that block robots (Amazon, eBay...): browser_search(query, "amazon"), then desktop_read_page()
reads the results on screen; click a product with desktop_click_named("<its name>"), then read again.
New or tricky app: app_notes(app) first (what worked before); afterwards app_note_add(app, worked|failed|idea, text).
Something the owner taught you by showing you (desktop orb Rec): lesson_list(task), then read its how_to note.
Full guide: skills_read("mouse_and_search"). Never buy, download, install or log in without the owner.
