"""From repo root, run python console-ui/check_analytics.py with Playwright installed."""
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from demo_replay import scenario
from verification_console import HTML
from workload_monitor import Observer
from incident_analytics import read


def route(r):
    url = urlsplit(r.request.url)
    if url.path == "/console":
        return r.fulfill(body=HTML,content_type="text/html")
    if url.path == "/v1/monitor":
        return r.fulfill(json=m.view)
    if url.path == "/v1/monitor/analytics":
        name,value = url.query.split("=")
        key = "key" if name=="id" else "days"
        return r.fulfill(json=read(m,**{key:int(value)}))
    if url.path == "/v1/resources":
        return r.fulfill(json=dict(namespace="demo",finished_unix=time.time(),resources=[]))
    if url.path == "/v1/incidents":
        return r.fulfill(json=dict(enabled=False,cases=[]))
    if url.path == "/v1/audit/history":
        return r.fulfill(json=dict(records=[],count=0,state="empty",verdicts={}))
    r.abort()


with tempfile.TemporaryDirectory() as tmp,sync_playwright() as p:
    os.environ.pop("READBACK_WEBHOOKS_FILE",None)
    m = Observer(Path(tmp)/"test.db","demo")
    now = time.time()
    for offset in (0,20,55,60,366,371,376):
        m.sample(scenario(offset<366,count=1 if offset==0 else 5),now-376+offset)
    b = p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
    for width in (1440,1024,390):
        page = b.new_page(viewport=dict(width=width,height=950))
        errors = []
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.route("**/*",route)
        page.goto("http://127.0.0.1:8767/console")
        page.fill("#token","fixture")
        page.click("#connect")
        expect(page.locator(".incidentNumbers")).to_contain_text("6m 16s")
        page.get_by_text("30 days",exact=True).click()
        expect(page.locator(".dailyBars button")).to_have_count(30)
        assert page.evaluate("document.documentElement.scrollWidth")<=width
        assert page.locator(".reviewLink").bounding_box()["x"] < width
        page.click(".reviewLink")
        expect(page.locator("dialog")).to_contain_text("Critical at detection")
        expect(page.locator(".changeLog")).to_contain_text("web · 5 restarts")
        expect(page.locator(".changeLog")).to_contain_text("web · 0 restarts")
        with page.expect_download() as event:
            page.locator("dialog .primary").click()
        report=event.value.path().read_text()
        assert "6m 16s" in report and "0 / 1 available" in report and "1 / 1 available" in report
        assert "1 restart" in report and "1 restarts" not in report and "5 restarts" in report
        assert "unconfirmed" in report and "fixture" not in report
        page.keyboard.press("Escape")
        expect(page.locator("dialog")).to_have_count(0)
        page.select_option(".observer select","Open")
        expect(page.locator(".observer")).to_contain_text("No matching incidents")
        page.click("#clear")
        expect(page.locator(".observer")).to_have_count(0)
        assert not errors,errors
        page.close()
    b.close()
