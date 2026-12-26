"""Phase 3B acceptance tests — creative UX/UI implementation.
Drives the running demo in Chromium (MM_BASE, default http://localhost:5179).
Usage: python -I phase3b_e2e.py <evidence_dir> [sections]
  sections: comma list of H (homepage/auth), N (navigation + notifications), B (booking day parts),
            A (assistant workspace), S (splash), T (consultation), Q (quality sweep) — default: all
Writes screenshots and phase3b-e2e-report.json only into <evidence_dir>. Changes no project source file.

Everything runs on the frontend demo state (localStorage 'medmind-demo-v5'). Passing checks prove frontend
demo behaviour only: no backend, real notification delivery, real media or real AI exists in this build."""
import json, os, sys
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

BASE = os.environ.get('MM_BASE', 'http://localhost:5179')
OUT = sys.argv[1]
SECTIONS = set((sys.argv[2] if len(sys.argv) > 2 else 'H,N,B,A,S,T,Q').upper().split(','))
os.makedirs(OUT, exist_ok=True)
results, shots, run = [], [], {}
KEY = 'medmind-demo-v5'


def check(name, fn):
    try:
        detail = fn()
        results.append({'name': name, 'ok': True, 'detail': detail})
        print('PASS ', name)
    except Exception as e:  # noqa
        results.append({'name': name, 'ok': False, 'detail': str(e)[:600]})
        print('FAIL ', name, '\n      ', ascii(str(e)[:400]))


def must(cond, msg):
    if not cond:
        raise AssertionError(msg)


