"""Final phase - Gate 1 baseline: reproduce D-1, D-2 and D-3 on the unmodified Phase 4 source.
Headless Playwright against the running dev server (MM_BASE, default http://localhost:5175).
Signs in only through the real login form. Writes baseline/repro.json and screenshots."""
import json, os, sys, time
from playwright.sync_api import sync_playwright

BASE = os.environ.get('MM_BASE', 'http://localhost:5175')
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'baseline')
os.makedirs(OUT, exist_ok=True)
res = []

def rec(cid, title, expected, actual, defect_reproduced):
    res.append({'id': cid, 'title': title, 'expected_correct_behaviour': expected, 'actual': actual, 'defect_reproduced': defect_reproduced})
    print(('REPRODUCED ' if defect_reproduced else 'NOT REPRODUCED ') + cid + ' - ' + actual)

with sync_playwright() as p:
    br = p.chromium.launch()
    # D-2: a brand-new browser opens a protected patient URL
    c = br.new_context(viewport={'width': 1440, 'height': 900}); pg = c.new_page()
    pg.goto(BASE + '/patient'); pg.wait_for_load_state('networkidle'); pg.wait_for_timeout(800)
    url = pg.url
    stored = pg.evaluate("() => { try { return JSON.parse(localStorage.getItem('medmind-demo-v5')||'{}').user?.email || null } catch(e) { return 'err' } }")
    pg.screenshot(path=os.path.join(OUT, 'D2-fresh-browser-patient-url.png'))
    rec('D-2', 'Fresh browser opens /patient', 'redirect to /login, no session', f'url={url.replace(BASE, "")} storedUser={stored}', '/login' not in url and stored is not None)
    c.close()

    # D-3: wrong password for a known account
    c = br.new_context(viewport={'width': 1440, 'height': 900}); pg = c.new_page()
    pg.goto(BASE + '/login'); pg.wait_for_load_state('networkidle')
    pg.fill('input[type=email]', 'salma@demo.med'); pg.fill('input[autocomplete="current-password"]', 'definitely-wrong')
    pg.click('button[type=submit]'); pg.wait_for_timeout(1200)
    url = pg.url
    pg.screenshot(path=os.path.join(OUT, 'D3-wrong-password.png'))
    rec('D-3', 'Known account + wrong password', 'sign-in refused', f'url after submit={url.replace(BASE, "")}', '/doctor' in url)

    # D-1: demo controls inside the running call close on their own (signed in through the form, via the D-3 path
    # on this unmodified build: any 6+ character password is accepted, which is itself the D-3 defect)
    pg.goto(BASE + '/login'); pg.wait_for_load_state('networkidle')
    pg.fill('input[type=email]', 'marwan@demo.med'); pg.fill('input[autocomplete="current-password"]', 'any-password')
    pg.click('button[type=submit]'); pg.wait_for_url('**/patient', timeout=5000); pg.wait_for_timeout(600)
    pg.goto(BASE + '/patient/teleconsult/room/APT-20472'); pg.wait_for_load_state('networkidle'); pg.wait_for_timeout(600)
    pg.click('button.tc-join'); pg.wait_for_timeout(1200)
    summ = pg.locator('aside.tc-panel details.tc-sim summary')
    summ.click(); pg.wait_for_timeout(200)
    open_now = pg.evaluate("() => document.querySelector('aside.tc-panel details.tc-sim')?.open")
    pg.wait_for_timeout(2500)
    open_later = pg.evaluate("() => document.querySelector('aside.tc-panel details.tc-sim')?.open")
    pg.screenshot(path=os.path.join(OUT, 'D1-demo-controls-after-2.5s.png'))
    rec('D-1', 'In-call demo controls stay open', 'open after 2.5 s of call timer updates', f'open right after click={open_now}, after 2.5 s={open_later}', bool(open_now) and not open_later)
    c.close(); br.close()

json.dump({'base': BASE, 'when': time.strftime('%Y-%m-%d %H:%M:%S'), 'results': res}, open(os.path.join(OUT, 'repro.json'), 'w'), indent=2)
