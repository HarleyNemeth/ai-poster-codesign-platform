"""Browser E2E run of the FYP manual test cases (Appendix A) against a base URL.
Usage: python run_e2e.py <base_url> <out_dir> [stub|live]
"""
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/")
OUT = Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
MODE = sys.argv[3] if len(sys.argv) > 3 else "stub"
results = []


def record(tc, name, ok, note=""):
    results.append({"tc": tc, "name": name, "result": "PASS" if ok else "FAIL", "note": note})
    print(f"[{'PASS' if ok else 'FAIL'}] {tc} {name} {('- ' + note) if note else ''}", flush=True)


def assistant_msgs(page):
    return page.locator(".msg--assistant").all_inner_texts()


def send(page, text, wait_for_reply=True, timeout=60000):
    if MODE == "live":
        time.sleep(4.5)  # stay under the production per-client limit (15 requests/minute)
    before = page.locator(".msg--assistant").count()
    page.fill("#msgInput", text)
    page.press("#msgInput", "Enter")
    if wait_for_reply:
        page.wait_for_function(
            "n => document.querySelectorAll('.msg--assistant').length > n && !document.querySelector('#btnSend').disabled",
            arg=before, timeout=timeout)
        time.sleep(0.6)  # let iframe render
    return assistant_msgs(page)[before:]


def poster(page):
    return page.frame_locator("#posterFrame")


def poster_state(page):
    f = page.frame(url=lambda u: u.endswith("/poster.html"))
    return f.evaluate("""() => {
      const p = document.getElementById('poster');
      const t = document.getElementById('title');
      const cs = getComputedStyle(p), ts = getComputedStyle(t);
      const cta = document.getElementById('cta');
      return {
        cls: [...p.classList].filter(c => c.startsWith('template--')).concat([...document.body.classList]),
        title: t.textContent, titleSize: ts.fontSize, titleColor: ts.color, bg: cs.backgroundColor,
        date: document.getElementById('metaDate').textContent,
        time: document.getElementById('metaTime').textContent,
        loc: document.getElementById('metaLocation').textContent,
        desc: document.getElementById('desc').textContent,
        ctaVisible: getComputedStyle(cta).display !== 'none', ctaHref: cta.getAttribute('href'),
        ctaText: document.getElementById('ctaText').textContent,
        contrastWarn: getComputedStyle(document.getElementById('contrastMsg')).display !== 'none',
      };
    }""")


def fresh(browser, name, **ctx):
    context = browser.new_context(accept_downloads=True, **ctx)
    page = context.new_page()
    errors = []
    page.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    t0 = time.time()
    page.goto(BASE + "/", timeout=120000)
    page.wait_for_function("!document.querySelector('#btnSend').disabled", timeout=120000)
    load = time.time() - t0
    return context, page, errors, load


def shot(page, name):
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)


DETAILS = ("Title: Intro to Python; Description: A friendly first coding session for complete beginners; "
           "Date: 14/03/2027; Time: 6pm; Location: Nottingham Central Library") if MODE == "stub" else \
          ("It's called Intro to Python, a friendly first coding session for complete beginners, "
           "on 14 March 2027 at 6pm at Nottingham Central Library.")