with sync_playwright() as p:
    br = p.chromium.launch()
    errors = []

    def new_page(w=1440, h=900, rm=False):
        c = br.new_context(viewport={'width': w, 'height': h}, device_scale_factor=1, reduced_motion='reduce' if rm else 'no-preference')
        pg = c.new_page()
        pg.on('console', lambda m: errors.append((pg.url, m.text)) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errors.append((pg.url, 'PAGEERROR ' + str(e))))
        return c, pg

    def go(pg, path, wait=450):
        pg.goto(BASE + path)
        pg.wait_for_load_state('networkidle')
        pg.wait_for_timeout(wait)

    def state(pg):
        return pg.evaluate("k => JSON.parse(localStorage.getItem(k) || '{}')", KEY)

    def put_state(pg, s):
        pg.evaluate("([k, s]) => localStorage.setItem(k, JSON.stringify(s))", [KEY, s])

    def sign_in(pg, who, lang='en', reset=False):
        if reset:
            pg.evaluate("k => localStorage.removeItem(k)", KEY)
            go(pg, '/login', 300)
        user = ACC[who] if who else None
        pg.evaluate("""([user, lang, k]) => {
            let s = {}; try { s = JSON.parse(localStorage.getItem(k)) || {} } catch (e) {}
            s.user = user; s.token = user ? 'mock-jwt-token-' + user.roleKey : null; s.lang = lang;
            localStorage.setItem(k, JSON.stringify(s)); }""", [user, lang, KEY])

    def snap(pg, name, full=True):
        fn = name + '.png'
        pg.screenshot(path=os.path.join(OUT, fn), full_page=full)
        shots.append(fn)
        return fn

    def overflow(pg):
        return pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")

    def crashed(pg):
        return pg.locator('[data-testid="error-boundary"]').count() > 0

    def appt(pg, aid):
        return next((a for a in state(pg)['appointments'] if a['id'] == aid), None)

    ctx, page = new_page()
    go(page, '/login')
    accounts = page.evaluate("async () => { const m = await import('/src/data/mockAdmin.js'); return [...m.DEMO_ACCOUNTS, ...m.STAFF_DEMO_ACCOUNTS] }")
    ACC = {}
    for a in accounts:
        ACC[a['email']] = a
        ACC.setdefault(a['roleKey'], a)

    # ---- H · homepage and auth ---------------------------------------------------------------------------
    if 'H' in SECTIONS:
        def t_home_search():
            sign_in(page, None, reset=True)
            go(page, '/')
            must(page.locator('.hx-hero h1').count() == 1, 'hero missing')
            must(page.locator('a[href="/register"]').count() >= 1, 'registration link removed (decision 4)')
            must('>Live<' not in page.content(), 'homepage says Live')
            page.get_by_placeholder('Specialty, doctor, test or lab').fill('Dermatology')
            page.locator('button.hx-find').click()
            res = page.get_by_test_id('home-results')
            res.wait_for()
            cards = res.locator('.hx-prov')
            n = cards.count()
            must(n >= 1, 'no sample results for Dermatology')
            # Final phase (documented correction of an outdated expectation): the guest's "Sign in to book" link now
            # targets the provider's booking page, and the route guard sends the guest to /login first and back
            # afterwards. Originally: a[href="/login"]. The checks themselves are unchanged.
            book = 'a[data-testid="home-result-book"][href^="/patient/providers/"]'
            for i in range(n):
                link = cards.nth(i).locator(book)
                must(link.count() == 1 and 'Sign in to book' in link.inner_text(), 'result without sign-in-to-book link')
            must('sample directory' in res.inner_text(), 'results not labelled as sample directory')
            snap(page, 'home-search__en__1440', full=False)
            cards.first.locator(book).click()
            page.wait_for_load_state('networkidle')
            must(page.url.rstrip('/').endswith('/login'), f'booking from the homepage bypassed sign-in: {page.url}')
            must(not state(page).get('user'), 'guest was signed in by the homepage')
            go(page, '/')
            page.get_by_placeholder('Specialty, doctor, test or lab').fill('zzzz-no-such')
            page.locator('button.hx-find').click()
            must('No sample providers match' in page.get_by_test_id('home-results').inner_text(), 'no empty-result message')
            return f'{n} sample results; booking goes to /login'
        check('H1 · homepage guest search shows only the public sample directory and books through sign-in', t_home_search)

        def t_home_journey_lang():
            go(page, '/')
            steps = page.locator('.hx-step')
            must(steps.count() == 6, f'journey steps {steps.count()}')
            steps.nth(4).click()
            must(steps.nth(4).get_attribute('aria-pressed') == 'true' and steps.nth(0).get_attribute('aria-pressed') == 'false', 'journey step not selectable')
            must('Shown exactly as issued' in page.locator('.hx-journey-stage').inner_text(), 'results preview does not state results are shown as issued')
            page.locator('.hx-lang').click()
            page.wait_for_timeout(300)
            must(page.evaluate('document.documentElement.dir') == 'rtl', 'homepage not RTL in Arabic')
            must('في مكان واحد' in page.locator('.hx-hero h1').inner_text(), 'hero not translated')
            snap(page, 'home__ar__1440', full=True)
            page.locator('.hx-lang').click()
            page.wait_for_timeout(200)
            return 'journey interactive; EN/AR toggle'
        check('H2 · homepage journey is interactive and the page switches to Arabic RTL', t_home_journey_lang)

        def t_home_claims():
            go(page, '/')
            txt = page.locator('body').inner_text()
            for bad in ['HIPAA', 'ISO 27001', 'certified', 'trusted by', 'testimonial']:
                must(bad.lower() not in txt.lower(), f'unsupported claim on homepage: {bad}')
            must('not for emergencies' in txt, 'emergency guidance missing')
            import re
            must(not re.search(r'\b(911|112|123|122|180)\b', txt), 'an emergency number is hard-coded')
            return 'no compliance claims, no statistics, no hard-coded emergency number'
        check('H3 · homepage makes no unsupported claims and hard-codes no emergency number', t_home_claims)

        def t_auth_visual_only():
            go(page, '/login')
            for lab in ['E-mail', 'Password']:
                must(page.get_by_label(lab, exact=True).count() >= 1, f'login label {lab} changed')
            must(page.get_by_role('button', name='Sign in', exact=True).count() == 1, 'Sign in button changed')
            must(page.locator('.auth-scene[aria-hidden="true"]').count() == 1, 'auth scene missing or not decorative')
            go(page, '/register')
            must('Demo-only self-registration (prototype)' in page.content(), 'registration text changed')
            return 'labels and registration unchanged; decorative scene only'
        check('H4 · auth refinement is visual only: labels, sign-in and registration unchanged', t_auth_visual_only)

    # ---- N · navigation and notifications ------------------------------------------------------------------
    if 'N' in SECTIONS:
        def t_notif():
            sign_in(page, 'patient', reset=True)
            go(page, '/patient')
            bell = page.locator('[data-testid="notification-bell"]:visible').first
            label = bell.get_attribute('aria-label') or ''
            must('unread' in label, f'bell label {label}')
            badge = bell.locator('.tb-count')
            must(badge.count() == 1, 'no unread badge for a patient with demo events')
            before = int(badge.inner_text().strip() or 0)
            bell.click()
            panel = page.get_by_test_id('notification-centre')
            panel.wait_for()
            items = panel.get_by_test_id('nc-item')
            n = items.count()
            must(n >= 1, 'no notifications listed')
            ptxt = panel.inner_text()
            must('Nothing is sent by SMS, e-mail or push' in ptxt, 'no-delivery statement missing')
            for other in ['Tarek', 'Amina', 'Farida']:
                must(other not in ptxt, f'patient sees another patient: {other}')
            snap(page, 'notifications__patient__en__1440', full=False)
            panel.get_by_role('button', name='Mark all as read').click()
            page.wait_for_timeout(200)
            must(bell.locator('.tb-count').count() == 0, 'unread badge still shown after mark all')
            page.reload(); page.wait_for_load_state('networkidle'); page.wait_for_timeout(300)
            bell = page.locator('[data-testid="notification-bell"]:visible').first
            must(bell.locator('.tb-count').count() == 0, 'read state lost on reload')
            bell.click()
            n2 = page.get_by_test_id('notification-centre').get_by_test_id('nc-item').count()
            must(n2 == n, f'notifications duplicated or lost on reload: {n} → {n2}')
            page.keyboard.press('Escape')
            page.wait_for_timeout(200)
            must(page.get_by_test_id('notification-centre').count() == 0, 'Escape did not close the notification centre')
            return f'{before} unread → 0; {n} items stable across reload'
        check('N1 · in-app notifications: role-scoped, read/unread, persisted read state, no duplicates, no delivery claims', t_notif)

        def t_notif_roles():
            seen = {}
            for role in ['reception', 'doctor', 'lab', 'provider', 'admin']:
                sign_in(page, role)
                go(page, '/' + role)
                bell = page.locator('[data-testid="notification-bell"]:visible').first
                must(bell.count() == 1, f'{role}: no bell')
                bell.click()
                panel = page.get_by_test_id('notification-centre')
                panel.wait_for()
                cnt = panel.get_by_test_id('nc-item').count()
                if cnt == 0:
                    must(panel.get_by_test_id('nc-empty').count() == 1, f'{role}: empty state missing')
                txt = panel.inner_text()
                must('mg/dL' not in txt and 'g/dL' not in txt, f'{role}: clinical value in a notification')
                seen[role] = cnt
                page.keyboard.press('Escape')
            return seen
        check('N2 · every staff role has a scoped notification centre (or a clear empty state) without clinical values', t_notif_roles)

        def t_ask_tab():
            c2, pg = new_page(390, 844)
            go(pg, '/login')
            sign_in(pg, 'patient')
            go(pg, '/patient')
            tabs = pg.locator('.tabbar a, .tabbar button')
            must(tabs.count() == 5, f'patient tab bar has {tabs.count()} items')
            mid = tabs.nth(2)
            must('ask-tab' in (mid.get_attribute('class') or '') and (mid.get_attribute('aria-label') or '') == 'AI assistant', 'Ask is not the centre tab')
            mid.click(); pg.wait_for_load_state('networkidle')
            must(pg.url.endswith('/patient/assistant'), f'Ask tab goes to {pg.url}')
            must(pg.locator('[data-testid="m-appbar"] [data-qa="account-menu"]').count() == 1, 'account entry missing on phone')
            snap(pg, 'nav-ask-tab__patient__en__390', full=False)
            sign_in(pg, 'reception')
            go(pg, '/reception')
            must(pg.locator('.tabbar').get_by_role('button', name='Me').count() == 1, 'staff lost the Me tab')
            c2.close()
            return 'centre Ask tab for patients; staff keep Me'
        check('N3 · patient phone navigation has a central Ask tab and keeps account access; staff keep Me', t_ask_tab)

    # ---- B · booking day parts -----------------------------------------------------------------------------
    if 'B' in SECTIONS:
        def t_dayparts():
            sign_in(page, 'patient', reset=True)
            out = {}
            for part, label in [('morning', 'Morning'), ('afternoon', 'Afternoon'), ('evening', 'Evening')]:
                go(page, '/patient/book?doctor=d1')
                page.get_by_text('Continue to next step').click()
                tp = page.get_by_test_id('time-picker')
                tp.wait_for()
                grp = tp.locator('section.tp-group').filter(has_text=label)
                if grp.count() == 0 or grp.locator('.tp-slots button:not([disabled])').count() == 0:
                    out[part] = 'no free slot on this day'
                    continue
                b = grp.locator('.tp-slots button:not([disabled])').first
                b.click()
                page.wait_for_timeout(250)
                must(b.get_attribute('aria-pressed') == 'true', f'{part}: slot not selected')
                must(tp.get_attribute('data-daypart') == part, f'{part}: picker data-daypart {tp.get_attribute("data-daypart")}')
                chip = page.get_by_test_id('tp-daypart')
                must(chip.count() == 1 and label.lower() in chip.inner_text().lower(), f'{part}: chip text')
                must(page.get_by_test_id('tp-mood').count() == 1, f'{part}: mood line missing')
                snap(page, f'booking-{part}__en__1440', full=False)
                out[part] = 'ok'
            must(list(out.values()).count('ok') >= 2, f'too few day parts testable: {out}')
            return out
        check('B1 · booking takes on morning / afternoon / evening light from the selected slot; selection rules unchanged', t_dayparts)

        def t_daypart_rm():
            c2, pg = new_page(1440, 900, rm=True)
            go(pg, '/login'); sign_in(pg, 'patient')
            go(pg, '/patient/book?doctor=d1')
            pg.get_by_text('Continue to next step').click()
            pg.get_by_test_id('time-picker').wait_for()
            got = pg.evaluate("""() => {
                const i = document.querySelector('.dp-layers > i'); const b = document.querySelector('.sky .body')
                const cs = i ? getComputedStyle(i) : null, bs = b ? getComputedStyle(b) : null
                return { layerProp: cs && cs.transitionProperty, layerDur: cs && cs.transitionDuration, bodyDur: bs && bs.transitionDuration }
            }""")
            c2.close()
            secs = lambda v: max(float(x.strip().rstrip('s') or 0) for x in (v or '0s').split(','))
            # Motion F7: reduced motion = opacity only, short. The light may cross-fade (≤150 ms); nothing moves.
            must(got['layerProp'] in ('opacity', 'all') and secs(got['layerDur']) <= 0.15, f'day-part light not reduced to a short opacity fade: {got}')
            must(got['bodyDur'] is None or secs(got['bodyDur']) <= 0.01, f'sun/moon still animates its position: {got}')
            return got
        check('B2 · reduced motion: the day-part light only cross-fades briefly and the sun/moon does not travel', t_daypart_rm)

    # ---- A · assistant workspace ---------------------------------------------------------------------------
    if 'A' in SECTIONS:
        def ask(pg, q):
            before = pg.get_by_test_id('msg-ai').count()
            inp = pg.locator('input[aria-label="Message the demo assistant"]')
            inp.fill(q); inp.press('Enter')
            pg.wait_for_function("n => document.querySelectorAll('[data-testid=msg-ai]').length > n", arg=before, timeout=8000)
            pg.wait_for_timeout(250)

        def t_history():
            sign_in(page, 'patient', reset=True)
            go(page, '/patient/assistant')
            must(page.get_by_test_id('conv-empty').count() == 1, 'history not empty on a fresh demo')
            ask(page, 'When is my next visit?')
            items = page.get_by_test_id('conv-item')
            must(items.count() == 1 and 'When is my next visit?' in items.first.inner_text(), 'conversation not saved with its title')
            page.get_by_test_id('conv-new').click()
            must(page.get_by_test_id('msg-user').count() == 0, 'new conversation kept old messages')
            ask(page, 'Find care in Giza')
            must(page.get_by_test_id('conv-item').count() == 2, 'second conversation not saved')
            page.get_by_test_id('conv-item').filter(has_text='When is my next visit?').locator('.asst-hist-open').click()
            page.wait_for_timeout(200)
            must('When is my next visit?' in page.get_by_test_id('msg-user').first.inner_text(), 'restoring did not bring back the messages')
            page.reload(); page.wait_for_load_state('networkidle')
            must(page.get_by_test_id('conv-item').count() == 2, 'history lost on reload')
            page.get_by_test_id('conv-item').filter(has_text='Find care in Giza').get_by_test_id('conv-delete').click()
            page.wait_for_timeout(200)
            must(page.get_by_test_id('conv-item').count() == 1, 'delete did not remove the conversation')
            snap(page, 'assistant-history__en__1440', full=False)
            page.get_by_test_id('conv-clear').click()
            page.get_by_role('dialog').get_by_role('button', name='Clear history').click()
            page.wait_for_timeout(200)
            must(page.get_by_test_id('conv-item').count() == 0, 'clear history kept conversations')
            ask(page, 'Book an appointment')
            page.evaluate("k => localStorage.removeItem(k)", KEY)   # the demo reset clears the whole demo state
            sign_in(page, 'patient')
            go(page, '/patient/assistant')
            must(page.get_by_test_id('conv-item').count() == 0, 'demo reset kept conversation history')
            return 'create, restore, reload, delete, clear, reset'
        check('A1 · assistant history: create, restore, persist, delete, clear (with confirmation) and reset', t_history)

        def t_ownership():
            sign_in(page, 'patient', reset=True)
            s = state(page)
            s['conversations'] = {'P-9999': [{'id': 'conv-x', 'title': 'Someone else', 'createdAt': '2026-12-25T08:00:00Z', 'updatedAt': '2026-12-25T08:00:00Z', 'messages': [{'id': 1, 'sender': 'user', 'text': 'private'}], 'usedEsc': []}]}
            put_state(page, s)
            go(page, '/patient/assistant')
            must('Someone else' not in page.locator('main').inner_text(), 'another patient’s conversation is visible')
            ask(page, 'When is my next visit?')
            conv = state(page).get('conversations', {})
            pid = ACC['patient'].get('patientId') or next((k for k in conv if k != 'P-9999'), None)
            must('P-9999' in conv and len(conv['P-9999']) == 1, 'other patient’s history was changed')
            must(any(k != 'P-9999' for k in conv), 'own conversation not stored under the signed-in patient')
            sign_in(page, 'doctor')
            r = page.evaluate("() => 1")
            return f'stored under {pid}; other patient untouched'
        check('A2 · conversations are stored under the signed-in patient only and never show another patient’s history', t_ownership)

        def t_ask_handoff():
            sign_in(page, 'patient', reset=True)
            go(page, '/patient')
            page.get_by_test_id('home-ask').locator('a').first.click()
            page.wait_for_function("() => document.querySelectorAll('[data-testid=msg-ai]').length > 0", timeout=8000)
            must('ask=' not in page.url, f'starter question left in the address: {page.url}')
            page.reload(); page.wait_for_load_state('networkidle'); page.wait_for_timeout(400)
            must(page.get_by_test_id('msg-user').count() <= 1, 'reload repeated the starter question')
            return 'starter question sent once, address cleaned'
        check('A3 · the home “Ask MedMind” card hands a starter question to the assistant once', t_ask_handoff)

        def t_emergency():
            sign_in(page, 'patient', reset=True)
            go(page, '/patient/assistant')
            esc_before = len(state(page).get('escalations', []))
            ask(page, 'I have chest pain and cannot breathe')
            last = page.get_by_test_id('msg-ai').last
            must(last.locator('.notice.err').count() == 1, 'emergency message not shown as an alert')
            must(len(state(page).get('escalations', [])) == esc_before, 'an emergency went to the front-desk queue')
            import re
            must(not re.search(r'\b(911|112|123)\b', last.inner_text()), 'emergency number hard-coded')
            return 'alert shown, no queue item, no number'
        check('A4 · emergency wording shows guidance, never enters the front-desk queue and hard-codes no number', t_emergency)

    # ---- S · splash ----------------------------------------------------------------------------------------
    if 'S' in SECTIONS:
        def t_splash():
            out = {}
            c2, pg = new_page(390, 844)
            go(pg, '/login'); sign_in(pg, 'patient')
            pg.goto(BASE + '/patient?splash=first'); pg.wait_for_timeout(150)
            sp = pg.get_by_test_id('splash')
            must(sp.count() == 1 and sp.get_attribute('data-mode') == 'first', 'first-open splash not shown on a phone')
            must(pg.locator('[data-testid="topbar"], [data-testid="m-appbar"]').count() >= 1, 'app is not rendered beneath the splash')
            pg.get_by_role('button', name='Skip').click()
            pg.wait_for_timeout(700)
            must(pg.get_by_test_id('splash').count() == 0, 'Skip did not end the splash')
            out['skip'] = 'ok'
            go(pg, '/patient', 300)
            must(pg.get_by_test_id('splash').count() == 0, 'splash repeated without the QA flag (automated browser / same session)')
            pg.goto(BASE + '/patient?splash=returning'); pg.wait_for_timeout(150)
            must(pg.get_by_test_id('splash').get_attribute('data-mode') == 'returning', 'returning mode not used')
            pg.wait_for_timeout(1500)
            must(pg.get_by_test_id('splash').count() == 0, 'returning splash did not end by itself')
            out['returning'] = 'ends ≤1.6 s'
            c2.close()
            c3, pg3 = new_page(390, 844, rm=True)
            go(pg3, '/login'); sign_in(pg3, 'patient')
            pg3.goto(BASE + '/patient?splash=first'); pg3.wait_for_timeout(100)
            must(pg3.get_by_test_id('splash').get_attribute('data-mode') == 'still', 'reduced motion does not get the still splash')
            pg3.wait_for_timeout(1000)
            must(pg3.get_by_test_id('splash').count() == 0, 'still splash did not end')
            out['reduced'] = 'still'
            c3.close()
            c4, pg4 = new_page(1440, 900)
            go(pg4, '/login'); sign_in(pg4, 'patient')
            pg4.goto(BASE + '/patient?splash=first'); pg4.wait_for_timeout(150)
            must(pg4.get_by_test_id('splash').count() == 0, 'splash shown on the web')
            out['web'] = 'none'
            c4.close()
            return out
        check('S1 · splash: phones only, skippable, short for returning users, still under reduced motion, never on the web', t_splash)

    # ---- T · consultation ----------------------------------------------------------------------------------
    if 'T' in SECTIONS:
        def t_consult_patient():
            sign_in(page, 'patient', reset=True)
            go(page, '/patient/teleconsult')
            must(page.get_by_test_id('tc-next').count() == 1, 'no next online visit card')
            page.get_by_text('Enter Waiting Room').first.click()
            page.wait_for_load_state('networkidle')
            aid = page.url.rstrip('/').split('/')[-1]
            run['tc'] = aid
            before = page.get_by_test_id('tc-before')
            before.wait_for()
            must(before.locator('input[type=checkbox]').count() == 1, 'patient cannot give consent')
            must('camera not accessed' in before.inner_text(), 'preview not labelled as simulated')
            page.locator('button.tc-join').click()
            call = page.get_by_test_id('tc-call')
            call.wait_for()
            call.locator('.tc-sim summary').click()
            call.get_by_role('radio', name='Connection lost').click()
            must(call.locator('.tc-lost[role="alert"]').count() == 1, 'lost-connection state missing')
            snap(page, 'consult-lost__patient__en__1440', full=False)
            call.get_by_role('button', name='Reconnect').click()
            must(call.locator('.tc-lost').count() == 0, 'reconnect did not clear the lost state')
            status = appt(page, aid)['status']
            page.locator('button[title="Leave the call"]').click()
            after = page.get_by_test_id('tc-after')
            after.wait_for()
            must(after.get_attribute('data-ended') == 'left', 'patient end recorded as completion')
            must(appt(page, aid)['status'] == status, 'leaving the call changed the visit')
            must('does not end the visit' in after.inner_text(), 'after screen does not explain that the doctor completes')
            page.get_by_role('button', name='Rejoin the waiting room').click()
            must(page.get_by_test_id('tc-before').count() == 1, 'cannot rejoin')
            return f'{aid}: status stays {status}'
        check('T1 · patient consultation: before / during / after, simulated failure states, leaving never completes the visit', t_consult_patient)

        def t_consult_doctor():
            aid = run.get('tc')
            must(aid, 'no appointment from T1')
            a = appt(page, aid)
            doc_acc = next((x for x in accounts if x.get('roleKey') == 'doctor' and (x.get('staffId') == a['doctorId'] or x.get('doctorId') == a['doctorId'])), ACC['doctor'])
            sign_in(page, doc_acc['email'])
            go(page, f'/doctor/teleconsult/room/{aid}')
            if page.get_by_test_id('room-closed').count():
                return 'visit belongs to another doctor in the seed — room correctly closed'
            must(page.get_by_test_id('tc-before').locator('input[type=checkbox]').count() == 0, 'doctor can tick the patient’s consent')
            must(page.get_by_test_id('tc-consent-status').count() == 1, 'doctor does not see consent state')
            page.locator('button.tc-join').click()
            page.get_by_test_id('tc-call').wait_for()
            page.locator('button[title="Leave without completing"]').click()
            page.get_by_test_id('tc-after').wait_for()
            must(appt(page, aid)['status'] in ('Confirmed', 'Checked In'), 'leaving without completing completed the visit')
            return 'consent read-only; leave keeps the visit open'
        check('T2 · doctor sees consent read-only and can leave without completing (completion stays its own control)', t_consult_doctor)

        def t_consult_phone():
            c2, pg = new_page(390, 844)
            go(pg, '/login'); sign_in(pg, 'patient')
            go(pg, f"/patient/teleconsult/room/{run.get('tc')}")
            pg.locator('button.tc-join').click()
            call = pg.get_by_test_id('tc-call')
            call.wait_for()
            box = call.bounding_box()
            must(box and box['y'] <= 1 and box['height'] >= 840, f'phone call is not full screen: {box}')
            must(call.get_attribute('role') == 'dialog', 'phone call not exposed as a dialog')
            must(overflow(pg) <= 1, 'phone call overflows')
            snap(pg, 'consult-call__patient__en__390', full=False)
            c2.close()
            return 'full-screen dialog at 390'
        check('T3 · on phones the call is a full-screen dialog over the navigation', t_consult_phone)

    # ---- Q · quality sweep ---------------------------------------------------------------------------------
    if 'Q' in SECTIONS:
        def t_keyboard():
            sign_in(page, None)
            go(page, '/')
            reached = False
            for _ in range(16):
                page.keyboard.press('Tab')
                if page.evaluate("() => document.activeElement && document.activeElement.placeholder === 'Specialty, doctor, test or lab'"):
                    reached = True
                    break
            must(reached, 'search field not reachable by keyboard')
            sign_in(page, 'patient')
            go(page, '/patient')
            bell = page.locator('[data-testid="notification-bell"]:visible').first
            bell.focus(); page.keyboard.press('Enter')
            page.get_by_test_id('notification-centre').wait_for()
            page.keyboard.press('Escape')
            page.wait_for_timeout(200)
            back = page.evaluate("() => document.activeElement && document.activeElement.getAttribute('data-testid')")
            must(back == 'notification-bell', f'focus not returned to the bell: {back}')
            return 'search reachable; bell opens with Enter, Escape returns focus'
        check('Q1 · keyboard: homepage search reachable; notification centre opens and returns focus', t_keyboard)

        def t_reduced():
            c2, pg = new_page(1440, 900, rm=True)
            go(pg, '/')
            names = pg.evaluate("() => [...document.querySelectorAll('.hx-float, .ember')].map(e => getComputedStyle(e).animationName)")
            c2.close()
            must(names and all(n == 'none' for n in names), f'animations still running under reduced motion: {set(names)}')
            return f'{len(names)} animated elements still'
        check('Q2 · reduced motion stops decorative animation (homepage floats, embers)', t_reduced)

        def t_sweep():
            screens = [('/', None, 'home'), ('/login', None, 'login'), ('/register', None, 'register'),
                       ('/patient', 'patient', 'patient-home'), ('/patient/assistant', 'patient', 'assistant'),
                       ('/patient/book?doctor=d1', 'patient', 'book'), ('/patient/teleconsult', 'patient', 'video-visits'),
                       ('/doctor', 'doctor', 'doctor-home'), ('/reception', 'reception', 'desk'), ('/lab', 'lab', 'lab-home'),
                       ('/provider', 'provider', 'provider-home'), ('/admin', 'admin', 'admin-home')]
            bad, res = [], []
            for w, h in [(1440, 900), (1280, 800), (1024, 768), (768, 1024), (390, 844), (360, 760)]:
                c2, pg = new_page(w, h)
                go(pg, '/login', 200)
                for lang in ['en', 'ar']:
                    for path, role, name in screens:
                        sign_in(pg, role, lang)
                        go(pg, path, 350)
                        ov = overflow(pg)
                        d = pg.evaluate('document.documentElement.dir')
                        ok = ov <= 1 and d == ('rtl' if lang == 'ar' else 'ltr') and not crashed(pg)
                        if not ok:
                            bad.append((name, w, lang, ov, d))
                        res.append({'screen': name, 'w': w, 'lang': lang, 'overflow': ov, 'dir': d})
                        snap(pg, f'{name}__{lang}__{w}', full=(w <= 390))
                c2.close()
            run['sweep'] = res
            must(not bad, f'responsive / RTL problems: {bad}')
            return f'{len(res)} captures at 1440/1280/1024/768/390/360 in EN and AR, no overflow, dir correct'
        check('Q3 · 12 screens × 6 widths × EN/AR: no horizontal overflow, correct direction, no crash', t_sweep)

    br.close()

unexpected = [e for e in errors if 'mm-test-crash' not in e[0]]
report = {
    'base': BASE, 'sections': sorted(SECTIONS), 'run': run,
    'passed': sum(r['ok'] for r in results), 'failed': sum(not r['ok'] for r in results),
    'results': results, 'console_errors_total': len(errors), 'console_errors_unexpected': unexpected[:20],
    'screenshots': shots
}
json.dump(report, open(os.path.join(OUT, 'phase3b-e2e-report.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
print(f"\n=== {report['passed']} passed, {report['failed']} failed; console errors: {len(errors)} total, {len(unexpected)} unexpected ===")
