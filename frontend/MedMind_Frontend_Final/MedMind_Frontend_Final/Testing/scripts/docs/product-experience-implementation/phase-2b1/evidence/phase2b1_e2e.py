"""Phase 2B.1 acceptance tests — patient journey and appointment booking.
Drives the running demo in Chromium (MM_BASE, default http://localhost:5179).
Usage: python -I phase2b1_e2e.py <evidence_dir>
Writes screenshots and phase2b1-e2e-report.json only into <evidence_dir>. Changes no project source file.
Cross-role checks switch the signed-in demo account in the SAME browser storage, which is how the demo
shares state between portals (localStorage 'medmind-demo-v5'). Nothing here talks to a backend."""
import json, os, sys, re
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

BASE = os.environ.get('MM_BASE', 'http://localhost:5179')
OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
results, shots = [], []
KEY = 'medmind-demo-v5'
ACTIVE = ('Pending', 'Confirmed', 'Checked In')


def check(name, fn):
    try:
        detail = fn()
        results.append({'name': name, 'ok': True, 'detail': detail})
        print('PASS ', name)
    except Exception as e:  # noqa
        results.append({'name': name, 'ok': False, 'detail': str(e)[:500]})
        print('FAIL ', name, '\n      ', ascii(str(e)[:300]))


def must(cond, msg):
    if not cond:
        raise AssertionError(msg)


