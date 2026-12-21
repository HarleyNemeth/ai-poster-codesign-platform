"""Browser E2E run against a base URL: the FYP manual test cases (Appendix A), mapped onto the
co-design flow, plus document settings, exports and persistence.
Usage: python run_e2e.py <base_url> <out_dir> [stub|live]
  stub: the server's LLM is tests/e2e/fake_llm.py (deterministic). live: a real model.
"""
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/")
OUT = Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
MODE = sys.argv[3] if len(sys.argv) > 3 else "stub"
LIVE = MODE == "live"
results = []


def record(tc, name, ok, note=""):
    results.append({"tc": tc, "name": name, "result": "PASS" if ok else "FAIL", "note": note})
    print(f"[{'PASS' if ok else 'FAIL'}] {tc} {name} {('- ' + note) if note else ''}", flush=True)


def assistant_msgs(page):
    return page.locator(".msg--assistant").all_inner_texts()


def send(page, text, timeout=90000):
    if LIVE:
        time.sleep(4.5)  # stay under the production per-client limit (15 requests/minute)
    before = page.locator(".msg--assistant").count()
    page.fill("#msgInput", text)
    page.press("#msgInput", "Enter")
    page.wait_for_function(
        "n => document.querySelectorAll('.msg--assistant').length > n && !document.querySelector('#btnSend').disabled",
        arg=before, timeout=timeout)
    time.sleep(0.8)  # let the iframe render
    return " ".join(assistant_msgs(page)[before:])


def frame(page):
    return page.frame(url=lambda u: u.endswith("/poster.html"))


def poster_state(page):
    return frame(page).evaluate("""() => {
      const p = document.getElementById('poster'), t = document.getElementById('title'), cta = document.getElementById('cta');
      const cs = getComputedStyle(p), ts = getComputedStyle(t);
      return {
        cls: [...p.classList].filter(c => c.startsWith('template--')),
        title: t.textContent, titleSize: parseFloat(ts.fontSize), bg: cs.backgroundColor,
        date: document.getElementById('metaDate').textContent, time: document.getElementById('metaTime').textContent,
        loc: document.getElementById('metaLocation').textContent, desc: document.getElementById('desc').textContent,
        ctaVisible: getComputedStyle(cta).display !== 'none', ctaHref: cta.getAttribute('href'),
        ctaText: document.getElementById('ctaText').textContent,
        w: p.offsetWidth, h: p.offsetHeight,
      };
    }""")


def fresh(browser, **ctx):
    context = browser.new_context(accept_downloads=True, **ctx)
    page = context.new_page()
    errors = []
    page.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    t0 = time.time()
    page.goto(BASE + "/", timeout=120000)
    page.wait_for_function("!document.querySelector('#btnSend').disabled", timeout=120000)
    return context, page, errors, time.time() - t0


def shot(page, name):
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)


S = {  # messages per mode: the stub understands "key: value", the live model understands plain English
    "describe": "A beginners' coding workshop at the library",
    "title": "Title: Intro to Python" if not LIVE else "It's called Intro to Python",
    "rest": ("Date: 2027-03-14; Time: 18:00; Location: Nottingham Central Library; "
             "Description: A friendly first coding session for complete beginners") if not LIVE else
            "It's on 14 March 2027 at 6pm at Nottingham Central Library. A friendly first coding session for complete beginners.",
    "cta": "URL: https://example.com/tickets; CTA: Get tickets" if not LIVE else
           "Add a Get tickets button linking to https://example.com/tickets",
    "navy": "use a navy background with white text",
    "gov": "Birmingham City Council notice: bin collection days change from Monday 4 January 2027 at all Moseley addresses",
}

