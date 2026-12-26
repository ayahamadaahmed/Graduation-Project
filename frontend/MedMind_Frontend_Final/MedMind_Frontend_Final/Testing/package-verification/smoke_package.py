"""Browser smoke test of the MedMind delivery package, served from the EXTRACTED delivery copy.

Checks: pages load; fonts, styles, scripts and other resources load (no failed request, no HTTP error); no console
errors or uncaught page errors; authentication (guest redirect, demo-card sign-in, reload, sign-out); patient
booking request; assistant reply; the front desk sees the new request; staff dashboards of every role; Arabic RTL;
phone viewport; production build (preview) incl. a deep link. Interface only: no storage writes, no app calls.
The demo password is never typed by this script (the sign-in page's demo cards fill the form).
Usage: python -I smoke_package.py <dev_base> <preview_base> <out_dir>"""
import json, os, re, sys, time
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

DEV, PREV, OUT = sys.argv[1].rstrip('/'), sys.argv[2].rstrip('/'), os.path.abspath(sys.argv[3])
os.makedirs(os.path.join(OUT, 'screens'), exist_ok=True)
RES, NET = [], {'requests': 0, 'failed': [], 'http_errors': [], 'fonts': {}, 'console_errors': [], 'page_errors': []}


def chk(cid, name, fn):
    t0 = time.time()
    try:
        detail, status = fn(), 'PASS'
    except Exception as e:
        detail, status = f'{type(e).__name__}: {e}'[:400], 'FAIL'
    RES.append({'id': cid, 'check': name, 'status': status, 'detail': detail, 's': round(time.time() - t0, 1)})
    print(status, cid, name, '-', detail, flush=True)


def must(cond, msg):
    if not cond:
        raise AssertionError(msg)


def watch(page, tag):
    def on_resp(r):
        NET['requests'] += 1
        if r.status >= 400:
            NET['http_errors'].append(f'{tag} {r.status} {r.url}')
        if r.url.endswith('.woff2'):
            NET['fonts'][r.url.rsplit('/', 1)[-1].split('?')[0]] = r.status
    page.on('response', on_resp)
    page.on('requestfailed', lambda r: NET['failed'].append(f'{tag} {r.url} {r.failure}'))
    page.on('console', lambda m: m.type == 'error' and NET['console_errors'].append(f'{tag} {m.text[:300]}'))
    page.on('pageerror', lambda e: NET['page_errors'].append(f'{tag} {str(e)[:300]}'))


def settle(pg, ms=5000):
    try:
        pg.wait_for_load_state('networkidle', timeout=ms)
    except Exception:
        pass


def shot(pg, name):
    pg.screenshot(path=os.path.join(OUT, 'screens', name + '.png'))


def sign_in(pg, base, email, home, admin=False):
    pg.goto(base + ('/login?portal=admin' if admin else '/login')); settle(pg)
    card = pg.locator('.demo-acc', has_text=email).first
    if not card.is_visible():
        pg.locator('summary', has_text='Demo accounts').first.click()
    card.click()
    pg.get_by_role('button', name='Sign in', exact=True).click()
    pg.wait_for_url(f'**/{home}', timeout=15000); settle(pg)


def sign_out(pg):
    pg.locator('.sb-user').first.click(); pg.wait_for_timeout(250)
    pg.get_by_role('menu').get_by_role('button', name=re.compile('Sign out|تسجيل الخروج')).click()
    pg.wait_for_url('**/login', timeout=10000); settle(pg)


def style_probe(pg):
    return pg.evaluate("""async () => {
        await document.fonts.ready;
        const loaded = [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family.replace(/["']/g, ''));
        const cs = getComputedStyle(document.body);
        return { loadedFamilies: [...new Set(loaded)], bodyFont: cs.fontFamily, bodyBg: cs.backgroundColor,
                 token: getComputedStyle(document.documentElement).getPropertyValue('--forest-700').trim(),
                 sheets: document.styleSheets.length, dir: document.documentElement.dir || 'ltr',
                 overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth }
    }""")


