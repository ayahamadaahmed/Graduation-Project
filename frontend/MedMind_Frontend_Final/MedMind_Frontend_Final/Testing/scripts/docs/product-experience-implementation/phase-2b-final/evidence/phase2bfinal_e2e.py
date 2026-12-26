"""Phase 2B Final acceptance tests — laboratory, medical records, provider and platform administration,
cross-role permissions. Drives the running demo in Chromium (MM_BASE, default http://localhost:5179).
Usage: python -I phase2bfinal_e2e.py <evidence_dir> [sections]
  sections: comma list of A,B,C,D,E (default: all)
Writes screenshots and phase2bfinal-e2e-report.json only into <evidence_dir>. Changes no project source file.

Cross-role checks switch the signed-in demo account inside the SAME browser storage — that is how the demo
shares state between portals (localStorage 'medmind-demo-v5'). Nothing here talks to a backend: passing checks
prove frontend demo behaviour only, not server-side authorisation or tenant isolation."""
import json, os, sys, re, datetime
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

BASE = os.environ.get('MM_BASE', 'http://localhost:5179')
# Delivery copy: the demo password is read from the frontend source at run time and never printed.
_MOCK_ADMIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', '..', 'frontend', 'medmind-frontend-v4', 'medmind-frontend', 'src', 'data', 'mockAdmin.js')
DEMO_PW = re.search(r"password:\s*'([^']+)'", open(_MOCK_ADMIN, encoding='utf-8').read()).group(1)
OUT = sys.argv[1]
SECTIONS = set((sys.argv[2] if len(sys.argv) > 2 else 'A,B,C,D,E').upper().split(','))
os.makedirs(OUT, exist_ok=True)
results, shots = [], []
KEY = 'medmind-demo-v5'
PDF = b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF'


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

    def sign_in(pg, who, lang='en', reset=False):
        """who: a roleKey of the six demo accounts, or an email from DEMO + STAFF_DEMO accounts."""
        if reset:
            pg.evaluate("k => localStorage.removeItem(k)", KEY)
            go(pg, '/login', 300)
            must(state(pg).get('seedDate'), 'app did not write a fresh seed after reset')
        user = ACC[who]
        pg.evaluate("""([user, lang, k]) => {
            let s = {}; try { s = JSON.parse(localStorage.getItem(k)) || {} } catch (e) {}
            s.user = user; s.token = 'mock-jwt-token-' + user.roleKey; s.lang = lang;
            localStorage.setItem(k, JSON.stringify(s)); }""", [user, lang, KEY])

    def snap(pg, name, full=True):
        fn = name + '.png'
        pg.screenshot(path=os.path.join(OUT, fn), full_page=full)
        shots.append(fn)
        return fn

    def overflow(pg):
        return pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")

    def appt(pg, aid):
        return next((a for a in state(pg)['appointments'] if a['id'] == aid), None)

    def rep(pg, rid):
        return next((r for r in state(pg)['reports'] if r['id'] == rid), None)

    def row(pg, text):
        return pg.locator('table tbody tr').filter(has_text=text).first

    def crashed(pg):
        return pg.locator('[data-testid="error-boundary"]').count() > 0

    def picker_pick(pg, index=0):
        picker = pg.locator('.tp')
        picker.wait_for()
        free = picker.locator('.tp-slots button:not([disabled])').nth(index)
        t = free.inner_text().strip()
        free.click()
        must(free.get_attribute('aria-pressed') == 'true', 'slot not marked selected')
        return t

    def pick_day(scope, iso):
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

    def patient_sees(pg, rid, patient='patient'):
        """(listed in Reports, opens by direct URL, on the dashboard) for the signed-in patient."""
        sign_in(pg, patient)
        go(pg, '/patient/reports')
        listed = pg.locator(f'a[href="/patient/reports/{rid}"]').count() > 0
        go(pg, '/patient')
        dash = pg.locator(f'a[href="/patient/reports/{rid}"]').count() > 0
        go(pg, f'/patient/reports/{rid}')
        direct = 'not authorized to view this document' not in pg.locator('body').inner_text()
        return listed, direct, dash

    c, page = new_page()
    go(page, '/login')
    accounts = page.evaluate("async () => { const m = await import('/src/data/mockAdmin.js'); return [...m.DEMO_ACCOUNTS, ...m.STAFF_DEMO_ACCOUNTS] }")
    ACC = {}
    for a in accounts:
        ACC[a['email']] = a
        ACC.setdefault(a['roleKey'], a)
    TODAY = page.evaluate("async () => (await import('/src/utils/slots.js')).TODAY")
    DESK = page.evaluate("async () => (await import('/src/services/appointmentLifecycle.js')).deskDayOf((await import('/src/utils/slots.js')).TODAY)")
    run = {'today': TODAY, 'deskDay': DESK}
    LABDESK, LABREV = 'labdesk@demo.med', 'labreview@demo.med'

    # ================================ A · LABORATORY =========================================================
    if 'A' in SECTIONS:
        def t_lab_book():
            sign_in(page, 'patient', reset=True)
            go(page, '/patient/providers/pr4')
            page.get_by_test_id('lab-tests').locator('a').first.click()
            page.wait_for_url('**/patient/book?provider=pr4&test=**')
            picker = page.locator('.tp')
            picker.wait_for()
            on_desk = pick_day(picker, DESK)
            t = picker_pick(page)
            page.locator('.tp-bar').get_by_role('button').click()
            page.get_by_test_id('step-review').wait_for()
            before = {a['id'] for a in state(page)['appointments']}
            page.get_by_test_id('booking-submit').click()
            page.get_by_test_id('booking-result').wait_for()
            page.wait_for_timeout(250)
            new = [a for a in state(page)['appointments'] if a['id'] not in before]
            must(len(new) == 1, f'expected one new booking, got {len(new)}')
            a = new[0]
            must(a['providerId'] == 'pr4' and a.get('kind') == 'lab' and not a.get('doctorId'), f'not a doctor-less pr4 lab booking: {a}')
            must(a['status'] == 'Pending' and a['patientId'] == 'P-1002' and a.get('serviceName'), 'wrong status / patient / test')
            must(a.get('branch') and a.get('date') and a.get('time') == t, 'branch, date or time missing')
            run['LAB'] = a
            return {'id': a['id'], 'test': a['serviceName'], 'date': a['date'], 'time': t, 'onDeskDay': on_desk}
        check('A1 · patient books a lab test: Pending, linked to patient, lab, branch, test, time — no doctor', t_lab_book)

        def t_lab_queue_scope():
            a = run['LAB']
            sign_in(page, 'reception')  # clinic front desk (pr1)
            go(page, '/reception/requests?view=all')
            must(row(page, a['id']).count() == 0, 'a clinic front desk sees the lab booking')
            sign_in(page, 'lab')  # lab staff cannot confirm
            go(page, '/lab/bookings?view=pending')
            r = row(page, a['id'])
            must(r.count() == 1, 'booking missing from the lab bookings list')
            must(r.get_by_role('button', name=re.compile('Confirm')).count() == 0 and 'the front desk confirms it' in r.inner_text(), 'lab staff offered booking confirmation')
            sign_in(page, LABDESK)
            go(page, '/reception/requests')
            r = row(page, a['id'])
            must(r.count() == 1, 'booking missing from the lab front-desk queue')
            r.get_by_role('button', name='Confirm request').click()
            page.wait_for_timeout(250)
            rec = appt(page, a['id'])
            must(rec['status'] == 'Confirmed' and rec['history'][-1]['role'] == 'reception' and not rec.get('doctorId'), f'not confirmed by the desk: {rec["status"]}')
            snap(page, 'lab-desk-requests__confirmed__en__1440', full=False)
            return 'clinic desk: hidden · lab staff: no confirm · lab desk: confirmed'
        check('A2 · the request reaches only its lab: clinic desk cannot see it, lab staff cannot confirm, lab front desk confirms', t_lab_queue_scope)

        def t_patient_confirmed():
            a = run['LAB']
            sign_in(page, 'patient')
            go(page, f"/patient/appointments?tab=upcoming&open={a['id']}")
            d = page.get_by_test_id('appt-details')
            d.wait_for(timeout=4000)
            txt = d.inner_text()
            must('Confirmed' in txt and a['id'] in txt, 'patient does not see Confirmed')
            return 'Confirmed in patient appointments'
        check('A3 · the confirmation shows in the patient’s appointment history', t_patient_confirmed)

        def t_checkin():
            a = run['LAB']
            sign_in(page, LABDESK)
            go(page, '/reception')
            must(page.get_by_test_id('tile-lab-walkin').count() == 1, 'lab desk offers walk-ins (L-10 not simulated)')
            page.locator('input[aria-label="Day"]').fill(a['date'])
            page.wait_for_timeout(250)
            r = row(page, a.get('encounter') or a['id'])
            if a['date'] in (TODAY, DESK):
                r.get_by_role('button', name='Check in').click()
                page.wait_for_timeout(250)
                must(appt(page, a['id'])['status'] == 'Checked In', 'not checked in')
                snap(page, 'lab-desk-board__checked-in__en__1440')
                return 'checked in'
            must(r.get_by_role('button', name='Check in').count() == 0, 'check-in offered outside the desk day')
            # Test fixture: move the booking to today so the rest of the journey can run (documented in the report).
            s = state(page)
            for x in s['appointments']:
                if x['id'] == a['id']:
                    x['date'] = TODAY
            put_state(page, s)
            go(page, '/reception')
            row(page, a.get('encounter') or a['id']).get_by_role('button', name='Check in').click()
            page.wait_for_timeout(250)
            must(appt(page, a['id'])['status'] == 'Checked In', 'not checked in')
            return 'fixture moved to today, then checked in'
        check('A4 · the lab front desk checks the patient in (no walk-in tile on a lab desk)', t_checkin)

        def t_collect():
            a = run['LAB']
            sign_in(page, 'lab')
            go(page, '/lab/bookings?view=arrived')
            r = row(page, a['id'])
            must('Awaiting collection' in r.inner_text() and 'Checked In' in r.inner_text(), 'appointment and specimen statuses not shown separately')
            r.get_by_role('button', name='Collect specimen').click()
            f = page.get_by_test_id('collect-form')
            f.get_by_role('button', name='Record collection').click()
            must(f.locator('.field-err').count() == 1, 'collection without barcode/type accepted')
            must(appt(page, a['id']).get('specimen', {}).get('status') in (None, 'Awaiting collection'), 'state changed on a refused collection')
            f.locator('select').select_option('blood-edta')
            f.locator('input').fill('NDL-0001')  # already used by APT-20479
            f.get_by_role('button', name='Record collection').click()
            must(f.locator('.field-err').count() == 1, 'duplicate barcode accepted')
            f.locator('input').fill('E2E-7001')
            f.get_by_role('button', name='Record collection').click()
            page.wait_for_timeout(250)
            sp = appt(page, a['id'])['specimen']
            must(sp['status'] == 'Collected' and sp['barcode'] == 'E2E-7001' and sp['type'] == 'blood-edta', f'specimen not recorded: {sp}')
            must(appt(page, a['id'])['status'] == 'Checked In', 'specimen collection changed the appointment status')
            snap(page, 'lab-bookings__collected__en__1440', full=False)
            return sp
        check('A5 · lab staff collect the specimen: barcode and type required, duplicates refused, appointment status untouched', t_collect)

        def t_results():
            a = run['LAB']
            go(page, '/lab/bookings?view=collected')
            row(page, a['id']).get_by_role('link', name='Enter results').click()
            page.wait_for_url(f"**/lab/bookings/{a['id']}/results")
            f = page.get_by_test_id('result-form')
            must('E2E-7001' in f.inner_text() and a['patientId'] in f.inner_text(), 'form not linked to patient and specimen')
            vals = f.locator('fieldset').first.locator('input')
            must(all(vals.nth(i).input_value() == '' for i in range(vals.count())), 'result rows pre-filled')
            n_before = len(state(page)['reports'])
            vals.nth(0).fill('Hemoglobin')
            vals.nth(1).fill('13..1')
            f.get_by_role('button', name='Save draft').click()
            page.wait_for_timeout(200)
            must(f.locator('.field-err').count() >= 1 and len(state(page)['reports']) == n_before, 'malformed number accepted')
            vals.nth(1).fill('13.1')
            vals.nth(2).fill('g/dL')
            vals.nth(3).fill('13.0 - 17.5')
            f.get_by_role('button', name='Save draft').click()
            page.wait_for_url('**/lab/review/LR-*')
            rid = page.url.split('/lab/review/')[1].split('?')[0]
            r = rep(page, rid)
            must(r['status'] == 'Draft' and r['patientId'] == a['patientId'] and r['appointmentId'] == a['id'] and r['providerId'] == 'pr4', f'draft not linked: {r}')
            must(r['specimenBarcode'] == 'E2E-7001' and r['encounter'] == a['encounter'] and not r.get('doctorId'), 'specimen / encounter link wrong')
            must([x['value'] for x in r['results']] == ['13.1'], f'values changed or invented: {r["results"]}')
            run['RID'] = rid
            return {'report': rid}
        check('A6 · results start empty, are validated, and the draft is linked to patient, booking, encounter and specimen', t_results)

        def t_submit():
            rid = run['RID']
            go(page, f'/lab/review/{rid}')
            page.get_by_role('button', name='Submit for review').click()
            page.get_by_role('dialog').get_by_role('button', name='Submit for review').click()
            page.wait_for_timeout(250)
            r = rep(page, rid)
            must(r['status'] == 'Under Review' and r['lab']['submittedById'] == 'stf-lab-01', 'not submitted')
            must(page.get_by_test_id('self-review').count() == 1, 'author not told they cannot review their own result')
            must(page.get_by_role('button', name='Approve review').count() == 0, 'author offered approval')
            must(appt(page, run['LAB']['id'])['specimen']['status'] == 'Resulted', 'specimen not marked resulted')
            snap(page, 'lab-review__under-review__en__1440')
            listed, direct, dash = patient_sees(page, rid)
            must(not (listed or direct or dash), f'patient sees a result under review: list={listed} direct={direct} dash={dash}')
            return 'Under Review; author cannot approve; hidden from the patient'
        check('A7 · submit for review: values lock, the author cannot approve, the patient sees nothing', t_submit)

        def t_review_release():
            rid = run['RID']
            sign_in(page, LABREV)
            go(page, '/lab')
            must('diagnostic reviewer' in page.get_by_test_id('lab-role').inner_text(), 'reviewer role not shown')
            go(page, f'/lab/review/{rid}')
            page.get_by_role('button', name='Approve review').click()
            page.get_by_role('dialog').get_by_role('button', name='Approve review').click()
            page.wait_for_timeout(250)
            r = rep(page, rid)
            must(r['status'] == 'Reviewed' and r['lab']['reviewedById'] == 'stf-lab-02', f'not reviewed: {r["status"]}')
            snap(page, 'lab-review__reviewed-not-released__en__1440')
            listed, direct, dash = patient_sees(page, rid)
            must(not (listed or direct or dash), f'patient sees a Reviewed (unreleased) result: list={listed} direct={direct} dash={dash}')
            sign_in(page, LABREV)
            go(page, f'/lab/review/{rid}')
            page.get_by_role('button', name='Release to patient…').click()
            page.get_by_role('dialog').get_by_role('button', name='Release to patient').click()
            page.wait_for_timeout(250)
            r = rep(page, rid)
            must(r['status'] == 'Released' and r.get('releasedAt'), 'not released')
            hist = [h['status'] for h in r['history']]
            must(hist[-4:] == ['Draft', 'Under Review', 'Reviewed', 'Released'], f'history incomplete: {hist}')
            listed, direct, dash = patient_sees(page, rid)
            must(listed and direct and dash, f'released result not visible: list={listed} direct={direct} dash={dash}')
            must('13.1' in page.locator('main').inner_text() or '13.1' in page.locator('body').inner_text(), 'released value not shown as entered')
            snap(page, 'patient-report__released-lab-result__en__1440')
            return {'history': hist}
        check('A8 · a different reviewer approves (still hidden from the patient), then releases (patient sees it)', t_review_release)

        def t_self_review():
            sign_in(page, LABREV)
            go(page, '/lab/review/LR-102')
            must(page.get_by_test_id('self-review').count() == 1 and page.get_by_role('button', name='Approve review').count() == 0, 'reviewer offered approval of own submission')
            return 'LR-102: refused for its own submitter'
        check('A9 · four-eyes rule: a reviewer cannot approve a result they entered or submitted', t_self_review)

        def t_isolation():
            sign_in(page, 'lab')
            go(page, '/lab/bookings?view=all')
            body = page.locator('main').inner_text()
            must('APT-20486' not in body, 'another lab’s booking (pr19) listed')
            out = {}
            for rid in ['R-3', 'REP-AI-801', 'R-4']:
                go(page, f'/lab/review/{rid}')
                out[rid] = 'Report not available' in page.locator('main').inner_text()
            must(all(out.values()), f'lab staff opened reports outside their lab: {out}')
            go(page, '/lab/bookings/APT-20486/results')
            must('Booking not available' in page.locator('main').inner_text(), 'result entry opened for another lab’s booking')
            return out
        check('A10 · lab staff see only their lab: other labs’ bookings, AI notes and other uploads are refused by direct URL', t_isolation)

        def t_dashboard():
            sign_in(page, 'lab')
            go(page, '/lab')
            d = page.evaluate("""async k => { const w = await import('/src/services/labWorkflow.js'); const sl = await import('/src/utils/slots.js');
                return w.labDashboard(JSON.parse(localStorage.getItem(k)), 'pr4', sl.TODAY) }""", KEY)
            tiles = {t: int(page.get_by_test_id(t).locator('b').inner_text()) for t in ['tile-expected', 'tile-arrived', 'tile-progress', 'tile-review', 'tile-reviewed', 'tile-released']}
            want = {'tile-expected': d['expectedToday'], 'tile-arrived': d['awaitingCollection'], 'tile-progress': d['inProgress'],
                    'tile-review': d['awaitingReview'], 'tile-reviewed': d['reviewedNotReleased'], 'tile-released': d['released']}
            must(tiles == want, f'dashboard tiles {tiles} differ from the state {want}')
            line = page.get_by_test_id('lab-desk-line').inner_text()
            must(f"{d['pendingRequests']} booking request" in line and f"{d['confirmed']} confirmed" in line, 'front-desk line differs from the state')
            snap(page, 'lab-dashboard__en__1440')
            return tiles
        check('A11 · lab dashboard figures are derived from the shared state (appointment, specimen and report states apart)', t_dashboard)

    # ================================ B · MEDICAL RECORDS ======================================================
    if 'B' in SECTIONS:
        def t_ai_release():
            sign_in(page, 'patient', reset=True)
            listed, direct, _ = patient_sees(page, 'REP-AI-802')
            must(not listed and not direct, 'unapproved AI draft visible by list or direct URL')
            sign_in(page, 'doctor')
            go(page, '/doctor/ai-reports/REP-AI-802')
            page.click('[data-testid="open-approve"]')
            dlg = page.locator('[role="dialog"]')
            boxes = dlg.locator('input[type="checkbox"]')
            for i in range(5):
                boxes.nth(i).check()
            dlg.locator('[data-testid="approve-submit"]').click()
            page.wait_for_timeout(250)
            must(page.get_by_test_id('ai-not-released').count() == 1, 'approved note not marked as unreleased')
            listed, direct, _ = patient_sees(page, 'REP-AI-802')
            must(not listed and not direct, 'approved-but-unreleased AI note visible to the patient')
            sign_in(page, 'doctor')
            go(page, '/doctor/ai-reports/REP-AI-802')
            page.get_by_test_id('ai-release').click()
            page.get_by_test_id('ai-release-confirm').click()
            page.wait_for_timeout(250)
            must(page.get_by_test_id('ai-released').count() == 1 and rep(page, 'REP-AI-802')['release']['status'] == 'released', 'release not recorded')
            snap(page, 'doctor-ai-draft__released__en__1440', full=False)
            listed, direct, _ = patient_sees(page, 'REP-AI-802')
            must(listed and direct, 'released AI note not visible to its patient')
            return 'draft hidden → approved hidden → released visible'
        check('B1 · AI note: approval signs it, a separate doctor release makes it visible to the patient', t_ai_release)

        def t_ai_other_doctor():
            # A doctor of another provider with no visit with Marwan (d4 · pr8) cannot open his records by URL.
            sign_in(page, 'doctor')
            s = state(page)
            must(not any(a['doctorId'] == 'd4' and a['patientId'] == 'P-1002' for a in s['appointments']), 'fixture: d4 has a visit with P-1002')
            s['user'] = dict(s['user'], email='other-doc@demo.med', name='Other doctor', staffId='d4', orgId='pr8', providerId='pr8')
            put_state(page, s)
            go(page, '/doctor/ai-reports/REP-AI-801')
            t1 = 'not found' in page.locator('main').inner_text()
            go(page, '/doctor/patients/P-1002')
            t0 = 'You can’t open this chart' in page.locator('main').inner_text()
            must(t0, 'chart opened without a care relationship')
            go(page, '/doctor/patients/P-1002/reports/R-1')
            t2 = 'isn’t available' in page.locator('main').inner_text()
            must(t1 and t2, f'doctor without care relationship opened records: ai={not t1} lab={not t2}')
            return {'aiNoteRefused': t1, 'labResultRefused': t2, 'note': 'identity override test fixture'}
        check('B2 · direct URLs: a doctor without a care relationship cannot open the AI note or the lab result', t_ai_other_doctor)

        def t_note_release():
            sign_in(page, 'doctor')
            go(page, '/doctor/patients/P-1002?appt=APT-20380')
            page.get_by_role('button', name='Write a note for this visit').click()
            mark = 'zz-note-2bf ' + datetime.datetime.now().strftime('%H%M%S')
            page.get_by_label('Chief complaint (subjective)').fill(mark)
            page.get_by_label('Assessment', exact=True).fill('Stable')
            page.get_by_role('button', name='Save note').click()
            page.wait_for_timeout(250)
            n = next(x for x in state(page)['notes'] if x['reason'] == mark)
            must(n['release']['status'] == 'not_released', 'new note released by default')
            sign_in(page, 'patient')
            go(page, '/patient/record')
            page.get_by_role('tab', name='Clinical Notes', exact=True).click()
            must(mark not in page.locator('main').inner_text(), 'unreleased note visible to the patient')
            sign_in(page, 'doctor')
            go(page, '/doctor/patients/P-1002?appt=APT-20380')
            row(page, mark).get_by_role('button', name='Release to patient…').click()
            page.get_by_test_id('note-release-confirm').click()
            page.wait_for_timeout(250)
            must(row(page, mark).get_by_role('button', name='Edit note').count() == 0, 'released note still editable')
            sign_in(page, 'patient')
            go(page, '/patient/record')
            page.get_by_role('tab', name='Clinical Notes', exact=True).click()
            must(mark in page.locator('main').inner_text(), 'released note missing from the patient record')
            snap(page, 'patient-record__released-note__en__1440', full=False)
            return n['id']
        check('B3 · doctor note: hidden from the patient until the doctor releases it; locked afterwards', t_note_release)

        def t_upload():
            sign_in(page, 'patient')
            go(page, '/patient/reports')
            page.get_by_role('button', name='Upload a document').click()
            dlg = page.get_by_role('dialog')
            dlg.get_by_label('Report title').fill('Old thyroid panel (e2e)')
            dlg.get_by_label('Report date').fill('2099-01-01')
            dlg.locator('input[type=file]').set_input_files(files=[{'name': 'thyroid.pdf', 'mimeType': 'application/pdf', 'buffer': PDF}])
            dlg.get_by_role('button', name='Upload').click()
            must(dlg.locator('.field-err').count() >= 1, 'future date accepted')
            dlg.get_by_label('Report date').fill('2026-11-02')
            dlg.get_by_test_id('upload-provider').select_option('pr4')
            before = {r['id'] for r in state(page)['reports']}
            dlg.get_by_role('button', name='Upload').click()
            page.get_by_text('Upload complete').wait_for(timeout=5000)
            new = [r for r in state(page)['reports'] if r['id'] not in before]
            must(len(new) == 1, 'upload not saved once')
            r = new[0]
            must(r['source'] == 'patient' and r['status'] == 'Uploaded by Patient' and r['patientId'] == 'P-1002' and r['providerId'] == 'pr4', f'provenance wrong: {r}')
            must(row(page, 'Old thyroid panel (e2e)').locator('[data-testid="patient-report-status"]').inner_text() == 'Not reviewed yet', 'upload shown with a verification status')
            run['UP'] = r['id']
            snap(page, 'patient-reports__upload-saved__en__1440', full=False)
            return r['id']
        check('B4 · patient upload: validated, saved once as the patient’s own unverified document, addressed to one lab', t_upload)

        def t_upload_access():
            rid = run['UP']
            sign_in(page, 'lab')
            go(page, '/lab/queue')
            must(row(page, 'Old thyroid panel (e2e)').count() == 1, 'addressed lab does not see the upload')
            sign_in(page, 'doctor')  # treating doctor of Marwan
            go(page, f'/doctor/patients/P-1002/reports/{rid}')
            must('Doctor Review' in page.locator('main').inner_text(), 'treating doctor cannot open the upload')
            sign_in(page, 'provider')  # pr1 admin: upload belongs to pr4 → nothing
            go(page, f'/provider/patients/P-1002/reports/{rid}')
            other = 'isn’t available' in page.locator('main').inner_text()
            go(page, '/provider/patients/P-1002/reports/REP-AI-801')
            body = page.locator('main').inner_text()
            soap = rep(page, 'REP-AI-801')['soap']
            meta = 'Metadata only' in body and not any(v[:40] in body for v in soap.values() if v)
            must(other, 'provider admin opened another provider’s upload')
            must(meta, 'provider admin sees clinical content of its own organisation’s note')
            snap(page, 'provider-report__metadata-only__en__1440', full=False)
            return {'labSees': True, 'doctorSees': True, 'otherProviderAdmin': 'refused', 'ownOrgNote': 'metadata only'}
        check('B5 · the upload reaches the addressed lab and the treating doctor; provider admins get metadata only', t_upload_access)

        def t_assistant():
            sign_in(page, 'patient')
            go(page, '/patient/assistant')
            n = page.locator('[data-testid="msg-ai"]').count()
            page.fill('input[aria-label="Message the demo assistant"]', 'Show my latest results')
            page.keyboard.press('Enter')
            page.wait_for_function("n => document.querySelectorAll('[data-testid=\"msg-ai\"]').length > n", arg=n, timeout=6000)
            txt = page.locator('[data-testid="msg-ai"]').last.inner_text()
            must('Old thyroid panel' not in txt, 'assistant quotes a patient upload as a result')
            must('LR-101' not in txt, 'assistant quotes an unreleased result')
            return txt[:160]
        check('B6 · the assistant quotes released results only (no uploads, no drafts)', t_assistant)

    # ---- helpers for C/D/E --------------------------------------------------------------------------------------
    LABADMIN = 'labadmin@demo.med'

    def ui_login(pg, email, password=DEMO_PW):
        """Sign in through the real form (the sign-in rule reads the users table). Returns (path, error text)."""
        s = state(pg)
        s['user'] = None
        s['token'] = None
        put_state(pg, s)
        go(pg, '/login', 300)
        form = pg.locator('form').filter(has=pg.locator('input[type=password]')).first
        form.locator('input[type=email]').fill(email)
        form.locator('input[type=password]').fill(password)
        form.get_by_role('button', name='Sign in', exact=True).click()
        pg.wait_for_timeout(900)
        err = pg.locator('.notice.err, [role=alert]').all_inner_texts()
        return pg.url.replace(BASE, ''), ' '.join(err)

    def user_by(pg, email):
        return next((u for u in state(pg)['users'] if u['email'] == email), None)

    def blocked_reason(pg):
        el = pg.get_by_test_id('session-blocked')
        return el.get_attribute('data-reason') if el.count() else None

    def audit_has(pg, fragment):
        return any(a.get('result') == 'Blocked' and fragment in a.get('action', '') for a in state(pg).get('audit', []))

    def add_option(pg, value):
        # Tampering fixture: inject an option the screen never offers, to prove the OPERATION refuses it.
        pg.evaluate("""v => { const s = document.querySelector('[role=dialog] select'); const o = document.createElement('option');
            o.value = v; o.textContent = v; s.appendChild(o); }""", value)

    def reason_dialog_submit(pg, button, reason=None):
        dlg = pg.get_by_role('dialog')
        if reason is not None:
            dlg.get_by_label('Reason').fill(reason)
        dlg.get_by_role('button', name=button, exact=True).click()
        pg.wait_for_timeout(250)
        return dlg

    # ================================ C · PROVIDER ADMINISTRATION ============================================
    if 'C' in SECTIONS:
        def t_invite():
            sign_in(page, LABADMIN, reset=True)
            go(page, '/provider/doctors')
            page.get_by_role('button', name='Invite staff…').click()
            dlg = page.get_by_role('dialog')
            opts = dlg.locator('select option').all_inner_texts()
            must(opts == ['Receptionist', 'Laboratory Staff'], f'lab admin offered roles {opts}')
            dlg.get_by_label('Full name').fill('Rana Said')
            dlg.get_by_label('Work e-mail').fill('lab2@demo.med')
            dlg.get_by_role('button', name='Prepare invitation').click()
            must('already exists' in dlg.locator('.field-err').inner_text(), 'duplicate e-mail accepted')
            dlg.get_by_label('Work e-mail').fill('rana.e2e@lab.example')
            pv = dlg.get_by_test_id('invite-preview').inner_text()
            must('rana.e2e@lab.example' in pv and 'No e-mail is sent' in pv, 'preview missing recipient or demo notice')
            n0 = len(state(page)['users'])
            add_option(page, 'Provider Admin')
            dlg.locator('select').select_option('Provider Admin')
            dlg.get_by_role('button', name='Prepare invitation').click()
            page.wait_for_timeout(250)
            must('Admin roles can’t be given from here' in dlg.locator('.field-err').inner_text(), 'escalated invitation not refused on screen')
            must(len(state(page)['users']) == n0, 'escalated invitation saved')
            must(audit_has(page, 'role-escalation'), 'escalation attempt not audited as Blocked')
            dlg.locator('select').select_option('Laboratory Staff')
            dlg.get_by_role('button', name='Prepare invitation').click()
            page.get_by_test_id('prov-msg').wait_for()
            must('No e-mail was sent' in page.get_by_test_id('prov-msg').inner_text(), 'success message does not say no e-mail was sent')
            u = user_by(page, 'rana.e2e@lab.example')
            must(u and u['status'] == 'Invited' and u['orgId'] == 'pr4' and u['role'] == 'Laboratory Staff', f'invite record wrong: {u}')
            must(row(page, 'rana.e2e@lab.example').get_by_test_id('account-status').inner_text() == 'Invited', 'invited row missing')
            snap(page, 'provider-staff__invited__en__1440', full=False)
            return {'id': u['id'], 'escalation': 'refused + audited'}
        check('C1 · lab admin invites staff: own lab roles only, e-mail validated, preview only, escalation refused by the operation', t_invite)

        def t_addon():
            sign_in(page, LABADMIN)
            go(page, '/provider/doctors')
            r = row(page, 'labreview@demo.med')
            must(r.get_by_test_id('reviewer-badge').count() == 1, 'reviewer badge missing')
            r.get_by_role('button', name='Remove reviewer…').click()
            dlg = page.get_by_role('dialog')
            must('No other reviewer will be left' in dlg.inner_text(), 'no warning about the last reviewer')
            dlg.get_by_role('button', name='Remove reviewer').click()
            page.wait_for_timeout(250)
            must('diagnostic_reviewer' not in (user_by(page, LABREV).get('addOns') or []), 'add-on not removed')
            sign_in(page, LABREV)
            go(page, '/lab/review/LR-101')
            body = page.locator('main').inner_text()
            must(page.get_by_role('button', name='Approve review').count() == 0 and 'Waiting for a diagnostic reviewer' in body, 'former reviewer can still approve')
            go(page, '/lab')
            must('A diagnostic reviewer releases them' in page.locator('main').inner_text(), 'dashboard still shows reviewer role')
            sign_in(page, LABADMIN)
            go(page, '/provider/doctors')
            row(page, 'labreview@demo.med').get_by_role('button', name='Make reviewer…').click()
            page.get_by_role('dialog').get_by_role('button', name='Make reviewer').click()
            page.wait_for_timeout(250)
            sign_in(page, LABREV)
            go(page, '/lab/review/LR-101')
            must(page.get_by_role('button', name='Approve review').count() == 1, 'restored reviewer cannot approve')
            return 'removed → cannot approve → re-assigned → can approve'
        check('C2 · reviewer add-on: removing it stops approvals at once; re-assigning restores them', t_addon)

        def t_suspend_staff():
            sign_in(page, LABADMIN)
            go(page, '/provider/doctors')
            row(page, 'lab2@demo.med').get_by_role('button', name='Suspend…').click()
            dlg = reason_dialog_submit(page, 'Suspend account')
            must('Enter a reason' in dlg.locator('.field-err').inner_text(), 'suspension without reason accepted')
            reason_dialog_submit(page, 'Suspend account', 'Left the laboratory (e2e)')
            must(user_by(page, 'lab2@demo.med')['status'] == 'Suspended', 'not suspended')
            must(row(page, 'labadmin@demo.med').get_by_role('button', name='Suspend…').count() == 0, 'lab admin can suspend own account')
            sign_in(page, 'lab')  # the open session of lab2
            go(page, '/lab')
            must(blocked_reason(page) == 'account-suspended', 'suspended session still opens the lab workspace')
            snap(page, 'session-blocked__account-suspended__en__1440', full=False)
            path, err = ui_login(page, 'lab2@demo.med')
            must(path.startswith('/login') and 'suspended' in err, f'suspended account signed in: {path} {err}')
            sign_in(page, LABADMIN)
            go(page, '/provider/doctors')
            row(page, 'lab2@demo.med').get_by_role('button', name='Reactivate').click()
            page.get_by_role('dialog').get_by_role('button', name='Reactivate').click()
            page.wait_for_timeout(250)
            path, err = ui_login(page, 'lab2@demo.med')
            must(path.startswith('/lab'), f'reactivated account cannot sign in: {path} {err}')
            return 'suspended (reason) → session paused, sign-in refused → reactivated → signs in'
        check('C3 · suspending a lab staff account needs a reason, pauses the open session and refuses sign-in; reactivation restores it', t_suspend_staff)

        def t_service_off():
            sign_in(page, LABADMIN)
            booked = [a for a in state(page)['appointments'] if a['providerId'] == 'pr4' and a.get('kind') == 'lab' and a['status'] in ('Pending', 'Confirmed') and a['date'] >= TODAY]
            must(booked, 'fixture: no upcoming pr4 lab booking')
            test = booked[0]['serviceName']
            go(page, '/provider/branches')
            row(page, test).get_by_role('button', name='Stop new bookings…').click()
            dlg = page.get_by_role('dialog')
            must('stay as booked' in dlg.inner_text(), 'dialog does not say existing bookings are kept')
            dlg.get_by_role('button', name='Stop new bookings').click()
            page.wait_for_timeout(250)
            must(row(page, test).get_by_test_id('service-status').inner_text() == 'Not offered', 'service still offered')
            sign_in(page, 'patient')
            go(page, '/patient/providers/pr4')
            must(test not in page.get_by_test_id('lab-tests').inner_text(), 'switched-off test still listed to patients')
            from urllib.parse import quote
            go(page, '/patient/book?provider=pr4&test=' + quote(test))
            must(page.get_by_test_id('step-test').count() == 1 and test not in page.get_by_test_id('step-test').inner_text(), 'direct booking link still selects the switched-off test')
            kept = [appt(page, a['id'])['status'] for a in booked if a['serviceName'] == test]
            must(all(k in ('Pending', 'Confirmed') for k in kept), f'existing bookings changed: {kept}')
            snap(page, 'patient-book__test-switched-off__en__1440', full=False)
            sign_in(page, LABADMIN)
            go(page, '/provider/branches')
            row(page, test).get_by_role('button', name='Offer again').click()
            page.wait_for_timeout(250)
            sign_in(page, 'patient')
            go(page, '/patient/providers/pr4')
            must(test in page.get_by_test_id('lab-tests').inner_text(), 'test not offered again')
            return {'test': test, 'existingKept': len(kept)}
        check('C4 · a lab test taken off the menu disappears from patient booking; existing bookings stay as booked', t_service_off)

        def t_branches():
            sign_in(page, LABADMIN)
            go(page, '/provider/branches')
            first = page.get_by_test_id('branch-card').first
            first_name = first.locator('b, h3').first.inner_text().strip()
            first.get_by_role('button', name='Deactivate…').click()
            page.get_by_role('dialog').get_by_role('button', name='Deactivate branch').click()
            page.wait_for_timeout(250)
            msg = page.get_by_test_id('prov-msg').inner_text()
            must('This branch is in use' in msg, f'in-use branch deactivated: {msg}')
            page.get_by_role('button', name='Add branch').first.click()
            dlg = page.get_by_role('dialog')
            dlg.get_by_label('Branch name').fill(first_name.upper())
            dlg.get_by_role('button', name='Add branch').click()
            must('already exists' in dlg.locator('.field-err').inner_text(), 'duplicate branch accepted')
            dlg.get_by_label('Branch name').fill('Nasr City E2E')
            dlg.get_by_label('Phone').fill('+20 2 2400 0000')
            dlg.get_by_role('button', name='Add branch').click()
            page.wait_for_timeout(250)
            sign_in(page, 'patient')
            go(page, '/patient/providers/pr4')
            page.get_by_role('tab', name=re.compile('^Branches')).click()
            must('Nasr City E2E' in page.locator('main').inner_text(), 'new branch not shown to patients')
            sign_in(page, LABADMIN)
            go(page, '/provider/branches')
            card = page.get_by_test_id('branch-card').filter(has_text='Nasr City E2E')
            card.get_by_role('button', name='Deactivate…').click()
            page.get_by_role('dialog').get_by_role('button', name='Deactivate branch').click()
            page.wait_for_timeout(250)
            must(card.get_by_test_id('branch-status').inner_text() == 'Inactive', 'unused branch not deactivated')
            snap(page, 'provider-branches__deactivated__en__1440', full=False)
            sign_in(page, 'patient')
            go(page, '/patient/providers/pr4')
            page.get_by_role('tab', name=re.compile('^Branches')).click()
            must('Nasr City E2E' not in page.locator('main').inner_text(), 'inactive branch still shown to patients')
            return {'inUse': msg[:90], 'added': 'Nasr City E2E', 'deactivated': True}
        check('C5 · branches: in-use branch cannot be deactivated, duplicates refused; a new branch reaches patients and an inactive one leaves', t_branches)

        def t_doctor_status():
            sign_in(page, 'provider')  # pr1 admin
            go(page, '/provider/doctors')
            row(page, 'Dr. Ahmed Khaled').get_by_role('button', name='Deactivate…').click()
            dlg = reason_dialog_submit(page, 'Deactivate doctor', 'On leave (e2e)')
            must('upcoming booking' in dlg.locator('.field-err').inner_text(), 'doctor with a booking deactivated')
            dlg.get_by_role('button', name='Cancel', exact=True).click()
            # Cross-role: the front desk cancels d3's booking (APT-20471), then the admin can deactivate d3.
            sign_in(page, 'reception')
            go(page, '/reception/requests?view=all&q=APT-20471')
            row(page, 'APT-20471').get_by_role('button', name='Cancel…').click()
            d2 = page.get_by_role('dialog')
            d2.locator('select').select_option('doctor-unavailable')
            d2.get_by_role('button', name='Cancel appointment').click()
            page.wait_for_timeout(250)
            must(appt(page, 'APT-20471')['status'] == 'Cancelled', 'desk cancellation failed')
            sign_in(page, 'provider')
            go(page, '/provider/doctors')
            row(page, 'Dr. Ahmed Khaled').get_by_role('button', name='Deactivate…').click()
            reason_dialog_submit(page, 'Deactivate doctor', 'On leave (e2e)')
            must(row(page, 'Dr. Ahmed Khaled').get_by_test_id('doctor-status').inner_text() == 'Inactive', 'doctor not deactivated')
            sign_in(page, 'patient')
            go(page, '/patient/providers/pr1')
            must('Ahmed Khaled' not in page.locator('main').inner_text(), 'inactive doctor still listed to patients')
            go(page, '/patient/book?doctor=d3')
            must(page.get_by_test_id('step-doctor').count() == 1 and 'Ahmed Khaled' not in page.get_by_test_id('step-doctor').inner_text(), 'direct link still books the inactive doctor')
            sign_in(page, 'provider')
            go(page, '/provider/doctors')
            row(page, 'Dr. Ahmed Khaled').get_by_role('button', name='Reactivate').click()
            page.get_by_role('dialog').get_by_role('button', name='Reactivate').click()
            page.wait_for_timeout(250)
            sign_in(page, 'patient')
            go(page, '/patient/providers/pr1')
            must('Ahmed Khaled' in page.locator('main').inner_text(), 'reactivated doctor not listed')
            return 'refused with booking → desk cancels → deactivated, hidden → reactivated, listed'
        check('C6 · doctor profile status: refused while bookings exist; after the desk cancels, deactivation hides the doctor from patients', t_doctor_status)

        def t_provider_scope():
            sign_in(page, 'provider')
            go(page, '/provider/patients/P-1002')
            must(page.get_by_test_id('prov-patient-admin').count() == 1, 'administrative patient view missing')
            body = page.locator('main').inner_text()
            s = state(page)
            soap = rep(page, 'REP-AI-801')['soap']
            notes = [n.get('assessment') or n.get('plan') for n in s.get('notes', []) if n.get('patientId') == 'P-1002']
            leaked = [v[:40] for v in list(soap.values()) + notes if v and len(v) > 12 and v[:40] in body]
            must(not leaked, f'clinical text on the provider patient page: {leaked}')
            go(page, '/provider/reports')
            body = page.locator('main').inner_text()
            foreign = [r['id'] for r in s['reports'] if r.get('providerId') not in (None, 'pr1') and r['id'] in body]
            must(not foreign, f'other organisations’ reports listed: {foreign}')
            go(page, '/provider')
            fig = page.evaluate("""async () => {
                const k = 'medmind-demo-v5'; const s = JSON.parse(localStorage.getItem(k));
                const pol = await import('/src/services/adminPolicy.js'); const orgs = await import('/src/utils/orgs.js');
                const P = await import('/src/data/mockProviders.js'); const sl = await import('/src/utils/slots.js');
                const org = orgs.mergeOrgs(P.providers, s).find(o => o.id === 'pr1');
                return pol.providerFigures(s, org, sl.TODAY, P.doctors) }""")
            txt = page.get_by_test_id('prov-figures').inner_text()
            must(f"{fig['staffActive']} active staff" in txt and f"{fig['branchesActive']} active branch" in txt and f"{fig['doctorsActive']} active doctor" in txt, f'dashboard figures differ: {txt} vs {fig}')
            snap(page, 'provider-dashboard__figures__en__1440', full=False)
            return {'figures': fig}
        check('C7 · provider admin: patient view is administrative only, reports are own-organisation metadata, figures come from state', t_provider_scope)

    # ================================ D · PLATFORM ADMINISTRATION ============================================
    if 'D' in SECTIONS:
        def t_role_change():
            sign_in(page, 'admin', reset=True)
            go(page, '/admin/users')
            # Exact e-mail match: 'admin@demo.med' is also a substring of padmin@ / labadmin@.
            own = page.locator('table tbody tr').filter(has=page.locator('bdi', has_text=re.compile(r'^admin@demo\.med$'))).first
            must(own.get_by_test_id('own-account').count() == 1 and own.locator('button').count() == 0, 'own account editable')
            must(row(page, 'salma@demo.med').get_by_role('button', name='Change role…').count() == 0 and 'Linked to a doctor profile' in row(page, 'salma@demo.med').inner_text(), 'doctor role changeable')
            must(row(page, 'marwan@demo.med').get_by_role('button', name='Change role…').count() == 0 and 'Patient account' in row(page, 'marwan@demo.med').inner_text(), 'patient role changeable')
            row(page, 'rec1@demo.med').get_by_role('button', name='Change role…').click()
            dlg = page.get_by_role('dialog')
            opts = dlg.locator('select option').all_inner_texts()
            must(not any(o in opts for o in ('Platform Admin', 'Patient', 'Doctor', 'Laboratory Staff')), f'offered roles {opts}')
            add_option(page, 'Platform Admin')
            dlg.locator('select').select_option('Platform Admin')
            reason_dialog_submit(page, 'Change role', 'Tamper test')
            must('allowlist' in dlg.locator('.field-err').inner_text() and user_by(page, 'rec1@demo.med')['role'] == 'Receptionist', 'promotion to platform admin not refused')
            must(audit_has(page, 'platform-admin-allowlist'), 'promotion attempt not audited')
            dlg.locator('select').select_option('Provider Admin')
            dlg.get_by_label('Reason').fill('')
            reason_dialog_submit(page, 'Change role')
            must('Enter a reason' in dlg.locator('.field-err').inner_text(), 'role change without reason')
            reason_dialog_submit(page, 'Change role', 'Covers the clinic manager (e2e)')
            u = user_by(page, 'rec1@demo.med')
            must(u['role'] == 'Provider Admin' and 'Receptionist → Provider Admin' in u['history'][-1]['status'], 'role change not recorded')
            sign_in(page, 'reception')  # rec1's open session
            go(page, '/reception')
            must(blocked_reason(page) == 'role-changed', 'session with a changed role kept its old permissions')
            snap(page, 'session-blocked__role-changed__en__1440', full=False)
            path, err = ui_login(page, 'rec1@demo.med')
            must(path.startswith('/provider'), f'sign-in does not use the new role: {path} {err}')
            sign_in(page, 'admin')
            go(page, '/admin/users')
            row(page, 'rec1@demo.med').get_by_role('button', name='Change role…').click()
            page.get_by_role('dialog').locator('select').select_option('Receptionist')
            reason_dialog_submit(page, 'Change role', 'Back to the front desk (e2e)')
            path, _ = ui_login(page, 'rec1@demo.med')
            must(path.startswith('/reception'), f'role not restored: {path}')
            return 'refused: own, doctor, patient, platform admin (tampered) · allowed with reason · session paused · sign-in uses new role · restored'
        check('D1 · platform admin role changes: reason required, never Platform Admin / patient / doctor / own; open session paused', t_role_change)

        def t_suspend_user():
            sign_in(page, 'admin')
            go(page, '/admin/users')
            row(page, 'salma@demo.med').get_by_role('button', name='Suspend…').click()
            dlg = reason_dialog_submit(page, 'Suspend account')
            must('Enter a reason' in dlg.locator('.field-err').inner_text(), 'suspension without reason')
            reason_dialog_submit(page, 'Suspend account', 'Credential review (e2e)')
            r = row(page, 'salma@demo.med')
            must(r.get_by_test_id('user-status').inner_text() == 'Suspended' and 'Credential review (e2e)' in r.inner_text(), 'suspension or reason not shown')
            snap(page, 'admin-users__suspended__en__1440', full=False)
            sign_in(page, 'doctor')
            go(page, '/doctor')
            must(blocked_reason(page) == 'account-suspended', 'suspended doctor session still works')
            path, err = ui_login(page, 'salma@demo.med')
            must(path.startswith('/login') and 'suspended' in err, 'suspended doctor signed in')
            sign_in(page, 'admin')
            go(page, '/admin/users')
            row(page, 'salma@demo.med').get_by_role('button', name='Reactivate').click()
            page.get_by_role('dialog').get_by_role('button', name='Reactivate').click()
            page.wait_for_timeout(250)
            path, _ = ui_login(page, 'salma@demo.med')
            must(path.startswith('/doctor'), 'reactivated doctor cannot sign in')
            return 'suspended with reason → session paused, sign-in refused → reactivated'
        check('D2 · suspending a user needs a reason, shows it, pauses the session and refuses sign-in; reactivation restores access', t_suspend_user)

        def t_suspend_org():
            sign_in(page, 'admin')
            upcoming = len([a for a in state(page)['appointments'] if a['providerId'] == 'pr4' and a['status'] in ('Pending', 'Confirmed', 'Checked In') and a['date'] >= TODAY])
            go(page, '/admin/providers/pr4')
            page.get_by_role('button', name='Suspend…').click()
            dlg = page.get_by_role('dialog')
            must(f'{upcoming} upcoming appointment(s) stay booked' in dlg.get_by_test_id('suspend-impact').inner_text(), 'impact count wrong')
            reason_dialog_submit(page, 'Suspend provider', 'Licence renewal pending (e2e)')
            must(page.locator('.ph-actions .badge').filter(has_text='Suspended').count() >= 1, 'provider not shown as suspended')
            snap(page, 'admin-provider__suspended__en__1440', full=False)
            sign_in(page, LABDESK)
            go(page, '/reception')
            must(blocked_reason(page) == 'provider-suspended', 'staff of a suspended provider keep working')
            path, err = ui_login(page, 'lab2@demo.med')
            must(path.startswith('/login') and 'suspended' in err, 'staff of a suspended provider signed in')
            sign_in(page, 'patient')
            go(page, '/patient/providers/pr4')
            must('unavailable' in page.locator('main').inner_text(), 'suspended provider still bookable')
            still = len([a for a in state(page)['appointments'] if a['providerId'] == 'pr4' and a['status'] in ('Pending', 'Confirmed', 'Checked In') and a['date'] >= TODAY])
            must(still == upcoming, 'appointments changed by the suspension')
            sign_in(page, 'admin')
            go(page, '/admin/providers/pr4')
            page.get_by_role('button', name='Activate').click()
            page.get_by_role('dialog').get_by_role('button', name='Activate').click()
            page.wait_for_timeout(250)
            sign_in(page, LABDESK)
            go(page, '/reception')
            must(blocked_reason(page) is None, 'staff still blocked after activation')
            return {'upcomingKept': upcoming}
        check('D3 · suspending a provider: impact shown, staff paused and refused, hidden from patients, bookings kept; activation restores', t_suspend_org)

        def t_admin_no_clinical():
            sign_in(page, 'admin')
            s = state(page)
            soap = [v for v in rep(page, 'REP-AI-801')['soap'].values() if v and len(v) > 12]
            notes = [n.get('assessment') for n in s.get('notes', []) if n.get('assessment') and len(n['assessment']) > 12]
            leaks = []
            for path in ('/admin', '/admin/providers/pr1', '/admin/providers/pr4', '/admin/users', '/admin/roles', '/admin/audit', '/admin/analytics'):
                go(page, path)
                body = page.locator('body').inner_text()
                leaks += [(path, v[:30]) for v in soap + notes if v[:40] in body]
                must(not crashed(page), path + ' crashed')
            must(not leaks, f'clinical text on admin pages: {leaks}')
            go(page, '/doctor/patients/P-1002')
            must('isn’t available to your account' in page.locator('body').inner_text(), 'platform admin opened a doctor chart route')
            go(page, '/admin/roles')
            m = page.get_by_test_id('permission-matrix')
            expected = page.evaluate("async () => (await import('/src/data/permissionMatrix.js')).PERMISSION_MATRIX.length")
            shown = m.locator('tbody tr').count()
            must(expected >= 20 and shown == expected and page.locator('main input[type=checkbox]').count() == 0, f'matrix missing, incomplete ({shown}/{expected}) or editable')
            inv = m.locator('tbody tr', has_text='Invite staff')
            must(inv.count() == 1 and 'Yes' not in inv.locator('td[data-label="Platform admin"]').inner_text(), 'matrix says the platform admin can invite')
            snap(page, 'admin-roles__matrix__en__1440', full=False)
            return {'pagesChecked': 7, 'matrixRows': shown}
        check('D4 · platform admin pages show no clinical content; chart routes are refused; the permission matrix is read-only', t_admin_no_clinical)

    # ================================ E · PERMISSIONS, PORTALS, RESPONSIVE ===================================
    if 'E' in SECTIONS:
        def t_portals():
            sign_in(page, 'patient', reset=True)
            out = {}
            for who in ('patient', 'doctor', 'reception', 'lab', 'provider', 'admin', LABDESK, LABREV, LABADMIN):
                sign_in(page, who)
                key = ACC[who]['roleKey']
                go(page, '/' + key)
                ok = page.locator('main h1').count() > 0 and not crashed(page) and blocked_reason(page) is None
                must(ok, f'{who} home did not open')
                out[who] = page.locator('main h1').first.inner_text()[:40]
            return out
        check('E1 · all six portals and the three lab staff accounts open their workspace', t_portals)

        def t_denials():
            cases = [('patient', '/doctor'), ('patient', '/reception'), ('patient', '/lab'), ('patient', '/provider'), ('patient', '/admin'),
                     ('reception', '/provider/doctors'), ('lab', '/admin/users'), ('provider', '/admin/users'), ('doctor', '/lab/bookings'),
                     (LABDESK, '/lab/queue'), (LABADMIN, '/lab/review/LR-101'), ('admin', '/patient/reports')]
            bad = []
            for who, path in cases:
                sign_in(page, who)
                go(page, path, 300)
                if 'isn’t available to your account' not in page.locator('body').inner_text():
                    bad.append((who, path))
            must(not bad, f'routes not refused: {bad}')
            sign_in(page, 'patient')
            go(page, '/patient/reports/LR-101')
            must('not authorized to view this document' in page.locator('body').inner_text(), 'unreleased result opened by URL')
            return f'{len(cases)} cross-portal routes refused; unreleased result refused'
        check('E2 · direct routes: every portal refuses other roles; unreleased results refuse direct links', t_denials)

        SCREENS = [
            ('lab', '/lab', 'lab-dashboard'), (LABREV, '/lab/review/LR-101', 'lab-review'), ('lab', '/lab/bookings', 'lab-bookings'),
            ('patient', '/patient/reports', 'patient-reports'), ('patient', '/patient/record', 'patient-record'),
            ('provider', '/provider', 'provider-dashboard'), (LABADMIN, '/provider/doctors', 'provider-staff'), (LABADMIN, '/provider/branches', 'provider-branches'),
            ('provider', '/provider/patients/P-1002', 'provider-patient'), ('admin', '/admin', 'admin-overview'), ('admin', '/admin/users', 'admin-users'),
            ('admin', '/admin/roles', 'admin-roles'), ('admin', '/admin/providers/pr4', 'admin-provider')]

        def t_responsive():
            c2, pg2 = new_page(390, 844)
            go(pg2, '/login', 200)
            put_state(pg2, state(page))
            res, bad = [], []
            for w, pgx in ((1440, page), (390, pg2)):
                for lang in ('en', 'ar'):
                    for who, path, name in SCREENS:
                        sign_in(pgx, who, lang=lang)
                        go(pgx, path, 350)
                        ov = overflow(pgx)
                        d = pgx.evaluate('document.documentElement.dir')
                        ok = ov <= 1 and d == ('rtl' if lang == 'ar' else 'ltr') and not crashed(pgx) and blocked_reason(pgx) is None
                        if not ok:
                            bad.append((name, w, lang, ov, d))
                        res.append({'screen': name, 'w': w, 'lang': lang, 'overflow': ov, 'dir': d})
                        snap(pgx, f'{name}__{lang}__{w}', full=(w == 390))
            c2.close()
            must(not bad, f'responsive / RTL problems: {bad}')
            return f'{len(res)} captures, no horizontal overflow, dir correct'
        check('E3 · changed screens at 1440 and 390 px in English and Arabic: no horizontal overflow, correct direction', t_responsive)


    br.close()

unexpected = [e for e in errors if 'mm-test-crash' not in e[0]]
report = {
    'base': BASE,
    'sections': sorted(SECTIONS),
    'run': run,
    'passed': sum(r['ok'] for r in results),
    'failed': sum(not r['ok'] for r in results),
    'results': results,
    'console_errors_total': len(errors),
    'console_errors_unexpected': unexpected[:20],
    'screenshots': shots
}
json.dump(report, open(os.path.join(OUT, 'phase2bfinal-e2e-report.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
print(f"\n=== {report['passed']} passed, {report['failed']} failed; console errors: {len(errors)} total, {len(unexpected)} unexpected ===")