with sync_playwright() as p:
    browser = p.chromium.launch()

    # ---------- main co-design session ----------
    ctx, page, errors, load = fresh(browser, viewport={"width": 1366, "height": 900})
    greet = assistant_msgs(page)
    chips = page.locator(".chip").count()
    record("--", "Page loads, greets and offers examples", bool(greet) and chips >= 2, f"{load:.1f}s, {chips} chips")

    r = send(page, S["describe"])
    st = poster_state(page)
    record("TC-01", "Design suggested from a description", "started" in r and st["cls"] != [], f"{st['cls']} reply={r[:90]!r}")

    r = send(page, S["title"])
    record("TC-03", "Asks for missing information by name", "Still needed" in r, repr(r[:120]))

    r = send(page, S["rest"])
    st = poster_state(page)
    ok = st["title"] == "Intro to Python" and "14 March 2027" in st["date"] and st["time"] == "6pm" and "Nottingham" in st["loc"]
    record("TC-06", "Full poster rendered with formatted date/time", ok, json.dumps({k: st[k] for k in ("title", "date", "time", "loc")}))
    record("--", "Capitalisation preserved", st["title"] == "Intro to Python" and "Nottingham Central Library" in st["loc"])

    r = send(page, "asdfgh qwerty")
    record("TC-07", "Nonsense input handled honestly", "didn't catch" in r and poster_state(page)["title"] == "Intro to Python", repr(r[:90]))

    before = poster_state(page)["titleSize"]
    r = send(page, "make the title bigger")
    after = poster_state(page)["titleSize"]
    record("TC-16", "Refine: title resized", after > before, f"{before:.0f}px -> {after:.0f}px; {r[:60]!r}")

    r = send(page, "switch to the dark design")
    st = poster_state(page)
    record("TC-08", "Refine: template changed", "template--dark" in st["cls"], f"{st['cls']}; {r[:60]!r}")
    shot(page, "s1_dark")

    before = poster_state(page)["bg"]
    r = send(page, S["navy"])
    after = poster_state(page)["bg"]
    record("TC-09", "Refine: colours changed", after != before, f"{before} -> {after}; {r[:60]!r}")

    r = send(page, S["cta"])
    st = poster_state(page)
    record("TC-10", "Button rendered with link", st["ctaVisible"] and "example.com/tickets" in (st["ctaHref"] or ""),
           f"href={st['ctaHref']} text={st['ctaText']!r}")

    r = send(page, "what designs are there?")
    record("--", "Questions are answered without changing the poster", len(r) > 20 and poster_state(page)["title"] == "Intro to Python", repr(r[:80]))

    r = send(page, "remove the button")
    record("TC-11", "Button can be removed", not poster_state(page)["ctaVisible"], repr(r[:80]))
    shot(page, "s1_poster")

    with page.expect_download(timeout=60000) as dl:
        page.click("#btnDownload")
    path = dl.value.path()
    data = Path(path).read_bytes()
    record("TC-04", "PNG export downloads", data[:4] == b"\x89PNG" and len(data) > 50000, f"{len(data)} bytes, note={page.inner_text('#exportNote')!r}")

    with page.expect_download(timeout=90000) as dl:
        page.click("#btnPdf")
    data = Path(dl.value.path()).read_bytes()
    record("--", "Print PDF downloads (bleed + crop marks)", data[:5] == b"%PDF-" and len(data) > 50000,
           f"{len(data)} bytes, {dl.value.suggested_filename}")

    before = poster_state(page)
    page.select_option("#fmtSelect", "A5")
    page.select_option("#orientSelect", "landscape")
    time.sleep(1.0)
    after = poster_state(page)
    record("--", "Document settings change the page (A5 landscape)", after["w"] > after["h"] and after["h"] < before["h"] * 0.6,
           f"{before['w']}x{before['h']} -> {after['w']}x{after['h']}")
    shot(page, "s1_a5_landscape")

    page.reload()
    page.wait_for_function("!document.querySelector('#btnSend').disabled", timeout=120000)
    time.sleep(1.5)
    st = poster_state(page)
    record("--", "Poster and settings persist across reloads", st["title"] == "Intro to Python" and st["w"] > st["h"]
           and page.input_value("#fmtSelect") == "A5", f"title={st['title']!r} {st['w']}x{st['h']}")

    page.click("#btnNew")
    time.sleep(1.0)
    record("--", "New poster resets", poster_state(page)["title"] == "Your event")
    page.select_option("#fmtSelect", "A4"); page.select_option("#orientSelect", "portrait")
    record("--", "No JS errors in session", not errors, "; ".join(errors)[:200])
    ctx.close()

    # ---------- TC-02 public-sector notice ----------
    ctx, page, errors, _ = fresh(browser, viewport={"width": 1366, "height": 900})
    send(page, S["gov"])
    st = poster_state(page)
    record("TC-02", "Public-sector notice gets the Public notice design", "template--government" in st["cls"], str(st["cls"]))
    shot(page, "s2_government")
    ctx.close()

    # ---------- TC-13 input locked while waiting ----------
    # Observe the controls at the moment /chat is in flight. (Checking after page.press raced the stub model,
    # which can answer within milliseconds on a fast CI runner, so the lock was already released.)
    ctx, page, errors, _ = fresh(browser)
    page.evaluate("""() => {
      const real = window.fetch;
      window.__lock = null;
      window.fetch = async (url, opts) => {
        if (String(url).includes('/chat')) {
          window.__lock = { send: document.querySelector('#btnSend').disabled, input: document.querySelector('#msgInput').disabled };
          await new Promise(r => setTimeout(r, 800));
          window.__lock.stillLocked = document.querySelector('#btnSend').disabled;
        }
        return real(url, opts);
      };
    }""")
    page.fill("#msgInput", S["describe"]); page.press("#msgInput", "Enter")
    page.wait_for_function("window.__lock && 'stillLocked' in window.__lock", timeout=30000)
    page.wait_for_function("!document.querySelector('#btnSend').disabled", timeout=90000)
    lock = page.evaluate("window.__lock")
    unlocked = not page.is_disabled("#msgInput")
    record("TC-13", "Input locked while waiting", lock["send"] and lock["input"] and lock["stillLocked"] and unlocked,
           f"{lock}, unlocked after reply={unlocked}")
    ctx.close()

    # ---------- TC-19 mobile ----------
    if LIVE:
        time.sleep(4.5)
    ctx, page, errors, _ = fresh(browser, viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    send(page, S["describe"])
    overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
    record("TC-19", "Mobile: no horizontal overflow", not overflow)
    shot(page, "s4_mobile")
    ctx.close()
    browser.close()

(OUT / f"results_{MODE}.json").write_text(json.dumps(results, indent=2))
passed = sum(r["result"] == "PASS" for r in results)
print(f"\n{passed}/{len(results)} passed")
if MODE == "stub" and passed < len(results):
    sys.exit(1)  # the stub is deterministic, so any failure is a regression (CI gate)