S = {}
with sync_playwright() as p:
    br = p.chromium.launch()

    # ---------------- development server, desktop ----------------
    ctx = br.new_context(viewport={'width': 1366, 'height': 900})
    pg = ctx.new_page(); watch(pg, 'dev')

    def home():
        pg.goto(DEV + '/'); settle(pg)
        must(pg.locator('h1').first.is_visible(), 'no visible h1 on the homepage')
        st = style_probe(pg)
        must(st['token'], 'design token --forest-700 not defined (global.css not applied)')
        must(any('Alexandria' in f for f in st['loadedFamilies']) or any('Plex' in f for f in st['loadedFamilies']),
             f'self-hosted fonts not loaded: {st["loadedFamilies"]}')
        S['home_style'] = st; shot(pg, '01_home_en')
        return f'title "{pg.title()}"; fonts loaded {st["loadedFamilies"]}; --forest-700 {st["token"]}; {st["sheets"]} style sheets'
    chk('P1', 'Homepage loads with styles and self-hosted fonts', home)

    def guest():
        pg.goto(DEV + '/patient/appointments'); settle(pg)
        must('/login' in pg.url, f'guest not sent to sign-in: {pg.url}')
        return pg.url.replace(DEV, '')
    chk('P2', 'Guest opening a protected page is sent to sign-in', guest)

    def auth():
        # still on the sign-in page the guest was sent to in P2: signing in returns to the requested page
        card = pg.locator('.demo-acc', has_text='marwan@demo.med').first
        if not card.is_visible():
            pg.locator('summary', has_text='Demo accounts').first.click()
        card.click()
        pg.get_by_role('button', name='Sign in', exact=True).click()
        pg.wait_for_url('**/patient/appointments', timeout=15000); settle(pg)
        who = pg.locator('.sb-user').first.inner_text()
        must('Marwan' in who, f'not signed in as Marwan: {who}')
        pg.reload(); settle(pg)
        must('/patient/appointments' in pg.url and 'Marwan' in pg.locator('.sb-user').first.inner_text(), 'session lost on reload')
        shot(pg, '02_patient_after_sign_in')
        return 'demo card filled the form; signed in as Marwan and returned to the requested page /patient/appointments; reload keeps the session'
    chk('P3', 'Patient sign-in with a demo card returns to the requested page; reload keeps the session', auth)

    def booking():
        pg.goto(DEV + '/patient/book?doctor=d1'); settle(pg)
        sv = pg.get_by_test_id('step-visit'); sv.wait_for(timeout=10000)
        sv.locator('button.opt', has_text='In-person').click()
        pg.get_by_role('button', name='Continue to next step').click()
        tp = pg.get_by_test_id('time-picker'); tp.wait_for(timeout=10000)
        chosen = slot_time = None
        for attempt in range(3):
            days = tp.locator('.tp-days button:not([disabled])')
            for i in range(days.count()):
                days.nth(i).click(); pg.wait_for_timeout(300)
                free = tp.locator('.tp-slots button:not([disabled])')
                if free.count():
                    slot_time = free.first.inner_text().strip()
                    free.first.click(); chosen = (days.nth(i).get_attribute('aria-label') or '') + ' ' + slot_time
                    break
            if chosen:
                break
            nxt = tp.get_by_role('button', name='Next week')
            if nxt.count() and nxt.is_enabled():
                nxt.click(); pg.wait_for_timeout(300)
        must(chosen, 'no free slot offered')
        pg.locator('.tp-bar').get_by_role('button').click()
        pg.get_by_test_id('step-review').wait_for(timeout=10000)
        pg.get_by_test_id('booking-submit').click()
        res = pg.get_by_test_id('booking-result'); res.wait_for(timeout=10000)
        ref = pg.get_by_test_id('booking-ref').inner_text().strip()
        must('Not confirmed yet' in res.inner_text(), 'result does not say "Not confirmed yet"')
        S['ref'] = ref; shot(pg, '03_booking_result')
        pg.goto(DEV + '/patient/appointments'); settle(pg)
        pg.get_by_role('tab', name=re.compile('^Requests')).click()
        card = pg.locator('.appt-card[data-status="Pending"]').filter(has_text='Salma').filter(has_text=slot_time)
        card.first.wait_for(timeout=10000)
        must(card.count() >= 1, 'request not listed under Requests')
        shot(pg, '03b_requests_tab')
        return f'request {ref} ({chosen.strip()}) sent as "Not confirmed yet"; listed under My appointments → Requests as Pending'
    chk('P4', 'Patient books an in-person visit (request submitted, listed)', booking)

    def assistant():
        pg.goto(DEV + '/patient/assistant'); settle(pg)
        box = pg.locator('input[aria-label="Message the demo assistant"]')
        n0 = pg.get_by_test_id('msg-ai').count()
        box.fill('When is my next appointment?'); box.press('Enter')
        pg.wait_for_function("n => document.querySelectorAll('[data-testid=msg-ai]').length > n", arg=n0, timeout=12000)
        pg.wait_for_timeout(600)
        reply = pg.get_by_test_id('msg-ai').last.inner_text().strip().replace('\n', ' ')
        must(len(reply) > 10, 'empty assistant reply')
        shot(pg, '04_assistant')
        return f'simulated reply: "{reply[:90]}"'
    chk('P5', 'Assistant answers a question (simulated)', assistant)

    def arabic():
        pg.locator('.sb-user').first.click(); pg.wait_for_timeout(250)
        pg.get_by_role('menu').get_by_role('button', name=re.compile('العربية')).click(); settle(pg)
        st = style_probe(pg)
        must(st['dir'] == 'rtl', f'document direction is {st["dir"]}')
        must(any('Arabic' in f for f in st['loadedFamilies']), f'Arabic font not loaded: {st["loadedFamilies"]}')
        shot(pg, '05_patient_assistant_ar')
        pg.locator('.sb-user').first.click(); pg.wait_for_timeout(250)
        pg.get_by_role('menu').get_by_role('button', name=re.compile('English')).click(); settle(pg)
        return f'dir=rtl, fonts {st["loadedFamilies"]}; switched back to English'
    chk('P6', 'Arabic: right-to-left layout and Arabic font', arabic)

    def logout():
        sign_out(pg)
        pg.goto(DEV + '/patient'); settle(pg)
        must('/login' in pg.url, 'patient page still open after sign-out')
        return 'sign-out returns to /login; /patient then requires sign-in'
    chk('P7', 'Sign-out', logout)

    staff = [('S1', 'Front desk', 'rec1@demo.med', 'reception', False),
             ('S2', 'Doctor', 'salma@demo.med', 'doctor', False),
             ('S3', 'Laboratory', 'lab2@demo.med', 'lab', False),
             ('S4', 'Provider admin', 'padmin@demo.med', 'provider', False),
             ('S5', 'Platform admin', 'admin@demo.med', 'admin', True)]
    for cid, label, email, home_, admin in staff:
        def staff_check(email=email, home_=home_, admin=admin, label=label):
            sign_in(pg, DEV, email, home_, admin=admin)
            main = pg.locator('main'); main.wait_for(timeout=10000)
            h = pg.locator('main h1, main h2').first.inner_text().strip()
            extra = ''
            if home_ == 'reception' and S.get('ref'):
                pg.goto(DEV + '/reception/requests'); settle(pg)
                must(S['ref'] in pg.locator('main').inner_text(), f'{S["ref"]} not visible to the front desk')
                extra = f'; the patient request {S["ref"]} is waiting in Requests'
            shot(pg, f'06_{home_}_dashboard')
            sign_out(pg)
            return f'/{home_} dashboard "{h[:60]}"{extra}'
        chk(cid, f'{label} dashboard', staff_check)
    ctx.close()

    # ---------------- development server, phone ----------------
    mctx = br.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
    mp = mctx.new_page(); watch(mp, 'dev-phone')

    def phone():
        mp.goto(DEV + '/'); settle(mp)
        st = style_probe(mp)
        must(st['overflowX'] <= 1, f'horizontal overflow {st["overflowX"]} px')
        shot(mp, '07_home_phone')
        sign_in(mp, DEV, 'marwan@demo.med', 'patient')
        st2 = style_probe(mp)
        must(st2['overflowX'] <= 1, f'horizontal overflow on patient home {st2["overflowX"]} px')
        shot(mp, '08_patient_home_phone')
        return f'390 x 844: no horizontal overflow on the homepage or the patient home'
    chk('M1', 'Phone viewport (390 px)', phone)
    mctx.close()

    # ---------------- production build (vite preview) ----------------
    pctx = br.new_context(viewport={'width': 1366, 'height': 900})
    pp = pctx.new_page(); watch(pp, 'preview')

    def prod():
        pp.goto(PREV + '/'); settle(pp)
        st = style_probe(pp)
        must(pp.locator('h1').first.is_visible() and st['token'], 'production homepage not rendered with styles')
        must(any('Alexandria' in f or 'Plex' in f for f in st['loadedFamilies']), f'fonts {st["loadedFamilies"]}')
        pp.goto(PREV + '/patient/appointments'); settle(pp)
        must('/login' in pp.url, f'deep link did not reach the app router: {pp.url}')
        sign_in(pp, PREV, 'salma@demo.med', 'doctor')
        shot(pp, '09_preview_doctor')
        return f'production build renders; fonts {st["loadedFamilies"]}; deep link /patient/appointments → sign-in; doctor sign-in works'
    chk('B1', 'Production build (vite preview): render, fonts, deep link, sign-in', prod)
    pctx.close()
    br.close()

ok_res = sum(r['status'] == 'PASS' for r in RES)
clean = not NET['failed'] and not NET['http_errors'] and not NET['console_errors'] and not NET['page_errors']
RES.append({'id': 'N1', 'check': 'No failed requests, HTTP errors, console errors or page errors (whole run)',
            'status': 'PASS' if clean else 'FAIL',
            'detail': f"{NET['requests']} responses; failed {len(NET['failed'])}; HTTP>=400 {len(NET['http_errors'])}; "
                      f"console errors {len(NET['console_errors'])}; page errors {len(NET['page_errors'])}; "
                      f"woff2 fonts served {sorted(NET['fonts'].items())}"})
print(('PASS' if clean else 'FAIL'), 'N1', RES[-1]['detail'], flush=True)
json.dump({'dev': DEV, 'preview': PREV, 'results': RES, 'network': NET, 'state': S},
          open(os.path.join(OUT, 'smoke_results.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
p_ = sum(r['status'] == 'PASS' for r in RES)
print(f'=== {p_} passed, {len(RES) - p_} failed of {len(RES)}')
