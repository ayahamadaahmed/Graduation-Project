"""Final-phase responsive and accessibility QA (developer check; Chromium via Playwright).

Real UI only: the setup books an online visit through the wizard and has the front desk confirm it, so the new
preparation screens have real data. No localStorage writes except clearing it once at the start.
For each language (EN, AR) and width (1440 · 1280 · 1024 · 768 · 390 · 375 · 360) every screen is checked for:
  - page-level horizontal overflow and elements pushed outside the viewport (outside scroll containers);
  - on phone widths, action buttons covered by the bottom tab bar or other fixed chrome after scrolling them into view.
Extra checks: payment-simulation dialog focus (moves in, Escape closes, focus returns), visible keyboard focus on the
prepare page, WCAG 1.4.12 text spacing, 200 % zoom equivalent (640 × 450) and prefers-reduced-motion.
The demo password is read from the source at run time and never printed.
Usage: python -I visual_qa.py OUTDIR
"""
import os, re, sys, json
from playwright.sync_api import sync_playwright

BASE = os.environ.get('MM_BASE', 'http://localhost:5175')
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, '..', '..', '..', '..', 'frontend', 'medmind-frontend-v4', 'medmind-frontend', 'src', 'data', 'mockAdmin.js')
DEMO_PW = re.search(r"password:\s*'([^']+)'", open(SRC, encoding='utf-8').read()).group(1)
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'visual-qa')
SHOTS = os.path.join(OUT, 'shots'); os.makedirs(SHOTS, exist_ok=True)
WIDTHS = [1440, 1280, 1024, 768, 390, 375, 360]
SHOT_WIDTHS = {1440, 390}
results = []

def ok(c, m, **kw):
    results.append({'ok': bool(c), 'check': m, **kw}); print(('PASS ' if c else 'FAIL ') + m + ('' if c else '  ' + json.dumps(kw)[:300]))

def login(pg, email, admin=False):
    pg.goto(BASE + ('/login?portal=admin' if admin else '/login')); pg.wait_for_load_state('networkidle')
    pg.fill('input[type=email]', email); pg.fill('input[autocomplete="current-password"]', DEMO_PW)
    pg.click('button[type=submit]'); pg.wait_for_timeout(500)

def sign_out(pg):
    pg.set_viewport_size({'width': 1280, 'height': 900}); pg.wait_for_timeout(150)
    # close any open dialog / panel first (a screen may have been opened with a dialog showing)
    pg.keyboard.press('Escape'); pg.goto(BASE + '/' + pg.url.replace(BASE, '').strip('/').split('/')[0].split('?')[0]); pg.wait_for_timeout(300)
    pg.locator('.sb-user').click(); pg.wait_for_timeout(150)
    pg.get_by_role('menu').locator('button').filter(has_text=re.compile('Sign out|تسجيل الخروج')).click()
    pg.wait_for_url('**/login', timeout=8000)

def set_lang(pg, lang):
    pg.goto(BASE + '/login'); pg.wait_for_load_state('networkidle')
    cur = pg.evaluate("() => document.documentElement.lang || 'en'")
    if not cur.startswith(lang):
        pg.locator(f'button.linkbtn[lang="{lang}"]').first.click(); pg.wait_for_timeout(200)

OVERFLOW = r"""() => {
  const W = window.innerWidth, out = [];
  const doc = document.documentElement.scrollWidth;
  const scrollable = el => { for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      const cs = getComputedStyle(a); if (/(auto|scroll|hidden|clip)/.test(cs.overflowX) && a.scrollWidth > a.clientWidth + 1) return true }
    return false };
  for (const el of document.querySelectorAll('main *, header *, nav *, [role=dialog] *')) {
    const r = el.getBoundingClientRect(); if (r.width < 2 || r.height < 2) continue;
    const cs = getComputedStyle(el); if (cs.visibility === 'hidden' || cs.position === 'fixed') continue;
    if (el.closest('.sr-only,[aria-hidden="true"]')) continue;
    if ((r.right > W + 1 || r.left < -1) && !scrollable(el)) out.push((el.tagName + '.' + (el.className && el.className.baseVal === undefined ? el.className : '')).slice(0, 60) + ' [' + Math.round(r.left) + ',' + Math.round(r.right) + ']');
  }
  return { doc, W, offenders: out.slice(0, 6), count: out.length };
}"""

OBSCURED = r"""() => {
  // When a dialog or sheet is open, only its own controls are reachable by design: check those.
  const overlay = [...document.querySelectorAll('[role=dialog], .sheet')].find(o => o.getBoundingClientRect().height > 0);
  const scope = overlay || document.querySelector('main');
  const out = []; const btns = [...scope.querySelectorAll('button:not([disabled]), a.btn, [role=tab]')].filter(b => {
    const r = b.getBoundingClientRect();
    // content of a closed <details> keeps a layout box in Chromium but is not shown: not a reachable control
    return r.width > 4 && r.height > 4 && !b.closest('[aria-hidden="true"],.sr-only') && !b.closest('details:not([open]) > :not(summary)') }).slice(0, 30);
  for (const b of btns) {
    b.scrollIntoView({ block: 'center', inline: 'nearest' });
    const r = b.getBoundingClientRect(); const x = Math.min(Math.max(r.left + r.width / 2, 1), innerWidth - 1), y = Math.min(Math.max(r.top + r.height / 2, 1), innerHeight - 1);
    const hit = document.elementFromPoint(x, y);
    if (hit && hit !== b && !b.contains(hit) && !hit.contains(b)) out.push((b.innerText || b.getAttribute('aria-label') || b.tagName).trim().slice(0, 40) + ' ← ' + (hit.closest('nav,header,footer,[role=dialog]')?.className || hit.tagName).toString().slice(0, 40));
  }
  window.scrollTo(0, 0); return out;
}"""

