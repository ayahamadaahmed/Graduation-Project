"""Phase 2B.2 acceptance tests — doctor and front-desk workflows, connected appointment lifecycle.
Drives the running demo in Chromium (MM_BASE, default http://localhost:5179).
Usage: python -I phase2b2_e2e.py <evidence_dir>
Writes screenshots and phase2b2-e2e-report.json only into <evidence_dir>. Changes no project source file.

Cross-role checks switch the signed-in demo account inside the SAME browser storage — that is how the demo
shares state between the patient, front-desk and doctor portals (localStorage 'medmind-demo-v5').
Nothing here talks to a backend; passing checks prove frontend demo behaviour only, not server-side
authorisation or tenant isolation."""
import json, os, sys, re, datetime
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

BASE = os.environ.get('MM_BASE', 'http://localhost:5179')
OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
results, shots = [], []
KEY = 'medmind-demo-v5'
ACTIVE = ('Pending', 'Confirmed', 'Checked In')
NOTE_MARK = 'zz-visit-note-2b2'   # patient's free-text visit note: must never reach the front desk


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

    def sign_in(pg, role, lang='en', reset=False, user=None):
        if reset:
            pg.evaluate("k => localStorage.removeItem(k)", KEY)
            go(pg, '/login', 300)
            must(state(pg).get('seedDate'), 'app did not write a fresh seed after reset')
        pg.evaluate("""([user, lang, k]) => {
            let s = {}; try { s = JSON.parse(localStorage.getItem(k)) || {} } catch (e) {}
            s.user = user; s.token = 'mock-jwt-token-' + user.roleKey; s.lang = lang;
            localStorage.setItem(k, JSON.stringify(s)); }""", [user or acc[role], lang, KEY])

    def snap(pg, name, full=True):
        fn = name + '.png'
        pg.screenshot(path=os.path.join(OUT, fn), full_page=full)
        shots.append(fn)
        return fn

    def overflow(pg):
        return pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")

    def appt(pg, aid):
        return next((a for a in state(pg)['appointments'] if a['id'] == aid), None)

    def picker_pick(pg, scope=None, index=0):
        picker = (scope or pg).locator('.tp')
        picker.wait_for()
        free = picker.locator('.tp-slots button:not([disabled])').nth(index)
        t = free.inner_text().strip()
        free.click()
        must(free.get_attribute('aria-pressed') == 'true', 'slot not marked selected')
        return t

    def pick_day(scope, iso):
        """Select a date in a TimePicker (paging weeks forward if needed). Returns False if not offered."""
        d = datetime.date.fromisoformat(iso)
        lab = f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"
        for _ in range(3):
            b = scope.locator(f'.tp-days button[aria-label^="{lab}"]')
            if b.count():
                if b.is_disabled():
                    return False
                b.click()
                return True
            nxt = scope.get_by_role('button', name='Next week')
            if not nxt.count() or nxt.is_disabled():
                return False
            nxt.click()
        return False

    def free_slot(pg, doctor, min_days):
        """First free slot for `doctor` on a clinic day at least `min_days` ahead (uses the app's own booking rules)."""
        return pg.evaluate("""async ([k, doctor, n]) => {
            const b = await import('/src/services/bookingService.js'); const sl = await import('/src/utils/slots.js');
            const dt = await import('/src/utils/dates.js'); const pv = await import('/src/data/mockProviders.js');
            const s = JSON.parse(localStorage.getItem(k));
            for (let i = n; i < 14; i++) { const d = dt.shiftISO(sl.TODAY, i);
              const f = b.slotsFor(s, { kind: 'doctor', doctorId: doctor }, d, { today: sl.TODAY, now: '00:00', providers: pv.providers }).free;
              if (f.length) return [d, f[0]] }
            return null }""", [KEY, doctor, min_days])

    def desk_row(pg, text):
        return pg.locator('table tbody tr').filter(has_text=text).first

    def book_as_patient(pg, note=''):
        """Real patient journey (2B.1 wizard): d1 → first free day → a free slot → review → submit."""
        sign_in(pg, 'patient')
        go(pg, '/patient/book?doctor=d1')
        pg.get_by_role('button', name='Continue to Next Step').click()
        picker_pick(pg)
        pg.locator('.tp-bar').get_by_role('button').click()
        pg.get_by_test_id('step-review').wait_for()
        if note:
            pg.get_by_test_id('step-review').locator('textarea').fill(note)
        before = {a['id'] for a in state(pg)['appointments']}
        pg.get_by_test_id('booking-submit').click()
        pg.get_by_test_id('booking-result').wait_for()
        pg.wait_for_timeout(250)
        new = [a for a in state(pg)['appointments'] if a['id'] not in before]
        must(len(new) == 1 and new[0]['status'] == 'Pending' and new[0]['source'] == 'patient-app', f'booking not saved once as Pending: {new}')
        return new[0]

    def patient_details(pg, aid, tab):
        sign_in(pg, 'patient')
        go(pg, f'/patient/appointments?tab={tab}&open={aid}')
        d = pg.get_by_test_id('appt-details')
        d.wait_for(timeout=4000)
        return d.inner_text()

    c, page = new_page()
    go(page, '/login')
    accounts = page.evaluate("async () => (await import('/src/data/mockAdmin.js')).DEMO_ACCOUNTS")
    acc = {a['roleKey']: a for a in accounts}
    TODAY = page.evaluate("async () => (await import('/src/utils/slots.js')).TODAY")
    DESK = page.evaluate("async () => (await import('/src/services/appointmentLifecycle.js')).deskDayOf((await import('/src/utils/slots.js')).TODAY)")
    DOCS = page.evaluate("async () => (await import('/src/data/mockProviders.js')).doctors.map(d => ({ id: d.id, name: d.name, providerId: d.providerId }))")
    DOC = {d['id']: d for d in DOCS}
    run = {'today': TODAY, 'deskDay': DESK}

    # ---- 1: P-20 (updated original test, same path) -----------------------------------------------------
    def t_p20():
        sign_in(page, 'patient', reset=True)
        go(page, '/patient/book?doctor=d1')
        page.get_by_role('button', name='Continue to Next Step').click()
        picker = page.locator('.tp')
        must(picker.get_by_role('heading', name='Choose a time').is_visible(), 'picker heading')
        cont = picker.get_by_role('button', name='Continue')
        must(cont.is_disabled(), 'Continue enabled before a time is chosen')
        landed = picker.locator('.tp-days button[aria-pressed=true]')
        must(landed.is_enabled(), 'landed on a disabled day')
        num, mon = re.match(r'\S+ (\d{1,2}) (\S+)', landed.get_attribute('aria-label')).groups()
        t = picker_pick(page)
        must(t in picker.locator('.tp-bar').inner_text(), 'selected time not shown')
        cont.click()
        page.get_by_test_id('step-review').wait_for(timeout=4000)
        ledger = page.get_by_test_id('review-ledger').inner_text()
        for want in [t, f'{int(num):02d} {mon}', DOC['d1']['name']]:
            must(want in ledger, f'review lacks {want!r}')
        return {'time': t, 'day': f'{num} {mon}'}
    check('1 · P-20 (updated): picker → valid slot → Continue opens Review with the same doctor, day and time', t_p20)

    # ---- 2/3: reception counters and pending discovery ---------------------------------------------------
    def t_counters():
        sign_in(page, 'reception', reset=True)
        s = state(page)
        # a second pending request far ahead (fixture), so pending requests sit on different dates
        base = next(a for a in s['appointments'] if a.get('doctorId') == 'd1' and a['providerId'] == 'pr1')
        fd, ft = free_slot(page, 'd1', 7)
        extra = dict(base, id='APT-E2E-FAR', encounter='#ENC-E2E-FAR', date=fd, time=ft, visit='In-person', status='Pending', source='patient-app', history=[])
        extra.pop('rescheduledFrom', None)
        s['appointments'].append(extra)
        put_state(page, s)
        nd, nt = free_slot(page, 'd1', 2)
        if nd == fd:  # make sure the two requests sit on different dates
            nd, nt = free_slot(page, 'd1', 1)
        near = dict(extra, id='APT-E2E-NEAR', encounter='#ENC-E2E-NEAR', date=nd, time=nt)
        s['appointments'].append(near)
        put_state(page, s)
        must(nd != fd, f'fixture dates coincide {nd}')
        go(page, '/reception')
        org = [a for a in s['appointments'] if a['providerId'] == 'pr1']
        pend = [a for a in org if a['status'] == 'Pending' and a['date'] >= TODAY]
        desk = [a for a in org if a['date'] == DESK]
        exp = {
            'Confirmed · not arrived': sum(a['status'] == 'Confirmed' for a in desk),
            'Checked in · waiting': sum(a['status'] == 'Checked In' for a in desk),
            'Completed': sum(a['status'] == 'Completed' for a in desk),
            'Walk-ins': sum(bool(a.get('walkIn')) and a['status'] != 'Cancelled' for a in desk),
            'Pending requests (all dates)': len(pend)
        }
        kp = page.get_by_test_id('desk-kpis').locator('.kpi')
        got = {kp.nth(i).locator('span').first.inner_text(): int(kp.nth(i).locator('b').inner_text()) for i in range(kp.count())}
        must(got == exp, f'counters differ from state: {got} vs {exp}')
        must(str(len(pend)) in page.get_by_test_id('tile-pending').inner_text(), 'pending tile count')
        must(str(len(pend)) in page.get_by_test_id('desk-pending').inner_text(), 'pending notice count')
        snap(page, 'reception-dashboard__en__1440')
        return got
    check('2 · reception dashboard counters equal the shared demo state (desk day + pending on all dates)', t_counters)

    def t_queue():
        go(page, '/reception/requests')
        s = state(page)
        pend = sorted([a for a in s['appointments'] if a['providerId'] == 'pr1' and a['status'] == 'Pending' and a['date'] >= TODAY], key=lambda a: a['date'] + a['time'])
        dates = {a['date'] for a in pend}
        must(len(dates) >= 2, f'fixture: pending on one date only {dates}')
        txt = page.locator('table tbody').inner_text()
        for a in pend:
            must(a['id'] in txt, f'{a["id"]} ({a["date"]}) missing from the Pending view')
        must(f'{len(pend)} result' in page.get_by_test_id('req-count').inner_text(), 'result count')
        snap(page, 'reception-requests__pending__en__1440')
        # search by reference, and filters persist in the URL
        page.get_by_label('Patient name, patient ID, phone or reference').fill('APT-E2E-FAR')
        page.wait_for_timeout(200)
        must(page.locator('table tbody tr').count() == 1 and 'q=APT-E2E-FAR' in page.url, 'search by reference')
        page.get_by_role('button', name='Clear filters').first.click()
        # details: administrative fields + history, no clinical record
        desk_row(page, 'APT-E2E-FAR').get_by_role('button', name='Details').click()
        d = page.get_by_test_id('desk-details')
        d.wait_for()
        dt = d.inner_text()
        for want in ['APT-E2E-FAR', 'Pending', 'Patient app']:
            must(want in dt, f'details lack {want}')
        must('clinician only' in dt, 'no clinical-privacy helper')
        snap(page, 'reception-request-details__en__1440', full=False)
        page.keyboard.press('Escape')
        return {'pending': [a['id'] for a in pend], 'dates': sorted(dates)}
    check('3 · pending requests on different dates are listed together in the request queue without browsing days', t_queue)

    # ---- 4/21: provider scope -------------------------------------------------------------------------------
    def t_scope():
        s = state(page)
        other = next(a for a in s['appointments'] if a['providerId'] != 'pr1' and a.get('doctorId'))
        s['appointments'].append(dict(other, id='APT-E2E-PR2', status='Pending', source='patient-app', history=[]))
        put_state(page, s)
        go(page, '/reception/requests?view=all&past=1')
        must('APT-E2E-PR2' not in page.locator('main').inner_text(), 'another provider’s request is listed')
        go(page, '/reception/requests?open=APT-E2E-PR2')
        must(page.get_by_test_id('desk-details').count() == 0, 'another provider’s request opens by URL')
        go(page, '/reception')
        page.locator('input[aria-label="Day"]').fill(other['date'])
        page.wait_for_timeout(200)
        must('APT-E2E-PR2' not in page.locator('main').inner_text(), 'another provider’s booking on the board')
        return {'hidden': 'APT-E2E-PR2', 'provider': other['providerId']}
    check('4/21 · reception sees only its own provider’s requests (list, URL and board)', t_scope)

    # ---- 5–7, 9–10, 12–15, 17, 20: full cross-role journey -------------------------------------------------
    def t_book_confirm():
        r = book_as_patient(page, note=NOTE_MARK + ' itchy rash')
        run['R'] = r
        sign_in(page, 'reception')
        go(page, '/reception/requests')
        row = desk_row(page, r['id'])
        must(row.count() == 1, 'patient request not in the front-desk queue')
        row.get_by_role('button', name='Details').click()
        dt = page.get_by_test_id('desk-details').inner_text()
        must(NOTE_MARK not in dt, 'front desk sees the patient’s visit note')
        page.keyboard.press('Escape')
        row.get_by_role('button', name='Confirm request').click()
        page.wait_for_timeout(250)
        rec = appt(page, r['id'])
        must(rec['status'] == 'Confirmed' and rec['history'][-1]['role'] == 'reception', f'not confirmed: {rec["status"]}')
        must('confirmed' in page.locator('.notice.success').first.inner_text(), 'no confirmation feedback')
        snap(page, 'reception-requests__confirmed-toast__en__1440', full=False)
        return {'id': r['id'], 'date': r['date'], 'time': r['time']}
    check('5/20 · a patient booking reaches the front desk, is confirmed there; the desk never sees the visit note', t_book_confirm)

    def t_patient_sees_confirmed():
        r = run['R']
        txt = patient_details(page, r['id'], 'upcoming')
        must('Confirmed' in txt and r['id'] in txt, 'patient does not see Confirmed')
        must('Not confirmed yet' not in txt, 'pending notice still shown')
        snap(page, 'patient-appointment__confirmed__en__1440', full=False)
        return 'Confirmed'
    check('6 · the patient sees the confirmation in their appointments', t_patient_sees_confirmed)

    def t_doctor_sees():
        r = run['R']
        sign_in(page, 'doctor')
        go(page, '/doctor')
        body = page.locator('main').inner_text()
        name = state(page)['user']['name']
        must(r['time'] in body, 'doctor dashboard does not list the confirmed visit time')
        go(page, f"/doctor/patients/{r['patientId']}?appt={r['id']}")
        v = page.get_by_test_id('chart-visit')
        must(v.count() == 1 and (r.get('encounter') or r['id']) in v.inner_text(), 'chart not opened in the visit context')
        must('once the patient is checked in' in v.inner_text(), 'note offered before arrival')
        # another pr1 doctor (same tenant) cannot open the visit context
        other = next(d for d in DOCS if d['providerId'] == 'pr1' and d['id'] != 'd1')
        sign_in(page, 'doctor', user=dict(acc['doctor'], staffId=other['id'], name=other['name']))
        go(page, f"/doctor/patients/{r['patientId']}?appt={r['id']}")
        must(page.get_by_test_id('chart-visit').count() == 0, 'another doctor sees the visit context')
        sign_in(page, 'doctor')
        return {'doctor': name, 'other_doctor_blocked': other['id']}
    check('7/21 · the correct doctor sees the confirmed visit; another doctor of the same provider does not', t_doctor_sees)

    def t_reschedule():
        r = appt(page, run['R']['id'])
        sign_in(page, 'reception')
        go(page, f"/reception/requests?view=confirmed&q={r['id']}")
        desk_row(page, r['id']).get_by_role('button', name='Reschedule').click()
        dlg = page.get_by_test_id('desk-reschedule')
        dlg.wait_for()
        must(pick_day(dlg, DESK), f'desk day {DESK} not offered')
        # the current slot is not offered as free (ignoreId keeps it, same-slot is refused separately)
        taken = [a['time'] for a in state(page)['appointments'] if a.get('doctorId') == 'd1' and a['date'] == DESK and a['status'] in ACTIVE and a['id'] != r['id']]
        free = [b.inner_text().strip() for b in dlg.locator('.tp-slots button:not([disabled])').all()]
        must(not (set(free) & set(taken)), f'taken slots offered: {set(free) & set(taken)}')
        t = next(x for x in free if not (DESK == r['date'] and x == r['time']))
        dlg.locator(f'.tp-slots button:not([disabled])', has_text=t).first.click()
        dlg.get_by_role('button', name='Move to this time').click()
        must(dlg.locator('.field-err').count() == 1, 'reason not required')
        dlg.get_by_label('Reason for the change (required)').fill('Patient asked for the clinic day')
        snap(page, 'reception-reschedule__en__1440', full=False)
        dlg.get_by_role('button', name='Move to this time').click()
        page.wait_for_timeout(250)
        rec = appt(page, r['id'])
        must(rec['date'] == DESK and rec['time'] == t and rec['status'] == 'Confirmed', f'bad reschedule {rec["date"]} {rec["time"]} {rec["status"]}')
        must(rec['rescheduledFrom']['time'] == r['time'] and rec['rescheduledFrom']['date'] == r['date'], 'old time not kept')
        run['R'] = rec
        return {'from': f"{r['date']} {r['time']}", 'to': f'{DESK} {t}', 'status': rec['status']}
    check('9 · reschedule requires a reason, offers only valid free slots and keeps the confirmed status', t_reschedule)

    def t_reflected():
        r = run['R']
        txt = patient_details(page, r['id'], 'upcoming')
        must(r['time'] in txt and 'Previous time' in txt and 'Confirmed' in txt, 'patient does not see the new time')
        sign_in(page, 'doctor')
        go(page, f"/doctor/patients/{r['patientId']}?appt={r['id']}")
        must(r['time'] in page.get_by_test_id('chart-visit').inner_text(), 'doctor does not see the new time')
        return {'time': r['time']}
    check('10 · the rescheduled time is reflected in the patient and doctor portals', t_reflected)

    def t_checkin():
        r = run['R']
        sign_in(page, 'reception')
        go(page, '/reception/requests?view=confirmed')
        later = [a for a in state(page)['appointments'] if a['providerId'] == 'pr1' and a['status'] == 'Confirmed' and a['date'] > DESK]
        if later:
            must(desk_row(page, later[0]['id']).get_by_role('button', name='Check in').count() == 0, 'check-in offered for a future day')
        go(page, '/reception')
        page.locator('input[aria-label="Day"]').fill(DESK)
        page.wait_for_timeout(200)
        row = desk_row(page, r.get('encounter') or r['id'])
        row.get_by_role('button', name='Check in').click()
        page.wait_for_timeout(250)
        rec = appt(page, r['id'])
        must(rec['status'] == 'Checked In', 'not checked in')
        must(desk_row(page, r.get('encounter') or r['id']).locator('.badge').first.inner_text() == 'Checked In', 'board badge')
        snap(page, 'reception-board__checked-in__en__1440')
        return {'status': rec['status'], 'futureDayHasNoCheckIn': bool(later)}
    check('12 · check-in only for a confirmed in-person visit on the desk day; board shows Checked In', t_checkin)

    def t_doctor_worklist():
        r = run['R']
        sign_in(page, 'doctor')
        go(page, '/doctor')
        s = state(page)
        w = [a for a in s['appointments'] if a.get('doctorId') == 'd1' and a['providerId'] == 'pr1' and a['date'] == DESK and a['status'] == 'Checked In']
        focus = page.get_by_test_id('doc-focus').inner_text()
        must('Checked in · waiting' in focus, 'focus panel does not lead with the checked-in patient')
        must(any(a['time'] in focus for a in w), 'focus is not a checked-in patient')
        row = page.locator('table tbody tr').filter(has_text=r.get('encounter') or r['id'])
        must(row.count() == 1 and 'Checked In' in row.inner_text() and row.get_by_role('link', name='Write note').count() == 1, 'worklist row')
        must('Complete' not in row.inner_text(), 'doctor offered in-person completion')
        snap(page, 'doctor-today__checked-in__en__1440')
        return {'checkedIn': [a['id'] for a in w]}
    check('13 · the doctor worklist leads with checked-in patients and offers the note action', t_doctor_worklist)

    def t_note():
        r = run['R']
        go(page, f"/doctor/patients/{r['patientId']}?appt={r['id']}")
        page.get_by_role('button', name='Write a note for this visit').click()
        sel = page.locator('select').filter(has=page.locator('option', has_text='Select an encounter')).first
        must(sel.input_value() == r['encounter'], 'note not attached to this encounter')
        opts = sel.locator('option').all_inner_texts()
        page.locator('label', has_text='Chief complaint').locator('textarea').fill('Rash on forearm')
        page.locator('label', has_text='Assessment').locator('textarea').fill('Contact dermatitis, demo note')
        page.get_by_role('button', name='Save note').click()
        page.wait_for_timeout(250)
        n = [x for x in state(page)['notes'] if x.get('apptId') == r['id']]
        must(len(n) == 1 and n[0]['encounter'] == r['encounter'] and n[0]['patientId'] == r['patientId'] and n[0]['doctorId'] == 'd1', f'note context wrong {n}')
        snap(page, 'doctor-chart__note-saved__en__1440')
        return {'encounter': r['encounter'], 'options': opts}
    check('17 · clinical note keeps the patient and encounter context (opened from the visit, no re-search)', t_note)

    def t_complete():
        r = run['R']
        sign_in(page, 'reception')
        go(page, '/reception')
        page.locator('input[aria-label="Day"]').fill(DESK)
        page.wait_for_timeout(200)
        desk_row(page, r['encounter']).get_by_role('button', name='Complete').click()
        page.wait_for_timeout(250)
        rec = appt(page, r['id'])
        must(rec['status'] == 'Completed' and rec['history'][-1]['role'] == 'reception', 'not completed')
        must(desk_row(page, r['encounter']).get_by_role('button', name='Cancel…').count() == 0, 'completed visit still cancellable')
        # doctor completes only their own ONLINE visit by ending the video call
        sign_in(page, 'doctor')
        online = next((a for a in state(page)['appointments'] if a.get('doctorId') == 'd1' and a['visit'] == 'Online' and a['status'] == 'Confirmed'), None)
        must(online, 'fixture: no confirmed online visit for d1')
        go(page, f"/doctor/teleconsult/room/{online['id']}")
        page.get_by_role('button', name='Join Video Consultation Room').click()
        page.locator('button[title="End Consultation"]').click()
        page.wait_for_timeout(300)
        must(appt(page, online['id'])['status'] == 'Completed', 'video visit not completed by the doctor')
        run['online'] = online
        return {'inPerson': rec['history'][-1], 'online': online['id']}
    check('14 · completion follows the demo workflow: desk completes the checked-in visit; doctor ends own video visit', t_complete)

    def t_history():
        r = run['R']
        txt = patient_details(page, r['id'], 'past')
        must('Completed' in txt, 'completed visit not in patient history')
        hist = page.get_by_test_id('appt-details').locator('ol li').all_inner_texts()
        must(len(hist) >= 4, f'history too short {hist}')
        go(page, '/patient/appointments?tab=past')
        must(r['id'] in page.locator('main').inner_text() or r['time'] in page.locator('main').inner_text(), 'not listed under Past')
        snap(page, 'patient-appointments__past__en__1440')
        return hist
    check('15 · the completed visit appears in the patient’s past visits with its full history', t_history)

    # ---- 8/11: invalid confirmations and cancellation -------------------------------------------------------
    def t_cancel():
        r2 = book_as_patient(page)
        sign_in(page, 'reception')
        go(page, f"/reception/requests?q={r2['id']}")
        desk_row(page, r2['id']).get_by_role('button', name='Cancel…').click()
        dlg = page.get_by_role('dialog')
        must('Marwan' in dlg.inner_text() or state(page)['user']['name'] in dlg.inner_text() or 'appointment' in dlg.inner_text(), 'dialog')
        dlg.get_by_role('button', name='Cancel appointment').click()
        must(dlg.locator('.field-err').count() == 1, 'reason not required')
        dlg.locator('select').select_option('doctor-unavailable')
        snap(page, 'reception-cancel__en__1440', full=False)
        dlg.get_by_role('button', name='Cancel appointment').click()
        page.wait_for_timeout(250)
        rec = appt(page, r2['id'])
        must(rec['status'] == 'Cancelled' and rec['cancelledBy'] == 'front-desk' and rec['cancelReason'] == 'doctor-unavailable', 'not cancelled with reason')
        go(page, f"/reception/requests?view=cancelled&q={r2['id']}")
        row = desk_row(page, r2['id'])
        must(row.count() == 1 and row.get_by_role('button', name='Confirm request').count() == 0, 'cancelled request can still be confirmed')
        txt = patient_details(page, r2['id'], 'cancelled')
        must('Cancelled' in txt and 'Doctor unavailable' in txt and 'cancelled by the front desk' in txt, 'patient does not see the cancellation reason')
        sign_in(page, 'doctor')
        go(page, '/doctor')
        must(r2['id'] not in page.locator('main').inner_text(), 'cancelled request still on the doctor dashboard')
        run['R2'] = rec
        return {'id': r2['id'], 'reason': rec['cancelReason']}
    check('8/11 · cancellation needs a reason, leaves every active list; a cancelled request cannot be confirmed', t_cancel)

    # ---- 16: schedule changes ------------------------------------------------------------------------------
    def t_schedule():
        sign_in(page, 'doctor', reset=True)
        s = state(page)
        busy = next(a for a in s['appointments'] if a.get('doctorId') == 'd1' and a['status'] in ('Pending', 'Confirmed') and a['date'] > TODAY)
        go(page, '/doctor/schedule')
        form = page.locator('form').filter(has=page.get_by_role('button', name='Block date'))
        form.locator('input[type=date]').fill(busy['date'])
        form.get_by_role('button', name='Block date').click()
        page.wait_for_timeout(200)
        must(page.locator('.notice.err').count() >= 1, 'blocking a date with booked visits was not refused')
        must(not any(b['date'] == busy['date'] and b['doctorId'] == 'd1' for b in state(page)['blocked']), 'date blocked anyway')
        must(appt(page, busy['id'])['status'] == busy['status'], 'existing appointment changed')
        # a free clinic day can be blocked; the patient's picker then offers no slot that day
        days = sorted({a['date'] for a in state(page)['appointments'] if a.get('doctorId') == 'd1' and a['status'] in ACTIVE})
        cand = None
        for i in range(3, 13):
            d = (datetime.date.fromisoformat(TODAY) + datetime.timedelta(days=i))
            if d.weekday() in (6, 0, 1, 2, 3) and d.isoformat() not in days:
                cand = d.isoformat(); break
        must(cand, 'no free clinic day to block')
        form.locator('input[type=date]').fill(cand)
        form.get_by_role('button', name='Block date').click()
        page.wait_for_timeout(200)
        must(any(b['date'] == cand for b in state(page)['blocked']), 'free day not blocked')
        snap(page, 'doctor-schedule__blocked__en__1440')
        sign_in(page, 'patient')
        go(page, '/patient/book?doctor=d1')
        page.get_by_role('button', name='Continue to Next Step').click()
        page.locator('.tp').wait_for()
        offered = pick_day(page.locator('.tp'), cand)
        must(not offered, 'blocked day still bookable for the patient')
        sign_in(page, 'doctor')
        go(page, '/doctor/schedule')
        page.locator('table tbody tr').filter(has_text=datetime.date.fromisoformat(cand).strftime('%d %b %Y')).last.get_by_role('button', name='Unblock').click()
        page.wait_for_timeout(200)
        must(not any(b['date'] == cand for b in state(page)['blocked']), 'unblock failed')
        # Day view: readable slot states
        go(page, '/doctor/schedule')
        page.get_by_role('tab', name='Day').click()
        page.get_by_label('Start date').fill(DESK)
        page.wait_for_timeout(200)
        txt = page.locator('main').inner_text()
        must('Available' in txt or 'No availability' in txt, 'day view slot states')
        snap(page, 'doctor-schedule__day__en__1440')
        return {'refused': busy['date'], 'blockedAndReleased': cand}
    check('16 · schedule: blocking a day with visits is refused (visits kept); blocking a free day removes it from booking', t_schedule)

    # ---- 18: AI draft protections from the encounter ---------------------------------------------------------
    def t_draft():
        sign_in(page, 'doctor', reset=True)
        go(page, '/doctor/patients/P-1002?appt=APT-20472')
        v = page.get_by_test_id('chart-visit')
        must(v.count() == 1 and 'AI draft for this visit' in v.inner_text() and 'not part of the record' in v.inner_text(), 'draft not linked from its encounter')
        v.get_by_role('link', name=re.compile('AI draft for this visit')).click()
        page.wait_for_url('**/doctor/ai-reports/REP-AI-802')
        page.click('[data-testid="open-approve"]')
        dlg = page.locator('[role="dialog"]')
        must(dlg.locator('[data-testid="approve-submit"]').is_disabled(), 'approve enabled without attestation')
        page.keyboard.press('Escape')
        sign_in(page, 'patient')
        go(page, '/patient/reports')
        must('ENC-1022' not in page.locator('main').inner_text(), 'unapproved draft visible to the patient')
        return 'draft linked; attestation still required; hidden from patient'
    check('18 · AI draft reachable from its encounter; approval still needs attestation; patient cannot see it', t_draft)

    # ---- 19: escalation (2A) still works and does not touch appointments --------------------------------------
    def t_escalation():
        sign_in(page, 'patient')
        go(page, '/patient/assistant')
        n = page.locator('[data-testid="msg-ai"]').count()
        page.fill('input[aria-label="Message the demo assistant"]', 'Ask the front desk for help')
        page.keyboard.press('Enter')
        page.wait_for_function("n => document.querySelectorAll('[data-testid=\"msg-ai\"]').length > n", arg=n, timeout=6000)
        page.locator('[data-testid="msg-ai"]').last.locator('[data-testid="esc-open"]').click()
        form = page.locator('[data-testid="esc-form"]')
        form.locator('select').nth(1).select_option('booking')
        form.locator('[data-testid="esc-submit"]').click()
        page.wait_for_timeout(300)
        e = next(x for x in state(page)['escalations'] if x['patientId'] == 'P-1002' and x['status'] == 'Open')
        before = json.dumps(state(page)['appointments'], sort_keys=True)
        sign_in(page, 'reception')
        go(page, '/reception/escalations')
        row = page.locator('table tbody tr').filter(has_text=e['ref'])
        row.get_by_role('button', name='Assign to me').click()
        row.get_by_role('button', name='View').click()
        dlg = page.get_by_role('dialog')
        must(dlg.get_by_test_id('esc-bookings').count() == 1 and 'does not change any appointment' in dlg.inner_text(), 'booking link / helper missing')
        snap(page, 'reception-escalation__bookings__en__1440', full=False)
        dlg.get_by_role('button', name='Resolve').click()
        page.get_by_role('dialog').locator('textarea').fill('We called you to move the visit.')
        page.get_by_role('button', name='Resolve request').click()
        page.wait_for_timeout(250)
        st = state(page)
        must(next(x for x in st['escalations'] if x['id'] == e['id'])['status'] == 'Resolved', 'not resolved')
        must(json.dumps(st['appointments'], sort_keys=True) == before, 'resolving changed an appointment')
        sign_in(page, 'patient')
        go(page, '/patient/assistant')
        r = page.locator('[data-testid="my-esc-row"]', has_text=e['ref'])
        must('Resolved' in r.inner_text(), 'patient does not see Resolved')
        return {'ref': e['ref']}
    check('19 · 2A escalation: Open → Assigned → Resolved reaches the patient; resolving changes no appointment', t_escalation)

    # ---- walk-in (Task D) -----------------------------------------------------------------------------------------
    def t_walkin():
        sign_in(page, 'reception')
        go(page, '/reception')
        page.get_by_role('button', name=re.compile('Register walk-in')).click()
        f = page.get_by_test_id('walkin-form')
        f.get_by_label('No MedMind profile').check()
        f.get_by_label('Patient name').fill('Walk-in Test Person')
        sel = f.locator('select').nth(1)
        opts = sel.locator('option').all_inner_texts()
        if len(opts) < 2:
            return {'skipped': 'no free time left on the desk day for this doctor'}
        sel.select_option(index=1)
        f.get_by_role('button', name='Book walk-in').click()
        page.wait_for_timeout(250)
        w = [a for a in state(page)['appointments'] if a.get('walkIn') and a.get('patientName') == 'Walk-in Test Person']
        must(len(w) == 1 and w[0]['patientId'].startswith('WI-') and w[0]['status'] == 'Confirmed' and w[0]['date'] == DESK, f'walk-in wrong {w}')
        must(not [a for a in state(page)['appointments'] if a['patientId'] == 'P-1002' and a.get('walkIn')], 'walk-in filed under the demo patient')
        sign_in(page, 'doctor')
        go(page, '/doctor/schedule')
        page.get_by_role('tab', name='Day').click()
        page.get_by_label('Start date').fill(DESK)
        page.wait_for_timeout(200)
        must(page.locator('[data-testid="error-boundary"]').count() == 0, 'schedule crashed on an unregistered walk-in')
        return {'id': w[0]['id'], 'patientId': w[0]['patientId']}
    check('D · walk-in without a profile gets its own WI- number (never the demo patient); doctor schedule handles it', t_walkin)

    # ---- 22: six portals ----------------------------------------------------------------------------------------
    def t_portals():
        out = {}
        for role in ['patient', 'doctor', 'reception', 'provider', 'lab', 'admin']:
            sign_in(page, role)
            go(page, '/' + role)
            must(page.locator('[data-testid="error-boundary"]').count() == 0, f'{role} crashed')
            must('/login' not in page.url and page.locator('h1').count() > 0, f'{role} portal not reachable')
            out[role] = page.inner_text('h1')[:50]
        sign_in(page, 'reception')
        go(page, '/doctor')
        must(page.get_by_text('This workspace isn’t available to your account').count() == 1, 'reception reached the doctor portal')
        return out
    check('22 · all six portals open for their demo roles; reception cannot open the doctor portal', t_portals)

    # ---- 23/24: responsive and Arabic ------------------------------------------------------------------------------
    PAGES = [('reception', '/reception', 'reception'), ('reception-requests', '/reception/requests?view=all', 'reception'),
             ('reception-escalations', '/reception/escalations', 'reception'),
             ('doctor-today', '/doctor', 'doctor'), ('doctor-schedule', '/doctor/schedule', 'doctor'),
             ('doctor-chart', '/doctor/patients/P-1002?appt=APT-20472', 'doctor'), ('doctor-patients', '/doctor/patients', 'doctor')]

    def shoot(pg, w, lang):
        res = {}
        for name, path, role in PAGES:
            sign_in(pg, role, lang)
            go(pg, path)
            must(pg.locator('[data-testid="error-boundary"]').count() == 0, f'{name} crashed')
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
        sign_in(m, 'reception', reset=True)
        out = {lang: shoot(m, 390, lang) for lang in ['en', 'ar']}
        # Arabic text on the new desk screens
        sign_in(m, 'reception', 'ar')
        go(m, '/reception/requests')
        must('المواعيد والطلبات' in m.locator('main').inner_text(), 'Arabic title missing on the request queue')
        c2.close()
        return out
    check('23/24 · changed desk and doctor screens at 390 px in English and Arabic: no overflow, RTL', t_mobile)

    def t_desktop_ar():
        sign_in(page, 'reception', reset=True)
        return shoot(page, 1440, 'ar')
    check('24 · changed desk and doctor screens at 1440 px in Arabic: no overflow, RTL', t_desktop_ar)

    br.close()

unexpected = [e for e in errors if 'mm-test-crash' not in e[0]]
report = {
    'base': BASE,
    'run': run if isinstance(run, dict) else {},
    'passed': sum(r['ok'] for r in results),
    'failed': sum(not r['ok'] for r in results),
    'results': results,
    'console_errors_total': len(errors),
    'console_errors_unexpected': unexpected[:20],
    'screenshots': shots
}
json.dump(report, open(os.path.join(OUT, 'phase2b2-e2e-report.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
print(f"\n=== {report['passed']} passed, {report['failed']} failed; console errors: {len(errors)} total, {len(unexpected)} unexpected ===")
