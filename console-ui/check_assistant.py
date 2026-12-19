"""Offline browser test. Voice recognition, Kubernetes and provider transport are simulated."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright,expect

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from demo_replay import scenario,Observer
from verification_api import app,TOKEN,reports


def route(r):
    url=urlsplit(r.request.url)
    assert url.hostname=="127.0.0.1"
    headers={k:v for k,v in r.request.headers.items() if k in ("authorization","content-type")}
    res=client.request(r.request.method,url.path+("?"+url.query if url.query else ""),
                       headers=headers,content=r.request.post_data)
    r.fulfill(status=res.status_code,headers=dict(res.headers),body=res.content)


def ask(text):
    field=page.get_by_label("Assistant command")
    field.fill(text)
    field.press("Enter")


with tempfile.TemporaryDirectory() as root,sync_playwright() as p:
    os.environ.pop("READBACK_USERS_FILE",None)
    os.environ.pop("READBACK_WEBHOOKS_FILE",None)
    os.environ.update({"READBACK_LIVE_"+k:"demo" for k in ("KUBECTL","CONTEXT","NAMESPACE","KUBECONFIG")})
    os.environ.update(READBACK_AUDIT_PATH=root+"/journal",READBACK_SAVE_INCIDENTS="0")
    items=json.loads(json.dumps(scenario(True)).replace("checkout","readback-ksm"))
    items[0]["metadata"]["name"]="failure-demo-v1-api"
    app.state.observer=Observer(root+"/journal","demo")
    app.state.observer.sample(items,time.time())
    reports.credentials={"openai":("test","demo")}
    client=TestClient(app,base_url="http://127.0.0.1:8767")
    browser=p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
    reply={"choices":[{"finish_reason":"stop","message":{"content":'[{"action":"health"}]'}}]}
    def capture(*a,**k):
        return items,time.time(),time.time()
    with patch("dashboard_assistant.post",return_value=reply) as post,patch("live_evidence.collect",capture),patch("incident_signals.collect",capture),patch("incident_signals.event_page",return_value={"items":[]}):
        for width in [1440,390]:
            post.return_value={"choices":[{"finish_reason":"stop","message":{"content":'{"steps":[{"action":"health"}]}'}}]}
            page=browser.new_page(viewport={"width":width,"height":840})
            page.set_default_timeout(4000)
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.route("**/*",route)
            if width==1440:
                page.add_init_script("""window.spoken=[]
                window.phrases=['Try uh, try to inspect failure. Uh demo or review.', 'one', 'Feeling, uh, like show me the open incidents.', 'Check whether UH investigation failures has occurred.', 'Uh, can you please check the uh, read back KKSMS deployment.', 'Yes.']
                Object.defineProperty(window, 'speechSynthesis', {value:{
                  cancel(){},speak(reply){window.spoken.push(reply.text)}
                }})
                window.SpeechSynthesisUtterance=class {constructor(text){this.text=text}}
                window.SpeechRecognition=class {
                  start(){setTimeout(()=>this.onresult({results:[[{transcript:window.phrases.shift()}]]}),10)}
                  stop(){} abort(){}
                }""")
            else:
                page.add_init_script("window.SpeechRecognition=window.webkitSpeechRecognition=undefined")
            page.goto("http://127.0.0.1:8767/console")
            page.fill("#token",TOKEN)
            page.click("#connect")
            expect(page.locator("#discovery")).to_contain_text("demo ·")
            page.click(".askLaunch")
            if width==1440:
                page.get_by_label("Speak replies").check()
                page.click(".askVoice button")
            else:
                expect(page.locator(".askVoice")).to_contain_text("Voice input unavailable")
                ask("inspect failure demo or review")
            expect(page.get_by_role("button",name="2. Review latest incident")).to_be_visible()
            assert not page.locator("dialog[open]").count()
            post.assert_not_called()
            if width==1440:
                page.click(".askVoice button")
            else:
                page.get_by_role("button",name="1. Inspect pod failure-demo").click()
            expect(page.locator(".answered").last).to_contain_text("CrashLoopBackOff")
            ask("verify the pod is ready")
            expect(page.locator(".answered").last).to_contain_text("contradicted")
            if width==1440:
                spoken=page.evaluate("window.spoken")
                assert "CrashLoopBackOff" in spoken[-2] and "contradicted" in spoken[-1]
                assert TOKEN not in str(spoken)
                page.click(".askVoice button")
            else:
                ask("show me the open incidents")
            expect(page.locator(".answered").last).to_contain_text("1 open incident.")
            expect(page.get_by_label("Filter monitor incidents")).to_have_value("Open")
            post.assert_not_called()
            page.fill("#report","Keep my investigation draft.")
            ask("investigate failures")
            expect(page.locator(".answered").last).to_contain_text("configured shell exit")
            expect(page.locator(".answered").last).to_contain_text("Previous logs")
            expect(page.locator(".answered").last).to_contain_text("Incident #1")
            expect(page.locator("#report")).to_have_value("Keep my investigation draft.")
            ask("find similar incidents")
            expect(page.locator(".answered").last).to_contain_text("No earlier matching trigger")
            post.assert_not_called()
            if width==1440:
                page.click(".askVoice button")
            else:
                ask("Have any failures occurred?")
            expect(page.locator(".answered").last).to_contain_text("History · 1 visible")
            expect(page.get_by_label("Filter monitor incidents")).to_have_value("All")
            post.assert_not_called()
            ask("show metrics")
            expect(page.locator(".answered").last).to_contain_text("1 incident opened")
            ask("review incident one")
            expect(page.locator("dialog")).to_contain_text("Critical at detection")
            page.keyboard.press("Escape")
            ask("delete pod")
            expect(page.locator(".answered").last).to_contain_text("did not run")
            page.select_option(".askControls select","openai")
            if width==1440:
                page.click(".askVoice button")
            else:
                ask("Check the read back KKSMS deployment")
            expect(page.locator(".answered").last).to_contain_text("Did you mean readback-ksm?")
            post.assert_not_called()
            if width==1440:
                page.click(".askVoice button")
            else:
                ask("two")
                expect(page.locator(".answered").last).to_contain_text("No inspection ran")
                page.get_by_role("button",name="1. Check readback-ksm").click()
            expect(page.locator(".answered").last).to_contain_text("Investigating readback-ksm")
            post.assert_not_called()
            ask("which deployments are unhealthy?")
            expect(page.locator(".askChoice")).to_contain_text("One paid request")
            post.assert_not_called()
            page.click(".askChoice .primary")
            expect(page.locator(".askChoice")).to_contain_text("Review proposed actions")
            post.assert_called_once()
            post.reset_mock()
            page.click(".askChoice .primary")
            expect(page.locator(".answered").last).to_contain_text("0 of 1 deployment healthy")
            post.return_value={"choices":[{"finish_reason":"stop","message":{"content":'{"reply":"The monitored deployment was failing."}'}}]}
            ask("What does that mean?")
            expect(page.locator(".askChoice")).to_contain_text("One paid request")
            post.assert_not_called()
            page.click(".askChoice .primary")
            expect(page.locator(".answered").last).to_contain_text("monitored deployment was failing")
            assert "0 of 1 deployment healthy" in str(post.call_args)
            post.reset_mock()
            page.get_by_label("Include last 3").uncheck()
            ask("Any failures?")
            page.get_by_label("Automatically run").check()
            post.return_value={"choices":[{"finish_reason":"stop","message":{"content":'{"steps":[{"action":"past"}]}'}}]}
            page.click(".askChoice .primary")
            expect(page.locator(".answered").last).to_contain_text("History · 1 visible")
            assert "monitored deployment was failing" not in str(post.call_args)
            post.reset_mock()
            assert page.evaluate("document.documentElement.scrollWidth")<=width
            page.click('[aria-label="Minimize assistant"]')
            page.click("#clear")
            page.click(".askLaunch")
            expect(page.locator(".answered")).to_have_count(0)
            assert not errors,errors
            page.close()
    browser.close()