with sync_playwright() as p:
    br = p.chromium.launch()
    errors = []

    def new_page(w=1440, h=900):
        c = br.new_context(viewport={'width': w, 'height': h}, device_scale_factor=1)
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

    def sign_in(pg, role, lang='en', reset=False):
        if reset:
            pg.evaluate("k => localStorage.removeItem(k)", KEY)
            go(pg, '/login', 300)
            must(state(pg).get('seedDate'), 'app did not write a fresh seed after reset')
        pg.evaluate("""([user, lang, k]) => {
            let s = {}; try { s = JSON.parse(localStorage.getItem(k)) || {} } catch (e) {}
            s.user = user; s.token = 'mock-jwt-token-' + user.roleKey; s.lang = lang;
            localStorage.setItem(k, JSON.stringify(s)); }""", [acc[role], lang, KEY])

    def snap(pg, name, full=True):
        fn = name + '.png'
        pg.screenshot(path=os.path.join(OUT, fn), full_page=full)
        shots.append(fn)
        return fn

    def overflow(pg):
        return pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")

    def send(pg, text):
        n = pg.locator('[data-testid="msg-ai"]').count()
        pg.fill('input[aria-label="Message the demo assistant"], input[aria-label="رسالة إلى المساعد التجريبي"]', text)
        pg.keyboard.press('Enter')
        pg.wait_for_function("n => document.querySelectorAll('[data-testid=\"msg-ai\"]').length > n", arg=n, timeout=6000)
        pg.wait_for_timeout(150)
        return pg.locator('[data-testid="msg-ai"]').last

    def picker_pick(pg, index=0):
        picker = pg.locator('.tp')
        picker.wait_for()
        free = picker.locator('.tp-slots button:not([disabled])').nth(index)
        t = free.inner_text().strip()
        free.click()
        must(free.get_attribute('aria-pressed') == 'true', 'slot not marked selected')
        return t

    def mine(pg, pid='P-1002'):
        return [a for a in state(pg)['appointments'] if a['patientId'] == pid]

    def upcoming(pg):
        today = pg.evaluate("async () => (await import('/src/utils/slots.js')).TODAY")
        return sorted([a for a in mine(pg) if a['status'] in ACTIVE and a['date'] >= today], key=lambda a: a['date'] + a['time'])

    c, page = new_page()
    go(page, '/login')
    accounts = page.evaluate("async () => (await import('/src/data/mockAdmin.js')).DEMO_ACCOUNTS")
    acc = {a['roleKey']: a for a in accounts}
    dir_ = page.evaluate("""async () => { const m = await import('/src/data/mockProviders.js');
        return { providers: m.providers.map(p => ({ id: p.id, name: p.name, category: p.category, status: p.status, branches: p.branches.map(b => b.name), services: p.services })),
                 doctors: m.doctors.map(d => ({ id: d.id, name: d.name, providerId: d.providerId, fee: d.fee, specialty: d.specialty })) } }""")
    PROV = {x['id']: x for x in dir_['providers']}
    DOC = {x['id']: x for x in dir_['doctors']}
    run = {}

    # ---- 0: original P-20 journey, adapted to the condensed wizard ----------------------------------
    def t_p20():
        sign_in(page, 'patient', reset=True)
        go(page, '/patient/book?doctor=d1')
        page.get_by_role('button', name='Continue to Next Step').click()
        picker = page.locator('.tp')
        must(picker.get_by_role('heading', name='Choose a time').is_visible(), 'picker heading')
        cont = picker.locator('.tp-bar').get_by_role('button')
        must(cont.is_disabled(), 'continue enabled without a time')
        must(picker.locator('.tp-days button[aria-pressed=true]').is_enabled(), 'landed on a disabled day')
        t = picker_pick(page)
        must(t in picker.locator('.tp-bar').inner_text(), 'bar does not show the time')
        cont.click()
        page.get_by_test_id('step-review').wait_for(timeout=4000)
        return {'time': t}
    check('0 · P-20 (original e2e path): picker lands on a free day; a slot enables Continue; Continue opens Review (replaces the removed "Step 9")', t_p20)

    # ---- 1: dashboard reads shared state --------------------------------------------------------------
    def t_dash():
        sign_in(page, 'patient', reset=True)
        go(page, '/patient')
        up = upcoming(page)
        must(up, 'seed patient has no upcoming appointments')
        nxt = up[0]
        who = DOC[nxt['doctorId']]['name'] if nxt.get('doctorId') else nxt['serviceName']
        txt = page.get_by_test_id('dash-next').inner_text()
        must(who in txt and nxt['time'] in txt, f'dashboard focus is not the next appointment ({who} {nxt["time"]}): {txt[:120]}')
        snap(page, 'patient-dashboard__en__1440')
        return {'next': nxt['id'], 'who': who}
    check('1 · patient dashboard shows the next appointment from the shared demo state', t_dash)

    # ---- 2/3: Find care --------------------------------------------------------------------------------
    def t_findcare():
        go(page, '/patient/find-care')
        total = page.get_by_test_id('fc-card').count()
        go(page, '/patient/find-care?cat=lab')
        labs = page.get_by_test_id('fc-card').count()
        must(0 < labs < total, f'category filter: {labs} of {total}')
        must(page.get_by_test_id('fc-card').get_by_role('link', name='Book a visit').count() == 0, 'lab results offer a doctor visit')
        must(page.get_by_test_id('fc-card').get_by_role('link', name='Book a test').count() >= 1, 'lab results lack Book a test')
        page.get_by_label('Search facility, doctor or specialty').fill('Nile')
        page.wait_for_timeout(250)
        n = page.get_by_test_id('fc-card').count()
        must(n >= 1 and 'q=Nile' in page.url and 'cat=lab' in page.url, f'search not applied / not in URL: {page.url}')
        page.get_by_role('link', name='View facility').first.click()
        page.wait_for_url('**/patient/providers/**')
        page.go_back(); page.wait_for_load_state('networkidle'); page.wait_for_timeout(300)
        must(page.get_by_label('Search facility, doctor or specialty').input_value() == 'Nile', 'search lost after Back')
        must(page.get_by_test_id('fc-card').count() == n, 'results changed after Back')
        # specialty search matches doctors and specialties
        go(page, '/patient/find-care?q=dermatology')
        must(page.get_by_test_id('fc-card').count() >= 1, 'specialty text search finds nothing')
        snap(page, 'find-care__filtered__en__1440')
        return {'total': total, 'labs': labs, 'nile_labs': n}
    check('2 · Find care: type filter, search and URL-kept filters survive opening a provider and going Back', t_findcare)

    def t_noresults():
        go(page, '/patient/find-care?cat=lab')
        page.get_by_label('Search facility, doctor or specialty').fill('zzzqqq')
        page.wait_for_timeout(250)
        empty = page.get_by_test_id('fc-empty')
        must(empty.is_visible() and 'No facilities match' in empty.inner_text(), 'no empty state')
        snap(page, 'find-care__no-results__en__1440')
        page.get_by_role('button', name=re.compile('Remove filter .zzzqqq')).click()
        page.wait_for_timeout(200)
        must(page.get_by_test_id('fc-card').count() > 0, 'removing the search chip did not restore results')
        page.get_by_label('Search facility, doctor or specialty').fill('zzzqqq')
        page.get_by_role('button', name='Clear all filters').click()
        page.wait_for_timeout(200)
        must(page.url.rstrip('/').endswith('/patient/find-care'), f'filters not cleared: {page.url}')
        return 'ok'
    check('3 · no-results state explains why and offers per-filter removal and Clear all', t_noresults)

    # ---- 4/5: provider and doctor context ---------------------------------------------------------------
    def t_provider_ctx():
        go(page, '/patient/providers/pr1')
        page.locator('.pp-hero').get_by_role('link', name='Book a visit').click()
        page.wait_for_url('**/patient/book?provider=pr1')
        page.get_by_test_id('step-doctor').wait_for()
        must(PROV['pr1']['name'] in page.get_by_test_id('step-doctor').inner_text(), 'doctor step does not name the provider')
        must('Provider ✓' in page.locator('nav[aria-label="Booking steps"]').inner_text(), 'provider step not marked done')
        snap(page, 'book__doctor-step__en__1440')
        return 'ok'
    check('4 · provider context carries into booking (provider step skipped, provider named)', t_provider_ctx)

    def t_doctor_ctx():
        go(page, '/patient/providers/pr1')
        card = page.locator('.doc-card').first
        name = card.locator('b').first.inner_text()
        card.click()
        page.wait_for_url('**/patient/book?provider=pr1&doctor=**')
        page.get_by_test_id('step-visit').wait_for()
        must(name in page.get_by_test_id('step-visit').inner_text(), 'visit step does not name the doctor')
        steps = page.locator('nav[aria-label="Booking steps"]').inner_text()
        must('Provider ✓' in steps and 'Doctor ✓' in steps, f'steps not done: {steps}')
        page.get_by_role('button', name='Continue to next step').click()
        must(name in page.locator('.tp-title').inner_text(), 'picker does not name the doctor')
        return {'doctor': name}
    check('5 · doctor context carries into booking (provider and doctor pre-filled, named in each step)', t_doctor_ctx)

    # ---- 6: laboratory ------------------------------------------------------------------------------------
    def t_lab():
        go(page, '/patient/providers/pr4')
        must(page.get_by_role('tab', name=re.compile('Tests')).get_attribute('aria-selected') == 'true', 'lab profile does not open on Tests')
        snap(page, 'provider-lab-tests__en__1440')
        row = page.get_by_test_id('lab-tests').locator('a').first
        test = row.locator('b').inner_text()
        row.click()
        page.wait_for_url('**/patient/book?provider=pr4&test=**')
        steps = page.locator('nav[aria-label="Booking steps"]').inner_text()
        must('Doctor' not in steps and 'Test ✓' in steps, f'lab steps wrong: {steps}')
        must(test in page.locator('.tp-title').inner_text(), 'picker does not name the test')
        must(page.locator('.tp select[aria-label="Branch"]').count() == 1, 'no branch selector for lab')
        picker_pick(page)
        page.locator('.tp-bar').get_by_role('button').click()
        page.get_by_test_id('step-review').wait_for()
        ledger = page.get_by_test_id('review-ledger').inner_text()
        must(test in ledger and 'Confirmed by the lab' in ledger and 'Doctor' not in ledger, 'lab review wrong')
        before = len(mine(page))
        page.get_by_test_id('booking-submit').click()
        page.get_by_test_id('booking-result').wait_for()
        rec = [a for a in mine(page) if a['id'] == page.get_by_test_id('booking-ref').inner_text()]
        must(len(mine(page)) == before + 1 and rec, 'lab request not saved once')
        r = rec[0]
        must(r['kind'] == 'lab' and r['doctorId'] is None and r['serviceName'] == test and r['status'] == 'Pending', f'lab record wrong: {r}')
        run['lab'] = r
        snap(page, 'book__lab-result__en__1440')
        return {'id': r['id'], 'test': test, 'branch': r['branch']}
    check('6 · lab booking is test-first: no doctor step, branch-level slots, saved with no doctor', t_lab)

    # ---- 7/8/9: picker rules -----------------------------------------------------------------------------
    def t_dependent():
        multi = next(pid for pid, pv in PROV.items() if pv['category'] != 'lab' and pv.get('status', 'Active') == 'Active' and sum(1 for d in DOC.values() if d['providerId'] == pid) >= 2)
        go(page, f'/patient/book?provider={multi}')
        docs = page.get_by_test_id('step-doctor').locator('button.opt')
        docs.nth(0).click()
        page.wait_for_timeout(150)
        if page.get_by_test_id('step-visit').count():
            page.get_by_role('button', name='Continue to next step').click()
        picker_pick(page)
        must('No time chosen' not in page.locator('.tp-bar').inner_text(), 'time not selected')
        page.locator('nav[aria-label="Booking steps"]').get_by_role('button', name=re.compile('Doctor')).click()
        allchip = page.get_by_test_id('step-doctor').get_by_role('tab', name='All', exact=True)
        if allchip.count():  # hospital: department-first, the chosen doctor's department is pre-selected
            allchip.click()
        docs.nth(1).click()
        page.wait_for_timeout(150)
        if page.get_by_test_id('step-visit').count():
            page.get_by_role('button', name='Continue to next step').click()
        must('No time chosen' in page.locator('.tp-bar').inner_text(), 'time kept after changing the doctor')
        must(page.locator('.tp-bar').get_by_role('button').is_disabled(), 'continue enabled after doctor change')
        # changing the provider clears the doctor
        page.locator('nav[aria-label="Booking steps"]').get_by_role('button', name=re.compile('Provider')).click()
        page.get_by_test_id('step-provider').locator('button.opt', has_text=PROV['pr4']['name']).click()
        page.get_by_test_id('step-test').wait_for()
        must('Doctor' not in page.locator('nav[aria-label="Booking steps"]').inner_text(), 'doctor kept for a lab')
        return {'provider': multi}
    check('7 · changing the doctor clears the chosen time; switching to a lab drops the doctor step', t_dependent)

    def t_invalid_slots():
        # Another patient's pending request holds d1's next free slot: the picker must show it as taken.
        held = page.evaluate("""async (k) => {
            const b = await import('/src/services/bookingService.js'); const sl = await import('/src/utils/slots.js');
            const pv = await import('/src/data/mockProviders.js'); const dt = await import('/src/utils/dates.js');
            const s = JSON.parse(localStorage.getItem(k));
            const n = b.nextFree(s, { kind: 'doctor', doctorId: 'd1' }, { today: sl.TODAY, now: dt.nowTime(), providers: pv.providers });
            s.appointments.push({ id: 'APT-E2E-HOLD', patientId: 'P-1001', providerId: 'pr1', doctorId: 'd1', branch: 'x', date: n.date, time: n.time, visit: 'In-person', status: 'Pending' });
            localStorage.setItem(k, JSON.stringify(s)); return n }""", KEY)
        go(page, '/patient/book?doctor=d1')
        page.get_by_role('button', name='Continue to Next Step').click()
        page.locator('.tp').wait_for()
        pressed = page.locator('.tp-days button[aria-pressed=true]').get_attribute('aria-label')
        btn = page.locator('.tp-slots button', has_text=held['time']).first
        on_day = btn.count() > 0
        if on_day:
            must(btn.is_disabled() and 'booked' in (btn.get_attribute('aria-label') or ''), f'held slot {held} is selectable')
        nofree = page.locator('.tp-days button[aria-label*="no free slots"]')
        for i in range(nofree.count()):
            must(nofree.nth(i).is_disabled(), 'a day with no free slots is selectable')
        outside = page.locator('.tp-days button[aria-label*="past"], .tp-days button[aria-label*="outside"]')
        for i in range(outside.count()):
            must(outside.nth(i).is_disabled(), 'a past / out-of-range day is selectable')
        snap(page, 'book__time-step__en__1440')
        s = state(page); s['appointments'] = [a for a in s['appointments'] if a['id'] != 'APT-E2E-HOLD']; put_state(page, s)
        return {'held': held, 'held_on_landing_day': on_day, 'landing': pressed, 'disabled_days': nofree.count() + outside.count()}
    check('8 · taken, past and no-slot days/times cannot be selected', t_invalid_slots)

    def t_date_change():
        go(page, '/patient/book?doctor=d1')
        page.get_by_role('button', name='Continue to Next Step').click()
        picker_pick(page)
        days = page.locator('.tp-days button:not([disabled]):not([aria-pressed=true])')
        if days.count() == 0:
            page.locator('.tp-pg').nth(1).click()
            days = page.locator('.tp-days button:not([disabled]):not([aria-pressed=true])')
        must(days.count() > 0, 'no other day to pick')
        days.first.click()
        page.wait_for_timeout(150)
        must('No time chosen' in page.locator('.tp-bar').inner_text(), 'time kept after changing the date')
        must(page.locator('.tp-bar').get_by_role('button').is_disabled(), 'continue enabled after date change')
        return 'ok'
    check('9 · changing the date clears the selected time', t_date_change)

    # ---- 10/11/12/14: review, submit once, request visible, never "confirmed" -------------------------
    def t_review_submit():
        sign_in(page, 'patient')
        go(page, '/patient/book?doctor=d1')
        page.get_by_role('button', name='Continue to Next Step').click()
        t = picker_pick(page, 1)
        page.locator('.tp-bar').get_by_role('button').click()
        page.get_by_test_id('step-review').wait_for()
        ledger = page.get_by_test_id('review-ledger').inner_text()
        d1 = DOC['d1']
        for want in [PROV['pr1']['name'], d1['name'], t, 'In-person', f"EGP {d1['fee']}"]:
            must(want in ledger, f'review lacks {want!r}')
        # Change from review returns to the time step and back
        page.get_by_role('button', name='Change Date & time').click()
        page.locator('.tp').wait_for()
        must(t in page.locator('.tp-bar').inner_text(), 'time lost when editing from review')
        page.locator('.tp-bar').get_by_role('button').click()
        page.get_by_test_id('step-review').wait_for()
        snap(page, 'book__review__en__1440')
        before = [a['id'] for a in mine(page)]
        page.get_by_test_id('booking-submit').evaluate("b => { b.click(); b.click(); b.click(); }")
        page.get_by_test_id('booking-result').wait_for()
        page.wait_for_timeout(300)
        new = [a for a in mine(page) if a['id'] not in before]
        must(len(new) == 1, f'expected 1 new request, got {len(new)}')
        r = new[0]
        must(r['status'] == 'Pending' and r['source'] == 'patient-app' and r['time'] == t and r['doctorId'] == 'd1', f'bad record {r}')
        res = page.get_by_test_id('booking-result').inner_text()
        must(r['id'] in res and 'Not confirmed yet' in res and 'handed to the front desk' in res and 'No message, call or notification is sent' in res, 'result wording')
        must(page.get_by_test_id('booking-result').locator('.badge.confirmed').count() == 0, 'result shows a Confirmed chip')
        snap(page, 'book__result__en__1440')
        run['doc'] = r
        return {'id': r['id'], 'date': r['date'], 'time': t}
    check('10/11/14 · review shows every choice; triple submit saves ONE Pending request; result is not presented as confirmed', t_review_submit)

    def t_in_patient_views():
        r = run['doc']
        go(page, '/patient/appointments?tab=requests')
        cards = page.locator('.appt-card[data-status="Pending"]')
        must(cards.count() >= 1 and DOC['d1']['name'] in cards.first.inner_text() + cards.last.inner_text(), 'request not under Requests')
        must('Pending · front desk to confirm' in page.locator('.appt-cards').inner_text(), 'pending wording missing')
        go(page, '/patient/appointments')
        must(page.locator('.appt-card[data-status="Pending"]').count() == 0, 'pending shown under Upcoming')
        go(page, f"/patient/appointments?tab=requests&open={r['id']}")
        det = page.get_by_test_id('appt-details').inner_text()
        must(r['id'] in det and 'Not confirmed yet' in det and 'Requested in the patient app' in det, 'details lack reference/status/history')
        snap(page, 'appointments__request-details__en__1440', full=False)
        page.keyboard.press('Escape')
        go(page, '/patient')
        must(page.get_by_test_id('dash-pending').is_visible(), 'dashboard does not list pending requests')
        go(page, '/patient/appointments?tab=requests')
        snap(page, 'appointments__requests__en__1440')
        return 'ok'
    check('12/14 · the request appears under Requests (not Upcoming), in details with history, and on the dashboard', t_in_patient_views)

    # ---- 13: cross-portal (reception of the SAME provider) ----------------------------------------------
    def t_cross_portal():
        r, lab = run['doc'], run['lab']
        sign_in(page, 'reception')
        go(page, '/reception')
        must(page.get_by_test_id('desk-pending').is_visible(), 'reception does not see pending requests')
        page.get_by_role('button', name=re.compile('Show the next request')).click()
        page.wait_for_timeout(250)
        board = page.locator('table.cards')
        must(r['encounter'] in board.inner_text() and 'Patient app' in board.inner_text(), 'request row missing at pr1 reception')
        snap(page, 'reception__pending-request__en__1440')
        # the pr4 lab request never appears at pr1
        page.fill('input[aria-label="Day"]', lab['date'])
        page.wait_for_timeout(200)
        must(lab['encounter'] not in page.locator('main').inner_text(), 'pr4 lab request visible at pr1 reception')
        page.fill('input[aria-label="Day"]', r['date'])
        page.wait_for_timeout(200)
        row = board.locator('tr', has_text=r['encounter'])
        row.get_by_role('button', name='Confirm request').click()
        page.wait_for_timeout(250)
        rec = [a for a in state(page)['appointments'] if a['id'] == r['id']][0]
        must(rec['status'] == 'Confirmed' and rec['history'][-1]['status'] == 'Confirmed', 'not confirmed by front desk')
        sign_in(page, 'patient')
        go(page, '/patient/appointments')
        must(page.locator('.appt-card[data-status="Confirmed"]', has_text=DOC['d1']['name']).count() >= 1, 'confirmed visit not under Upcoming for the patient')
        return {'confirmed': r['id'], 'by': rec['history'][-1]['by']}
    check('13 · pr1 reception sees and confirms the pr1 request (pr4 lab request not visible); patient sees it Confirmed', t_cross_portal)

    # ---- 15: cancel / withdraw ------------------------------------------------------------------------------
    def t_cancel():
        lab = run['lab']
        go(page, '/patient/appointments?tab=requests')
        card = page.locator('.appt-card', has_text=lab['serviceName'])
        card.get_by_role('button', name='Withdraw…').click()
        dlg = page.get_by_role('dialog')
        dlg.get_by_role('button', name='Withdraw request').click()
        must(dlg.locator('.field-err').is_visible(), 'no reason error')
        must([a for a in mine(page) if a['id'] == lab['id']][0]['status'] == 'Pending', 'withdrawn without a reason')
        dlg.locator('select').select_option('cant-attend')
        snap(page, 'appointments__withdraw-dialog__en__1440', full=False)
        dlg.get_by_role('button', name='Withdraw request').click()
        page.wait_for_timeout(250)
        rec = [a for a in mine(page) if a['id'] == lab['id']][0]
        must(rec['status'] == 'Cancelled' and rec['cancelReason'] == 'cant-attend', 'not cancelled with reason')
        must('Request withdrawn' in page.locator('main').inner_text(), 'no outcome feedback')
        must(page.locator('.appt-card', has_text=lab['serviceName']).count() == 0, 'still under Requests')
        page.get_by_role('tab', name=re.compile('Cancelled')).click()
        must(page.locator('.appt-card', has_text=lab['serviceName']).count() == 1, 'not under Cancelled')
        go(page, '/patient')
        must(lab['serviceName'] not in page.locator('main').inner_text(), 'cancelled lab still on the dashboard')
        # the original e2e cancel dialog for a confirmed visit still offers both buttons
        go(page, '/patient/appointments')
        page.get_by_role('button', name='Cancel…').first.click()
        dlg = page.get_by_role('dialog')
        must(dlg.get_by_role('button', name='Cancel appointment').is_visible(), 'cancel button')
        dlg.get_by_role('button', name='Keep appointment').click()
        return {'withdrawn': lab['id']}
    check('15 · withdraw/cancel needs a reason and updates Requests, Cancelled and the dashboard', t_cancel)

    # ---- 16: reschedule ---------------------------------------------------------------------------------------
    def t_reschedule():
        r = run['doc']
        go(page, '/patient/appointments')
        card = page.locator('.appt-card[data-status="Confirmed"]', has_text=r['time']).filter(has_text=DOC['d1']['name']).first
        card.get_by_role('button', name='Reschedule…').click()
        dlg = page.get_by_role('dialog')
        dlg.locator('.tp').wait_for()
        cur = dlg.locator('.tp-slots button', has_text=r['time']).first
        must(cur.is_enabled(), 'current slot should be shown as the patient own slot')
        cur.click()
        dlg.get_by_role('button', name='Request this time').click()
        must('That is your current time' in dlg.inner_text(), 'same slot accepted')
        other = dlg.locator('.tp-slots button:not([disabled])').filter(has_not_text=r['time']).first
        nt = other.inner_text().strip()
        other.click()
        snap(page, 'appointments__reschedule__en__1440', full=False)
        dlg.get_by_role('button', name='Request this time').click()
        page.wait_for_timeout(300)
        rec = [a for a in mine(page) if a['id'] == r['id']][0]
        must(rec['status'] == 'Pending' and rec['time'] == nt and rec['rescheduledFrom']['time'] == r['time'] and rec['rescheduledFrom']['status'] == 'Confirmed', f'bad reschedule {rec}')
        must('tab=requests' in page.url and 'New time requested' in page.locator('main').inner_text(), 'no feedback / wrong tab')
        return {'from': r['time'], 'to': nt}
    check('16 · reschedule rejects the same slot, accepts a free one and returns the visit to Pending', t_reschedule)

    # ---- 17: dashboard / appointments / assistant agree ------------------------------------------------------
    def t_consistent():
        up = upcoming(page)
        go(page, '/patient/appointments')
        segs = page.locator('.seg').inner_text()
        nu = int(re.search(r'Upcoming\s+(\d+)', segs).group(1)); nr = int(re.search(r'Requests\s+(\d+)', segs).group(1))
        must(nu + nr == len(up), f'tabs {nu}+{nr} != state {len(up)}')
        go(page, '/patient')
        nxt = up[0]
        who = DOC[nxt['doctorId']]['name'] if nxt.get('doctorId') else nxt['serviceName']
        must(who in page.get_by_test_id('dash-next').inner_text(), 'dashboard next differs')
        go(page, '/patient/assistant')
        txt = send(page, 'show my appointments').inner_text()
        must(f'{len(up)} upcoming' in txt and f"{nr} pending" in txt, f'assistant counts differ: {txt[:200]}')
        if nxt['status'] == 'Pending':
            must('not confirmed' in txt, 'assistant presents a pending request as confirmed')
        return {'upcoming': nu, 'requests': nr, 'assistant': txt[:160]}
    check('17 · dashboard, appointment tabs and assistant reply agree on the same appointments', t_consistent)

    # ---- 18: Phase 2A still works (front-desk request reaches the dashboard) ---------------------------------
    def t_2a():
        go(page, '/patient/assistant')
        m = send(page, 'Ask the front desk for help')
        m.locator('[data-testid="esc-open"]').click()
        form = page.locator('[data-testid="esc-form"]')
        form.locator('select').nth(1).select_option('booking')
        form.locator('[data-testid="esc-submit"]').click()
        page.wait_for_timeout(300)
        e = [x for x in state(page).get('escalations', []) if x['patientId'] == 'P-1002' and x['status'] != 'Resolved']
        must(len(e) == 1, 'escalation not created once')
        go(page, '/patient')
        row = page.get_by_test_id('dash-escalation')
        must(row.count() == 1 and e[0]['ref'] in row.inner_text() and 'Open' in row.inner_text(), 'dashboard does not show the front-desk request status')
        snap(page, 'patient-dashboard__waiting__en__1440')
        return {'ref': e[0]['ref']}
    check('18 · Phase 2A escalation still works and its status is now discoverable on the dashboard', t_2a)

    # ---- 19: six portals ---------------------------------------------------------------------------------------
    def t_portals():
        out = {}
        for role in ['patient', 'doctor', 'reception', 'provider', 'lab', 'admin']:
            sign_in(page, role)
            go(page, '/' + role)
            must(page.locator('[data-testid="error-boundary"]').count() == 0, f'{role} crashed')
            must('/login' not in page.url and page.locator('h1').count() > 0, f'{role} portal not reachable')
            out[role] = page.inner_text('h1')[:50]
        return out
    check('19 · all six portals open for their demo roles', t_portals)

    # ---- 20/21: responsive + Arabic -------------------------------------------------------------------------------
    PAGES = [('patient-dashboard', '/patient'), ('find-care', '/patient/find-care'), ('provider-lab', '/patient/providers/pr4'),
             ('book-time', '/patient/book?doctor=d1'), ('appointments-requests', '/patient/appointments?tab=requests')]

    def shoot_all(pg, w, lang):
        res = {}
        for name, path in PAGES:
            pg.evaluate("""([user, lang, k]) => { let s = JSON.parse(localStorage.getItem(k) || '{}'); s.user = user; s.token = 'mock-jwt-token-patient'; s.lang = lang; localStorage.setItem(k, JSON.stringify(s)); }""", [acc['patient'], lang, KEY])
            go(pg, path)
            if name == 'book-time':
                b = pg.locator('[data-testid="step-visit"] .row button').last
                if b.count():
                    b.click(); pg.wait_for_timeout(200)
            ov = overflow(pg)
            d = pg.evaluate("document.querySelector('[dir]')?.getAttribute('dir')")
            must(ov <= 0, f'{name} {lang} {w}px overflows by {ov}px')
            if lang == 'ar':
                must(d == 'rtl', f'{name} not RTL in Arabic')
            snap(pg, f'{name}__{lang}__{w}')
            res[name] = ov
        return res

    def t_mobile():
        c2, m = new_page(390, 844)
        go(m, '/login')
        put_state(m, state(page))
        out = {lang: shoot_all(m, 390, lang) for lang in ['en', 'ar']}
        # Arabic labels on the booking time step use Western numerals
        m.evaluate("""([user, k]) => { let s = JSON.parse(localStorage.getItem(k) || '{}'); s.user = user; s.lang = 'ar'; localStorage.setItem(k, JSON.stringify(s)); }""", [acc['patient'], KEY])
        go(m, '/patient/book?doctor=d1')
        m.locator('[data-testid="step-visit"] .row button').last.click()
        nums = m.locator('.tp-num').all_inner_texts()
        must(nums and all(re.fullmatch(r'\d{1,2}', x.strip()) for x in nums), f'non-Western digits {nums}')
        c2.close()
        return out
    check('20/21 · patient journey at 390 px in English and Arabic: no overflow, RTL, Western numerals', t_mobile)

    def t_desktop_ar():
        return shoot_all(page, 1440, 'ar')
    check('20/21 · patient journey at 1440 px in Arabic: no overflow, RTL', t_desktop_ar)

    br.close()

unexpected = [e for e in errors if 'mm-test-crash' not in e[0]]
report = {
    'base': BASE,
    'passed': sum(r['ok'] for r in results),
    'failed': sum(not r['ok'] for r in results),
    'results': results,
    'console_errors_total': len(errors),
    'console_errors_unexpected': unexpected[:20],
    'screenshots': shots
}
json.dump(report, open(os.path.join(OUT, 'phase2b1-e2e-report.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(f"\n=== {report['passed']} passed, {report['failed']} failed; console errors: {len(errors)} total, {len(unexpected)} unexpected ===")
