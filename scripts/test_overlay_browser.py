"""Headless-browser validation of overlay.html + assets (plan 4.3 acceptance:
zero black frames, correct state switching, alpha compositing over a colored bg)."""
import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

BASE = "/home/z/my-project/download/Jini-Assistant"
RED = (207, 57, 43)  # rgb(207,57,43)

errors = []
ok = True

with sync_playwright() as p:
    browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
    page = browser.new_page(viewport={"width": 470, "height": 620})
    page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}")
            if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

    page.goto(f"file://{BASE}/overlay.html")
    page.wait_for_timeout(2200)  # metadata + prewarm

    # 1. bridge + layers + prewarm
    state = page.evaluate("window.jini.state")
    ready = page.evaluate("window.jini.ready()")
    ghost = page.evaluate("window.jini.ghost()")
    layers = page.evaluate("Object.keys(window.jini.layers)")
    print(f"boot: state={state} ghost={ghost} layers={layers}")
    print(f"prewarm ready flags: {ready}")
    if page.evaluate("window.jini.layers.summon.videoWidth") == 0:
        print("FAIL: video metadata not loaded"); ok = False

    # 2. summon over red background: transparency composites, no black frames
    page.evaluate("document.body.style.background='#cf392b'")
    page.evaluate("window.jini.setState('summon')")
    page.wait_for_timeout(700)
    png = page.screenshot()
    im = np.asarray(Image.open(__import__("io").BytesIO(png)).convert("RGB"))
    corners = [im[4, 4], im[4, -5], im[-5, 4], im[-5, -5]]
    center = im[im.shape[0] // 3: 2 * im.shape[0] // 3, im.shape[1] // 3: 2 * im.shape[1] // 3]
    corner_ok = all(abs(int(c[0]) - RED[0]) < 26 and abs(int(c[1]) - RED[1]) < 26
                    and abs(int(c[2]) - RED[2]) < 26 for c in corners)
    black = float((im.sum(axis=2) < 12).mean())
    print(f"summon: corners={[tuple(int(x) for x in c) for c in corners]} "
          f"center_mean={tuple(int(x) for x in center.reshape(-1,3).mean(0))} black_frac={black:.4f}")
    if not corner_ok:
        print("FAIL: corners should show the page background (transparency)"); ok = False
    if black > 0.01:
        print("FAIL: black frames visible"); ok = False

    # 3. summon one-shot -> auto idle (16x speed)
    page.evaluate("window.jini.layers.summon.playbackRate = 16")
    page.wait_for_timeout(1200)
    state = page.evaluate("window.jini.state")
    print(f"after summon ended: state={state} (expect idle)")
    if state != "idle":
        print("FAIL: summon did not chain to idle"); ok = False

    # 4. rapid switching stress: zero errors, state follows
    for s in ["listening", "thinking", "talking", "listening", "thinking", "talking", "idle"]:
        page.evaluate(f"window.jini.setState('{s}')")
        page.wait_for_timeout(120)
    page.wait_for_timeout(450)   # let the 250 ms crossfade finish
    cur = page.evaluate("window.jini.state")
    op = page.evaluate("parseFloat(getComputedStyle(window.jini.layers.idle).opacity)")
    print(f"stress: state={cur} idle_layer_opacity={op}")
    if cur != "idle" or op < 0.9:
        print("FAIL: state machine lost after stress"); ok = False

    # 5. subtitle bubble
    page.evaluate("window.jini.setState('talking', 'আমার আকা, আমি হাজির!')")
    page.wait_for_timeout(300)
    bubble = page.evaluate("document.getElementById('bubble').textContent")
    shown = page.evaluate("document.getElementById('bubble').classList.contains('show')")
    print(f"bubble: shown={shown} text={bubble!r}")
    if not shown or "আকা" not in bubble:
        print("FAIL: bubble did not show Bengali text"); ok = False

    # 6. dismiss -> ghost
    page.evaluate("window.jini.setState('dismiss')")
    page.evaluate("window.jini.layers.dismiss.playbackRate = 16")
    page.wait_for_timeout(1500)
    ghost = page.evaluate("window.jini.ghost()")
    print(f"after dismiss ended: ghost={ghost} (expect True)")
    if not ghost:
        print("FAIL: dismiss did not ghost the overlay"); ok = False

    # 7. test_page.html
    page.goto(f"file://{BASE}/test_page.html")
    page.wait_for_timeout(1200)
    ok_page = True
    for s in ["summon", "talking", "thinking", "idle"]:
        page.click(f"button[data-s='{s}']")
        page.wait_for_timeout(120)
        on = page.evaluate(f"document.getElementById('{s}').classList.contains('on')")
        if not on:
            print(f"FAIL: test_page {s} did not activate"); ok_page = False
    print("test_page: all state buttons activate:", ok_page)
    ok = ok and ok_page

    browser.close()

print("\nconsole/errors captured:", errors if errors else "none")
print("VERDICT:", "PASS" if ok and not errors else "FAIL")
