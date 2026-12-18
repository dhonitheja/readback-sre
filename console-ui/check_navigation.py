"""Run from repo root with Playwright and Chromium installed. No live API required."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

root = Path(__file__).resolve().parent
html = (root.parent / "verification_console.html").read_text(encoding="utf-8")
for marker, filename in [("styles", "dashboard.css"), ("bundle", "dashboard.js")]:
    html = html.replace(f"/* dashboard {marker} */", (root / filename).read_text(encoding="utf-8"))

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
    for width in (390, 1440):
        page = browser.new_page(viewport={"width":width,"height":800})
        page.route("**/*", lambda r: r.fulfill(body=html, content_type="text/html"))
        page.goto("http://127.0.0.1:8767/console")
        connection = page.locator('nav a[href="#key"]')
        for link in [connection, page.locator(".connectionLink")]:
            page.locator('nav a[href="#pod"]').click()
            link.click()
            expect(connection).to_have_attribute("aria-current","location")
            expect(page.locator("#key")).to_be_focused()
            expect(page.locator("#connect")).to_be_in_viewport()
            page.locator("#report").scroll_into_view_if_needed()
            link.click()
            expect(page.locator("#key")).to_be_focused()
            expect(page.locator("#connect")).to_be_in_viewport()
        page.locator('nav a[href="#overview"]').click()
        expect(page.locator('nav a.active')).to_have_text("Overview")
        page.close()
    browser.close()
