"""Phase 4 regression tests — final product-experience refinement.
Drives the running demo in Chromium (MM_BASE, default http://localhost:5179).
Usage: python -I phase4_e2e.py <evidence_dir> [sections]
  sections: A (assistant workspace), T (consultation), N (notifications), S (homepage search), R (RTL / Arabic),
            O (overlays), D (dashboards), L (lazy routes), Q (responsive sweep) — default: all
Writes screenshots and phase4-e2e-report.json only into <evidence_dir>. Changes no project source file.

Everything runs on the frontend demo state (localStorage 'medmind-demo-v5'). Passing checks prove frontend demo
behaviour in Chromium only (phones are emulated; the keyboard is emulated by shrinking the viewport)."""
import json, os, re, sys
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

BASE = os.environ.get('MM_BASE', 'http://localhost:5179')
OUT = sys.argv[1]
SECTIONS = set((sys.argv[2] if len(sys.argv) > 2 else 'A,T,N,S,R,O,D,L,Q').upper().split(','))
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

    def new_page(w=1440, h=900, mobile=False):
        c = br.new_context(viewport={'width': w, 'height': h}, device_scale_factor=1, is_mobile=mobile, has_touch=mobile)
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

    def sign_in(pg, who, lang='en', reset=False):
        if reset or not pg.url.startswith(BASE):
            go(pg, '/login', 200)
            if reset:
                pg.evaluate("k => localStorage.removeItem(k)", KEY)
                go(pg, '/login', 250)
        user = ACC[who] if who else None
        pg.evaluate("""([user, lang, k]) => {
            let s = {}; try { s = JSON.parse(localStorage.getItem(k)) || {} } catch (e) {}
            s.user = user; s.token = user ? 'mock-jwt-token-' + user.roleKey : null; s.lang = lang;
            localStorage.setItem(k, JSON.stringify(s)); }""", [user, lang, KEY])

    def snap(pg, name, full=False):
        fn = name + '.png'
        pg.screenshot(path=os.path.join(OUT, fn), full_page=full)
        shots.append(fn)
        return fn

    def rect(pg, sel):
        return pg.evaluate("s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height, b: r.bottom, r: r.right } }", sel)

    def overflow(pg):
        return pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")

    def crashed(pg):
        return pg.locator('[data-testid="error-boundary"]').count() > 0

    ctx, page = new_page()
    go(page, '/login')
    accounts = page.evaluate("async () => { const m = await import('/src/data/mockAdmin.js'); return [...m.DEMO_ACCOUNTS, ...m.STAFF_DEMO_ACCOUNTS] }")
    ACC = {}
    for a in accounts:
        ACC[a['email']] = a
        ACC.setdefault(a['roleKey'], a)

    # ---- A · assistant workspace ------------------------------------------------------------------------------
    if 'A' in SECTIONS:
        def t_asst_phone():
            c, pg = new_page(390, 844, mobile=True)
            sign_in(pg, 'patient', reset=True)
            go(pg, '/patient/assistant', 600)
            comp = rect(pg, '.asst-input')
            tab = rect(pg, '.tabbar')
            must(comp and tab and comp['b'] <= tab['y'] + 1, f'composer {comp} not above the tab bar {tab}')
            sh = pg.evaluate('document.documentElement.scrollHeight')
            must(sh <= 844 + 2, f'the page scrolls ({sh}px) instead of the conversation')
            must(pg.get_by_test_id('asst-starters').count() == 1, 'starter prompts missing before the first message')
            must(pg.get_by_role('group', name='Suggestions').count() == 0, 'chip row shown before the conversation starts')
            must(pg.get_by_test_id('asst-ctx-btn').count() == 1, '"Your care" sheet button missing on phones')
            snap(pg, 'assistant__idle__390')
            # keyboard: focusing the composer hides the tab bar; a 480-px visual viewport keeps the composer visible
            pg.locator('.asst-input').focus(); pg.wait_for_timeout(200)
            must(not pg.locator('.tabbar').is_visible(), 'tab bar still covers the composer while typing')
            pg.set_viewport_size({'width': 390, 'height': 480}); pg.wait_for_timeout(400)
            comp2 = rect(pg, '.asst-input')
            must(comp2['b'] <= 480 and comp2['y'] >= 0, f'composer outside the keyboard-reduced viewport: {comp2}')
            snap(pg, 'assistant__keyboard__390x480')
            pg.keyboard.type('When is my next visit?'); pg.keyboard.press('Enter'); pg.wait_for_timeout(1600)
            must(pg.get_by_test_id('msg-user').count() >= 1 and pg.get_by_test_id('msg-ai').count() >= 2, 'message not sent / answered')
            must(pg.get_by_test_id('asst-starters').count() == 0, 'starters still shown after the conversation started')
            pg.locator('.asst-input').blur(); pg.set_viewport_size({'width': 390, 'height': 844}); pg.wait_for_timeout(400)
            must(pg.locator('.tabbar').is_visible(), 'tab bar did not come back after the keyboard closed')
            c.close()
            return {'composer': comp, 'tabbar_top': tab['y'], 'keyboard_composer': comp2}
        check('A1 · phone assistant: full-height chat, composer above the tab bar and above an emulated keyboard, starters → chips', t_asst_phone)

        def t_asst_sheet():
            c, pg = new_page(768, 1024)
            sign_in(pg, 'patient', reset=True)
            go(pg, '/patient/assistant', 600)
            must(pg.locator('aside.asst-ctx').count() == 0, 'context column still squeezed into a tablet layout')
            pg.get_by_test_id('asst-ctx-btn').click(); pg.wait_for_timeout(400)
            sheet = pg.locator('.asst-ctx-sheet')
            must(sheet.count() == 1 and sheet.is_visible(), 'care sheet did not open')
            must(sheet.evaluate('e => e.contains(document.activeElement)'), 'focus did not move into the sheet')
            snap(pg, 'assistant__care-sheet__768')
            pg.keyboard.press('Escape'); pg.wait_for_timeout(350)
            must(pg.locator('.asst-ctx-sheet').count() == 0, 'Escape did not close the sheet')
            hb = pg.get_by_test_id('conv-history-btn')
            # no saved conversation after a reset → plain name; after one exchange the name carries the count
            must(hb.count() == 1 and not re.search(r'\d', hb.get_attribute('aria-label') or ''), 'history count shown with no saved conversation')
            pg.locator('.asst-input').fill('When is my next visit?'); pg.keyboard.press('Enter'); pg.wait_for_timeout(1600)
            pg.locator('.asst-input').blur(); pg.wait_for_timeout(200)
            must(re.search(r'\b1\b', hb.get_attribute('aria-label') or ''), f'history button name has no count: {hb.get_attribute("aria-label")!r}')
            c.close()
            return 'sheet opens with focus, Escape closes; history button names its count'
        check('A2 · tablet assistant: context cards in a sheet (focus in, Escape out), history button with a count', t_asst_sheet)

    # ---- T · consultation -------------------------------------------------------------------------------------
    if 'T' in SECTIONS:
        def t_consent():
            sign_in(page, 'patient', reset=True)
            go(page, '/patient/teleconsult')
            page.get_by_text('Enter Waiting Room').first.click()
            page.wait_for_load_state('networkidle'); page.wait_for_timeout(300)
            aid = page.url.rstrip('/').split('/')[-1]
            # start from "not provided yet" (the seeded visit may already carry a consent value)
            page.evaluate("""([k, id]) => { const s = JSON.parse(localStorage.getItem(k)); s.appointments = s.appointments.map(a => a.id === id ? { ...a, recordingConsent: 'Awaiting Consent' } : a); localStorage.setItem(k, JSON.stringify(s)) }""", [KEY, aid])
            page.reload(); page.wait_for_load_state('networkidle'); page.wait_for_timeout(400)
            chip = page.locator('.tc-consent-now [data-testid="tc-consent-chip"]')
            must(chip.get_attribute('data-state') == 'pending', f'initial consent state is {chip.get_attribute("data-state")}, not "not provided yet"')
            must(page.get_by_test_id('tc-before').locator('input[type=checkbox]').count() == 1, 'patient must keep exactly one consent checkbox')
            page.get_by_test_id('tc-decline').click(); page.wait_for_timeout(200)
            must(chip.get_attribute('data-state') == 'declined', 'decline not recorded')
            must(next(a for a in state(page)['appointments'] if a['id'] == aid).get('recordingConsent') == 'Declined', 'declined consent not in shared state')
            must(page.get_by_test_id('tc-decline').count() == 0, 'decline button still offered after declining')
            snap(page, 'consent__declined__en__1440')
            page.get_by_test_id('tc-before').locator('input[type=checkbox]').check(); page.wait_for_timeout(200)
            must(chip.get_attribute('data-state') == 'given', 'consent not given')
            # the doctor sees the same state and cannot change it
            doc = next(a for a in state(page)['appointments'] if a['id'] == aid)['doctorId']
            dacc = next((a for a in accounts if a['roleKey'] == 'doctor' and a.get('doctorId') == doc), ACC['doctor'])
            sign_in(page, dacc['email'])
            go(page, f'/doctor/teleconsult/room/{aid}')
            st = page.get_by_test_id('tc-consent-status')
            must(st.count() == 1 and 'given' in st.inner_text(), 'doctor does not see the patient’s consent')
            must(page.get_by_test_id('tc-before').locator('input[type=checkbox]').count() == 0, 'doctor can change consent')
            return {'appointment': aid, 'states': 'pending → declined → given'}
        check('T1 · recording consent is tri-state (not provided / declined / given), patient-only, mirrored for the doctor', t_consent)

        def t_lost():
            c, pg = new_page(1440, 900)
            sign_in(pg, 'patient', reset=True)
            go(pg, '/patient/teleconsult')
            pg.get_by_text('Enter Waiting Room').first.click(); pg.wait_for_load_state('networkidle')
            pg.locator('button.tc-join').click()
            call = pg.get_by_test_id('tc-call'); call.wait_for()
            call.locator('.tc-sim summary').click()
            call.get_by_role('radio', name='Connection lost').click(); pg.wait_for_timeout(300)
            lost = rect(pg, '.tc-lost')
            hit = pg.evaluate("r => { const e = document.elementFromPoint(r.x + r.w / 2, r.y + r.h / 2); return !!(e && e.closest('.tc-lost')) }", lost)
            must(hit, 'content underneath the lost-connection message is on top of it')
            must(pg.locator('.tc-stage.is-lost').count() == 1, 'stage does not hide video tiles while the connection is lost')
            must(pg.evaluate("document.activeElement && document.activeElement.textContent.includes('Reconnect')"), 'Reconnect does not receive focus')
            snap(pg, 'consult__lost__en__1440')
            c.close()
            return 'message on top, tiles hidden, Reconnect focused'
        check('T2 · lost connection: the message is the top layer, the video tiles are hidden, Reconnect has focus', t_lost)

        def t_hub_phone():
            c, pg = new_page(390, 844, mobile=True)
            out = {}
            for lang in ['en', 'ar']:
                sign_in(pg, 'patient', lang, reset=(lang == 'en'))
                go(pg, '/patient/teleconsult', 500)
                must(overflow(pg) <= 1, f'{lang}: horizontal overflow on the video visits page')
                items = pg.get_by_test_id('tc-item')
                for i in range(items.count()):
                    r = items.nth(i).bounding_box(); go_btn = items.nth(i).locator('.tc-item-go').bounding_box()
                    must(go_btn['width'] >= r['width'] - 40, f'{lang}: card action is not full-width on phones')
                clipped = pg.evaluate("() => [...document.querySelectorAll('.tc-past td')].filter(td => td.scrollWidth > td.clientWidth + 2).length")
                must(clipped == 0, f'{lang}: {clipped} past-consultation cells clipped')
                out[lang] = items.count()
                snap(pg, f'video-visits__{lang}__390', full=True)
            c.close()
            return out
        check('T3 · phone video visits: stacked session cards with full-width actions, past consultations as readable cards', t_hub_phone)

    # ---- N · notifications ------------------------------------------------------------------------------------
    if 'N' in SECTIONS:
        def t_notifications():
            sign_in(page, 'patient', reset=True)
            go(page, '/patient')
            bell = page.locator('.nc-bell, button[aria-label*="otification"]').first
            bell.click(); page.wait_for_timeout(500)
            pop = page.get_by_test_id('notification-centre')
            must(pop.count() == 1, 'notification centre did not open')
            bg = pop.evaluate("e => getComputedStyle(e).backgroundColor")
            alpha = 1.0 if bg.startswith('rgb(') else float(bg.rstrip(')').split(',')[-1])
            must(alpha >= 0.99 and pop.evaluate("e => getComputedStyle(e).opacity") == '1', f'panel is see-through: {bg}')
            r = pop.bounding_box()
            pts = [(r['x'] + r['width'] * fx, r['y'] + r['height'] * fy) for fx in (.2, .5, .8) for fy in (.2, .5, .8)]
            hits = page.evaluate("pts => pts.every(([x, y]) => { const e = document.elementFromPoint(x, y); return !!(e && e.closest('[data-testid=notification-centre]')) })", pts)
            must(hits, 'other content is layered above the panel')
            snap(page, 'notifications__settled__en__1440')
            for i in range(30):
                page.keyboard.press('Tab'); page.wait_for_timeout(30)
                if page.get_by_test_id('notification-centre').count() == 0:
                    break
            must(page.get_by_test_id('notification-centre').count() == 0, 'panel stays open after focus leaves it')
            return {'background': bg}
        check('N1 · notification centre: opaque settled panel on top of the page, closes when focus leaves it', t_notifications)

    # ---- S · homepage search ----------------------------------------------------------------------------------
    if 'S' in SECTIONS:
        def search(pg, what, where=''):
            pg.get_by_placeholder('Specialty, doctor, test or lab').fill(what)
            if where:
                pg.locator('.hx-search input').nth(1).fill(where)
            pg.locator('button.hx-find').click(); pg.wait_for_timeout(450)

        def t_counts():
            sign_in(page, None, reset=True)
            go(page, '/')
            search(page, 'Cardiology')
            res = page.get_by_test_id('home-results')
            txt = res.inner_text()
            m = re.search(r'Showing (\d+) of (\d+) matches', txt)
            shown = page.get_by_test_id('home-result').count()
            must(m and int(m.group(1)) == shown and int(m.group(2)) > shown, f'count line does not separate shown and total: {txt[:160]}')
            total = int(m.group(2))
            page.get_by_test_id('home-results-more').click(); page.wait_for_timeout(300)
            must(page.get_by_test_id('home-result').count() > shown, '"Show more" did not reveal more results')
            while page.get_by_test_id('home-results-more').count():
                page.get_by_test_id('home-results-more').click(); page.wait_for_timeout(200)
            must(page.get_by_test_id('home-result').count() == total, 'not every match is reachable')
            # Final phase (documented correction of an outdated expectation): the guest's "Sign in to book" link now
            # targets the provider's booking page and the route guard sends a guest to /login first (checked by
            # Phase 3B H1). Originally: a[href="/login"].
            book = 'a[data-testid="home-result-book"][href^="/patient/providers/"]'
            for i in range(page.get_by_test_id('home-result').count()):
                link = page.get_by_test_id('home-result').nth(i).locator(book)
                must(link.count() == 1 and 'Sign in to book' in link.inner_text(), 'booking does not go through sign-in')
            must('sample directory' in res.inner_text(), 'results not labelled as sample directory')
            return {'total': total, 'first_page': shown}
        check('S1 · search counts: "Showing X of N", "Show more" reaches every match, booking stays behind sign-in', t_counts)

        def t_fields():
            sign_in(page, None, reset=True)
            go(page, '/')
            out = {}
            search(page, 'Hassan')
            must(page.get_by_test_id('home-result').count() >= 1 and 'Hassan' in page.get_by_test_id('home-result-match').first.inner_text(), 'doctor name search does not show the matching doctor')
            out['doctor'] = page.get_by_test_id('home-result-match').first.inner_text()
            search(page, 'CBC')
            must(page.get_by_test_id('home-result').count() >= 1, 'service search (CBC) finds nothing')
            search(page, 'Dermatology', 'Cairo')
            must(page.get_by_test_id('home-result').count() >= 1, 'specialty + location finds nothing')
            search(page, 'zzzz')
            must('No sample providers match' in page.get_by_test_id('home-results').inner_text(), 'no-match state missing')
            sign_in(page, None, 'ar')
            go(page, '/')
            page.locator('.hx-search input').first.fill('القلب'); page.locator('button.hx-find').click(); page.wait_for_timeout(450)
            must(page.get_by_test_id('home-result').count() >= 1, 'Arabic specialty search finds nothing')
            out['ar_match'] = page.get_by_test_id('home-result-match').first.inner_text()
            page.locator('.hx-search input').first.fill('مستشفي'); page.locator('button.hx-find').click(); page.wait_for_timeout(450)
            must(page.get_by_test_id('home-result').count() >= 1, 'Arabic spelling variant (ي/ى) finds nothing')
            snap(page, 'home-search__ar__1440')
            return out
        check('S2 · search fields: doctor names, services, specialty + place, Arabic with normalised spelling; match shown', t_fields)

    # ---- R · RTL / Arabic -------------------------------------------------------------------------------------
    if 'R' in SECTIONS:
        def t_rtl_password():
            c, pg = new_page(390, 844)
            out = {}
            for lang in ['ar', 'en']:
                sign_in(pg, None, lang, reset=True)
                go(pg, '/login', 400)
                pw = pg.locator('input[type=password]').first
                tog = pg.locator('.trail').first
                pb, tb = pw.bounding_box(), tog.bounding_box()
                # the text area is the field minus its paddings; the visibility button must sit entirely outside it
                pl, pr = pw.evaluate("e => { const cs = getComputedStyle(e); return [parseFloat(cs.paddingLeft), parseFloat(cs.paddingRight)] }")
                text_l, text_r = pb['x'] + pl, pb['x'] + pb['width'] - pr
                overlap = min(text_r, tb['x'] + tb['width']) - max(text_l, tb['x'])
                must(overlap <= 0, f'{lang}: the visibility button overlaps the password text area by {overlap:.0f}px')
                must(pb['y'] <= tb['y'] and tb['y'] + tb['height'] <= pb['y'] + pb['height'] + 1, f'{lang}: button outside the field')
                out[lang] = {'text_area': [round(text_l), round(text_r)], 'button': [round(tb['x']), round(tb['x'] + tb['width'])]}
                snap(pg, f'login-password__{lang}__390')
            c.close()
            return out
        check('R1 · login: the password visibility button never overlaps the typed password (Arabic and English)', t_rtl_password)

        def t_arabic():
            sign_in(page, 'patient', 'ar', reset=True)
            go(page, '/patient/reports')
            body = page.locator('main').inner_text()
            must('ديسمبر' in body and not re.search(r'\b\d{2} Dec \d{4}\b', body), 'report dates not in Arabic')
            must('عرض التقرير' in body and 'View Report' not in body, 'reports table not translated')
            must('مريض' in page.locator('.sb-user').inner_text(), 'role label not translated')
            go(page, '/patient/record')
            must('السجل الطبي' in page.locator('main').inner_text() and 'Medical History' not in page.locator('main').inner_text(), 'record page not translated')
            sign_in(page, 'reception', 'ar')
            go(page, '/reception/escalations')
            must('التصعيدات' in page.locator('main').inner_text() and 'Assign to me' not in page.locator('main').inner_text(), 'escalations page not translated')
            return 'reports, record, escalations, role label and dates in Arabic'
        check('R2 · Arabic: patient record and reports, reception escalations, role names and dates are translated', t_arabic)

    # ---- O · overlays -----------------------------------------------------------------------------------------
    if 'O' in SECTIONS:
        def t_overlay():
            sign_in(page, 'reception', reset=True)
            go(page, '/reception')
            page.mouse.wheel(0, 600); page.wait_for_timeout(250)
            page.get_by_role('button', name='Register walk-in').click(); page.wait_for_timeout(450)
            ov = page.evaluate("""() => { const d = document.querySelector('[role=dialog]'); let e = d; while (e && getComputedStyle(e).position !== 'fixed') e = e.parentElement;
                const r = (e || d).getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height } }""")
            must(abs(ov['x']) <= 1 and abs(ov['y']) <= 1 and ov['w'] >= 1439 and ov['h'] >= 899, f'dialog overlay trapped inside the page container: {ov}')
            snap(page, 'overlay__walk-in__1440')
            page.keyboard.press('Escape')
            return ov
        check('O1 · modal overlays cover the viewport even after scrolling (no transformed ancestor traps them)', t_overlay)

    # ---- D · dashboards ---------------------------------------------------------------------------------------
    if 'D' in SECTIONS:
        def t_reception():
            sign_in(page, 'reception', reset=True)
            go(page, '/reception')
            must(page.locator('.action-tile').count() == 0, 'large navigation tiles are back')
            must(page.get_by_test_id('desk-kpis').locator('.kpi').count() == 5, 'desk strip does not have the five counters')
            n = page.evaluate("""async k => { const q = await import('/src/services/appointmentLifecycle.js'); const sl = await import('/src/utils/slots.js');
                return q.deskQueue(JSON.parse(localStorage.getItem(k)).appointments, 'pr1', { view: 'pending', today: sl.TODAY }).length }""", KEY)
            must(page.get_by_test_id('tile-pending').locator('b').inner_text().strip() == str(n), f'pending counter differs from the shared queue ({n})')
            page.get_by_test_id('tile-waiting').click(); page.wait_for_timeout(250)
            must(page.get_by_test_id('tile-waiting').get_attribute('aria-pressed') == 'true', 'checked-in counter does not filter the board')
            must(page.get_by_test_id('tile-escalations').count() == 1, 'escalations link missing')
            snap(page, 'dashboard__reception__1440')
            return 'compact strip, counters filter the board'
        check('D1 · reception: one compact strip of acting counters, escalations next to it, no repeated tiles', t_reception)

        def t_lab():
            sign_in(page, 'lab', reset=True)
            go(page, '/lab')
            txt = page.locator('main').inner_text()
            must(not re.search(r'\b1 (patients|specimens|results|requests)\b|request\(s\)', txt), 'singular / plural wording broken')
            must(page.locator('.lab-pipe .lp-stat').count() == 6, 'pipeline does not show the six figures')
            must(page.get_by_test_id('lab-review-card').count() == 1, 'review queue missing from the lab home')
            snap(page, 'dashboard__lab__1440')
            return 'pipeline + review queue, plurals correct'
        check('D2 · laboratory: specimens → results pipeline, review queue on the home page, correct plurals', t_lab)

        def t_provider():
            sign_in(page, 'provider', reset=True)
            out = {}
            go(page, '/provider')
            for win in ['Today', 'Next 7 days', 'Last 30 days', 'All']:
                page.get_by_role('tab', name=win).click(); page.wait_for_timeout(200)
                total = int(page.get_by_test_id('prov-total').inner_text())
                parts = [int(x) for x in page.get_by_test_id('prov-status-stats').locator('b').all_inner_texts()]
                must(sum(parts) == total, f'{win}: status counts {parts} do not add up to {total}')
                out[win] = total
            # chart points sit over their day labels
            page.get_by_role('tab', name='Next 7 days').click(); page.wait_for_timeout(250)
            dots = page.locator('.fac-dot'); labels = page.locator('figure.fac figcaption span')
            if dots.count() > 1:
                for i in range(dots.count()):
                    d, l = dots.nth(i).bounding_box(), labels.nth(i).bounding_box()
                    must(abs((d['x'] + d['width'] / 2) - (l['x'] + l['width'] / 2)) <= 3, f'chart point {i} is not above its day label')
            snap(page, 'dashboard__provider__1440')
            return out
        check('D3 · provider admin: status counts add up to the period total in every window; chart points align with days', t_provider)

        def t_admin():
            sign_in(page, 'admin', reset=True)
            go(page, '/admin')
            must(page.get_by_test_id('admin-strip').locator('.kpi').count() == 7, 'network strip incomplete')
            must(page.locator('.admin-audit table, .admin-audit .list-row, .admin-audit [role=row]').count() >= 1, 'audit trail not on the overview')
            blocked = page.get_by_test_id('rv-blocked')
            if blocked.count():
                blocked.click(); page.wait_for_load_state('networkidle'); page.wait_for_timeout(300)
                must('result=Blocked' in page.url, 'review link does not open the filtered audit log')
                rows = page.locator('main tbody tr')
                must(rows.count() >= 1 and all('Blocked' in t for t in rows.all_inner_texts()), 'audit log not filtered to blocked events')
            snap(page, 'dashboard__admin__1440')
            return 'strip, audit trail, review → filtered audit log'
        check('D4 · platform admin: compact network strip, audit trail as main content, review items open filtered views', t_admin)

    # ---- L · lazy routes --------------------------------------------------------------------------------------
    if 'L' in SECTIONS:
        def t_lazy():
            out = {}
            for role, paths in [('patient', ['/patient', '/patient/find-care', '/patient/book', '/patient/record', '/patient/teleconsult']),
                                ('doctor', ['/doctor', '/doctor/schedule', '/doctor/ai-reports']), ('reception', ['/reception', '/reception/requests']),
                                ('lab', ['/lab', '/lab/queue']), ('provider', ['/provider', '/provider/analytics']), ('admin', ['/admin', '/admin/audit'])]:
                sign_in(page, role, reset=True)
                for path in paths:
                    go(page, path, 300)
                    must(not crashed(page), f'{path} crashed')
                    page.wait_for_function("() => !document.querySelector('[data-testid=page-loading]')", timeout=8000)
                    must(page.locator('main h1, main h2').count() >= 1, f'{path} rendered no heading')
                    out[path] = 'ok'
            return f'{len(out)} lazily loaded routes rendered'
        check('L1 · every portal route loads its page chunk and renders (no stuck loading state, no crash)', t_lazy)

    # ---- Q · responsive sweep of the screens Phase 4 changed --------------------------------------------------
    if 'Q' in SECTIONS:
        def t_sweep():
            screens = [('/', None, 'home'), ('/patient/assistant', 'patient', 'assistant'), ('/patient/teleconsult', 'patient', 'video-visits'),
                       ('/patient/book', 'patient', 'book'), ('/patient/reports', 'patient', 'reports'), ('/reception', 'reception', 'reception'),
                       ('/reception/escalations', 'reception', 'escalations'), ('/lab', 'lab', 'lab'), ('/provider', 'provider', 'provider'),
                       ('/admin', 'admin', 'admin'), ('/login', None, 'login')]
            bad, res = [], []
            for w, h in [(1440, 900), (768, 1024), (390, 844), (360, 640)]:
                c2, pg = new_page(w, h)
                go(pg, '/login', 200)
                for lang in ['en', 'ar']:
                    for path, role, name in screens:
                        sign_in(pg, role, lang)
                        go(pg, path, 350)
                        ov = overflow(pg); d = pg.evaluate('document.documentElement.dir')
                        ok = ov <= 1 and d == ('rtl' if lang == 'ar' else 'ltr') and not crashed(pg)
                        if not ok:
                            bad.append((name, w, lang, ov, d))
                        res.append({'screen': name, 'w': w, 'lang': lang, 'overflow': ov})
                        if w in (1440, 390):
                            snap(pg, f'sweep__{name}__{lang}__{w}', full=(w == 390))
                c2.close()
            run['sweep'] = res
            must(not bad, f'responsive / RTL problems: {bad}')
            return f'{len(res)} renders at 1440/768/390/360 in EN and AR, no overflow, direction correct'
        check('Q1 · 11 changed screens × 4 widths × EN/AR: no horizontal overflow, correct direction, no crash', t_sweep)

    br.close()

unexpected = [e for e in errors if 'mm-test-crash' not in e[0]]
report = {
    'base': BASE, 'sections': sorted(SECTIONS), 'run': run,
    'passed': sum(r['ok'] for r in results), 'failed': sum(not r['ok'] for r in results),
    'results': results, 'console_errors_total': len(errors), 'console_errors_unexpected': unexpected[:20],
    'screenshots': shots
}
json.dump(report, open(os.path.join(OUT, 'phase4-e2e-report.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
print(f"\n=== {report['passed']} passed, {report['failed']} failed; console errors: {len(errors)} total, {len(unexpected)} unexpected ===")