def open_bell(pg):
    pg.locator('[data-testid=notification-bell]:visible').first.click(); pg.wait_for_timeout(400)

def check_screen(pg, lang, w, name, url, setup=None):
    pg.goto(BASE + url); pg.wait_for_load_state('networkidle'); pg.wait_for_timeout(350)
    if setup: setup(pg)
    o = pg.evaluate(OVERFLOW)
    ok(o['doc'] <= o['W'] + 1 and o['count'] == 0, f'[{lang} {w}] {name}: no horizontal overflow', doc=o['doc'], W=o['W'], offenders=o['offenders'])
    if w <= 768:
        ob = pg.evaluate(OBSCURED)
        ok(not ob, f'[{lang} {w}] {name}: actions not covered by fixed chrome', covered=ob[:5])
    if w in SHOT_WIDTHS:
        pg.screenshot(path=os.path.join(SHOTS, f'{lang}-{w}-{name}.png'), full_page=(w > 400))

with sync_playwright() as p:
    br = p.chromium.launch()
    c = br.new_context(viewport={'width': 1280, 'height': 900}); pg = c.new_page()
    errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
    cons = []; pg.on('console', lambda m: cons.append(m.text) if m.type == 'error' else None)
    pg.goto(BASE + '/'); pg.evaluate("() => localStorage.clear()"); pg.goto(BASE + '/'); pg.wait_for_load_state('networkidle')

    # ---- setup through the real UI: online visit with Dr. Salma, confirmed by the front desk
    set_lang(pg, 'en'); login(pg, 'marwan@demo.med')
    pg.goto(BASE + '/patient/book?doctor=d1'); pg.wait_for_load_state('networkidle')
    pg.get_by_test_id('step-visit').get_by_role('button', name=re.compile('^Online')).click()
    pg.get_by_role('button', name='Continue to next step').click()
    pg.locator('.tp .tp-slots button:not([disabled])').first.click()
    pg.locator('.tp-bar').get_by_role('button').click()
    pg.get_by_test_id('booking-submit').click(); pg.get_by_test_id('booking-result').wait_for()
    ref = pg.get_by_test_id('booking-ref').inner_text().strip()
    sign_out(pg)
    login(pg, 'rec1@demo.med')
    pg.goto(BASE + f'/reception/requests?view=pending&q={ref}'); pg.wait_for_load_state('networkidle'); pg.wait_for_timeout(300)
    pg.get_by_role('button', name='Confirm request').first.click(); pg.wait_for_timeout(400)
    sign_out(pg)
    ok(bool(ref), 'setup: online booking created and confirmed through the UI', ref=ref)

    SCREENS = {
        'patient': ('marwan@demo.med', [
            ('patient-dash', '/patient'), ('patient-appts', '/patient/appointments'), ('patient-prepare', f'/patient/prepare/{ref}'),
            ('patient-book', '/patient/book?doctor=d1'), ('patient-room', f'/patient/teleconsult/room/{ref}'),
            ('patient-notifs', '/patient', 'bell'), ('patient-assistant', '/patient/assistant')]),
        'reception': ('rec1@demo.med', [('desk-requests', f'/reception/requests?view=confirmed&q={ref}'), ('desk-details', f'/reception/requests?view=confirmed&q={ref}&open={ref}')]),
        'doctor': ('salma@demo.med', [('doctor-dash', '/doctor'), ('doctor-chart', '/doctor/patients/P-1002'), ('doctor-ai-report', '/doctor/ai-reports/REP-AI-801'), ('doctor-analytics', '/doctor/analytics')]),
        'lab': ('lab2@demo.med', [('lab-dash', '/lab'), ('lab-bookings', '/lab/bookings')]),
        'provider': ('padmin@demo.med', [('provider-dash', '/provider'), ('provider-prep-settings', '/provider/preparation'), ('provider-doctors', '/provider/doctors'),
                                          ('provider-appts', '/provider/appointments'), ('provider-analytics', '/provider/analytics')]),
        'admin': ('admin@demo.med', [('admin-dash', '/admin'), ('admin-users', '/admin/users'), ('admin-providers', '/admin/providers'), ('admin-analytics', '/admin/analytics')]),
    }
    for lang in ('en', 'ar'):
        for role, (email, screens) in SCREENS.items():
            set_lang(pg, lang); login(pg, email, admin=(role == 'admin'))
            ok(pg.evaluate("() => document.documentElement.dir") == ('rtl' if lang == 'ar' else 'ltr'), f'[{lang}] {role}: document direction')
            for w in WIDTHS:
                pg.set_viewport_size({'width': w, 'height': 844 if w <= 430 else 900})
                for name, url, *extra in screens:
                    check_screen(pg, lang, w, name, url, open_bell if extra == ['bell'] else None)
            sign_out(pg)

    # ---- accessibility extras on the new prepare page (EN + AR, phone width)
    for lang in ('en', 'ar'):
        set_lang(pg, lang); login(pg, 'marwan@demo.med')
        pg.set_viewport_size({'width': 390, 'height': 844})
        pg.goto(BASE + f'/patient/prepare/{ref}'); pg.wait_for_load_state('networkidle'); pg.wait_for_timeout(300)
        # dialog focus management (keyboard)
        pay = pg.get_by_test_id('prep-pay'); pay.scroll_into_view_if_needed(); pay.focus(); pg.keyboard.press('Enter')
        pg.get_by_test_id('prep-sim').wait_for(); pg.wait_for_timeout(250)
        inside = pg.evaluate("() => !!document.activeElement.closest('[role=dialog]')")
        ok(inside, f'[{lang}] payment simulation: focus moves into the dialog')
        pg.screenshot(path=os.path.join(SHOTS, f'{lang}-390-patient-pay-sheet.png'))
        pg.keyboard.press('Escape'); pg.wait_for_timeout(250)
        ok(pg.get_by_test_id('prep-sim').count() == 0, f'[{lang}] payment simulation: Escape closes the dialog')
        back = pg.evaluate("() => document.activeElement && document.activeElement.getAttribute('data-testid')")
        ok(back == 'prep-pay', f'[{lang}] payment simulation: focus returns to the trigger', active=back)
        # visible keyboard focus
        pg.goto(BASE + f'/patient/prepare/{ref}'); pg.wait_for_timeout(250)
        seen, missing = 0, []
        for _ in range(14):
            pg.keyboard.press('Tab'); pg.wait_for_timeout(40)
            f = pg.evaluate("""() => { const e = document.activeElement; if (!e || e === document.body) return null;
              const cs = getComputedStyle(e); const vis = (cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0) || (cs.boxShadow && cs.boxShadow !== 'none');
              return { vis, what: (e.innerText || e.getAttribute('aria-label') || e.tagName).trim().slice(0, 30) } }""")
            if f: seen += 1; (missing.append(f['what']) if not f['vis'] else None)
        ok(seen > 5 and not missing, f'[{lang}] prepare page: every focused control shows a visible focus indicator', seen=seen, missing=missing)
        # WCAG 1.4.12 text spacing
        pg.add_style_tag(content='* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }')
        pg.wait_for_timeout(200)
        o = pg.evaluate(OVERFLOW)
        ok(o['doc'] <= o['W'] + 1 and o['count'] == 0, f'[{lang}] prepare page: text spacing (1.4.12) causes no overflow', offenders=o['offenders'])
        pg.screenshot(path=os.path.join(SHOTS, f'{lang}-390-patient-prepare-textspacing.png'), full_page=True)
        # 200 % zoom equivalent: 1280 × 900 at 200 % ≈ 640 × 450 CSS px
        pg.set_viewport_size({'width': 640, 'height': 450}); pg.goto(BASE + f'/patient/prepare/{ref}'); pg.wait_for_timeout(300)
        o = pg.evaluate(OVERFLOW)
        ok(o['doc'] <= o['W'] + 1 and o['count'] == 0, f'[{lang}] prepare page: 200 % zoom equivalent has no overflow', offenders=o['offenders'])
        ob = pg.evaluate(OBSCURED)
        ok(not ob, f'[{lang}] prepare page: 200 % zoom equivalent keeps actions reachable', covered=ob[:5])
        sign_out(pg)

    c.close()
    # ---- reduced motion (fresh context with the media feature emulated)
    c2 = br.new_context(viewport={'width': 390, 'height': 844}, reduced_motion='reduce'); pg2 = c2.new_page()
    pg2.goto(BASE + '/'); pg2.wait_for_load_state('networkidle')
    anim = pg2.evaluate("""() => { let moving = 0; for (const el of document.querySelectorAll('body *')) { const cs = getComputedStyle(el);
        const d = s => Math.max(...s.split(',').map(x => parseFloat(x) || 0));
        if (cs.animationName !== 'none' && d(cs.animationDuration) > 0.01 && cs.animationIterationCount === 'infinite') moving++ } return moving }""")
    ok(anim == 0, 'reduced motion: no infinite animations on the home page', running=anim)
    c2.close(); br.close()

    ok(not errs, 'no page errors during the QA run', errors=errs[:5])
    ok(not cons, 'no console errors during the QA run', errors=cons[:5])
    json.dump({'ref': ref, 'results': results}, open(os.path.join(OUT, 'visual_qa.json'), 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
    print(f"=== {sum(r['ok'] for r in results)} passed, {sum(not r['ok'] for r in results)} failed ===")