with sync_playwright() as pw:
    browser = pw.chromium.launch()

    # ---- S1: happy path: TC-01, TC-03, TC-06, TC-12, TC-04 ----
    ctx, page, errors, load = fresh(browser, "s1")
    record("--", "Page loads and greets", "Tell me about the poster" in " ".join(assistant_msgs(page)), f"{load:.1f}s to ready")
    r = send(page, "A beginners coding workshop at the library")
    st = poster_state(page)
    record("TC-01", "Template suggestion applied", any("recommend" in m.lower() for m in r) and any(c.startswith("template--") for c in st["cls"]),
           f"reply={r!r} classes={st['cls']}")
    record("--", "Government question asked", any("government" in m.lower() for m in r))
    r = send(page, "no")
    if MODE == "stub":
        r = send(page, "Title: Intro to Python")
    else:
        r = send(page, "It's called Intro to Python")
    record("TC-03", "Asks for missing info", any("missing" in m.lower() for m in r), f"reply={r!r}")
    st = poster_state(page)
    record("--", "Partial details shown live", "Python" in st["title"], f"title={st['title']!r}")
    r = send(page, DETAILS)
    st = poster_state(page)
    full = all(x and x != "—" for x in (st["date"], st["time"], st["loc"], st["desc"])) and "Python" in st["title"]
    record("TC-06", "Full poster rendered", full, json.dumps({k: st[k] for k in ("title", "date", "time", "loc", "desc")}))
    record("--", "Capitalisation preserved", "Intro to Python" in st["title"] and "Nottingham" in st["loc"], f"{st['title']!r} / {st['loc']!r}")
    shot(page, "s1_full_poster")
    try:
        with page.expect_download(timeout=20000) as dl:
            page.click("#btnDownload")
        path = OUT / "s1_poster.png"; dl.value.save_as(path)
        record("TC-04", "PNG export downloads", path.stat().st_size > 10000, f"{path.stat().st_size} bytes")
    except Exception as e:
        record("TC-04", "PNG export downloads", False, str(e)[:200])

    # ---- TC-07 gibberish ----
    r = send(page, "asdkjh qwe zzz ????")
    record("TC-07", "Invalid input handled honestly", not any("updated with your details" in m.lower() for m in r), f"reply={r!r}")

    # ---- TC-16 refine resize ----
    size_before = poster_state(page)["titleSize"]
    r = send(page, "make the title bigger")
    size_after = poster_state(page)["titleSize"]
    record("TC-16", "Refine: resize applied", size_after != size_before, f"{size_before} -> {size_after}; reply={r!r}")

    # ---- TC-08 style change after template chosen ----
    cls_before = poster_state(page)["cls"]
    r = send(page, "change the template to vibrant")
    cls_after = poster_state(page)["cls"]
    record("TC-08", "Refine: template change applied", cls_after != cls_before, f"{cls_before} -> {cls_after}; reply={r!r}")

    # ---- TC-09/17 colour change ----
    bg_before = poster_state(page)["bg"]
    r = send(page, "use a yellow background with yellow text")
    st = poster_state(page)
    record("TC-09", "Refine: colour scheme applied", st["bg"] != bg_before, f"{bg_before} -> {st['bg']}; reply={r!r}")
    record("--", "No JS errors in session", not [e for e in errors if "error" in e], "; ".join(errors)[:300])
    ctx.close()

    # ---- TC-02 government flow ----
    ctx, page, errors, _ = fresh(browser, "s2")
    send(page, "Nottingham City Council consultation on bin collections")
    send(page, "yes")
    st = poster_state(page)
    record("TC-02", "Government template after confirmation", "template--government" in st["cls"], f"{st['cls']}")
    shot(page, "s2_government")
    ctx.close()

    # ---- TC-20 dark mode + contrast ----
    ctx, page, errors, _ = fresh(browser, "s3")
    send(page, "An online gaming tournament livestream")
    send(page, "no")
    send(page, DETAILS.replace("Intro to Python", "Night Raid Cup"))
    st = poster_state(page)
    record("TC-20", "Dark mode template selectable", "template--dark" in st["cls"], f"{st['cls']} bg={st['bg']} title={st['titleColor']}")
    shot(page, "s3_dark")
    ctx.close()

    # ---- TC-10 / TC-11 CTA ----
    ctx, page, errors, _ = fresh(browser, "s4")
    send(page, "A summer music festival in the park")
    send(page, "no")
    cta_msg = DETAILS + ("; URL: https://example.com/tickets; CTA: Get tickets" if MODE == "stub"
                         else " Tickets at https://example.com/tickets, button should say Get tickets.")
    send(page, cta_msg)
    st = poster_state(page)
    record("TC-10", "CTA rendered with link", st["ctaVisible"] and "example.com" in (st["ctaHref"] or ""), f"visible={st['ctaVisible']} href={st['ctaHref']} text={st['ctaText']!r}")
    shot(page, "s4_cta")
    ctx.close()
    ctx, page, errors, _ = fresh(browser, "s5")
    send(page, "A beginners coding workshop at the library"); send(page, "no"); send(page, DETAILS)
    st = poster_state(page)
    record("TC-11", "No CTA when none provided", not st["ctaVisible"], f"visible={st['ctaVisible']}")
    ctx.close()

    # ---- TC-13 rapid input ----
    ctx, page, errors, _ = fresh(browser, "s6")
    page.fill("#msgInput", "A beginners coding workshop"); page.press("#msgInput", "Enter")
    disabled = page.is_disabled("#btnSend")
    page.wait_for_function("!document.querySelector('#btnSend').disabled", timeout=60000)
    record("TC-13", "Input locked while waiting", disabled)
    ctx.close()

    # ---- TC-19 mobile ----
    ctx, page, errors, _ = fresh(browser, "s7", viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    send(page, "A beginners coding workshop at the library"); send(page, "no"); send(page, DETAILS)
    overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
    record("TC-19", "Mobile: no horizontal overflow", not overflow)
    shot(page, "s7_mobile")
    ctx.close()

    browser.close()

(OUT / f"results_{MODE}.json").write_text(json.dumps(results, indent=2))
p = sum(r["result"] == "PASS" for r in results)
print(f"\n{p}/{len(results)} passed")
