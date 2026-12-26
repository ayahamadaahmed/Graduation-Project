"""Phase 2A acceptance tests — drives the running demo in Chromium (MM_BASE, default http://localhost:5179).
Usage: python -I phase2a_e2e.py <evidence_dir>
Writes screenshots and phase2a-e2e-report.json only into <evidence_dir>. Changes no project source file.
Cross-role checks switch the signed-in demo account in the SAME browser storage, which is exactly how the
demo shares state between portals (localStorage 'medmind-demo-v5')."""
import json, os, sys, re
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

BASE = os.environ.get('MM_BASE', 'http://localhost:5179')
OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
results, shots = [], []
KEY = 'medmind-demo-v5'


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

    def go(pg, path, wait=500):
        pg.goto(BASE + path)
        pg.wait_for_load_state('networkidle')
        pg.wait_for_timeout(wait)

    def sign_in(pg, role, lang='en', reset=False):
        if reset:
            # Demo reset: clear storage, then let the app write a fresh seed (with seedDate) before switching account.
            pg.evaluate("k => localStorage.removeItem(k)", KEY)
            pg.goto(BASE + '/login'); pg.wait_for_load_state('networkidle'); pg.wait_for_timeout(300)
            must(state(pg).get('seedDate'), 'app did not write a fresh seed after reset')
        pg.evaluate("""([user, lang, reset, k]) => {
            let s = {}; try { s = JSON.parse(localStorage.getItem(k)) || {} } catch (e) {}
            s.user = user; s.token = 'mock-jwt-token-' + user.roleKey; s.lang = lang;
            localStorage.setItem(k, JSON.stringify(s)); }""", [acc[role], lang, reset, KEY])

    def state(pg):
        return pg.evaluate("k => JSON.parse(localStorage.getItem(k) || '{}')", KEY)

    def snap(pg, name, full=False):
        fn = name + '.png'
        pg.screenshot(path=os.path.join(OUT, fn), full_page=full)
        shots.append(fn)
        return fn

    def send(pg, text):
        n = pg.locator('[data-testid="msg-ai"]').count()
        pg.fill('input[aria-label="Message the demo assistant"], input[aria-label="رسالة إلى المساعد التجريبي"]', text)
        pg.keyboard.press('Enter')
        pg.wait_for_function("n => document.querySelectorAll('[data-testid=\"msg-ai\"]').length > n", arg=n, timeout=6000)
        pg.wait_for_timeout(150)
        return pg.locator('[data-testid="msg-ai"]').last

    c, page = new_page()
    go(page, '/login')
    accounts = page.evaluate("async () => (await import('/src/data/mockAdmin.js')).DEMO_ACCOUNTS")
    acc = {a['roleKey']: a for a in accounts}

    # ---- 1/2/3/4/5: assistant renders every reply type, actions work --------------------------
    def t_reply_types():
        sign_in(page, 'patient', reset=True)
        go(page, '/patient/assistant')
        seen = {}
        for q in ['hello', 'What does my latest CBC report say?', 'What medications are in my record?', 'Book an appointment',
                  'show my appointments', 'find a doctor in Giza', 'what is the weather', 'Ask the front desk for help']:
            m = send(page, q)
            seen[q] = {'text': m.inner_text()[:160], 'links': m.locator('a.btn').count(), 'escalate': m.locator('[data-testid="esc-open"]').count()}
        must(page.locator('[data-testid="error-boundary"]').count() == 0, 'error screen shown')
        must(page.locator('[data-testid="msg-ai"]').count() >= 9, 'replies missing')
        snap(page, 'assistant__reply-types__en__1440', full=True)
        return seen
    check('1 · assistant renders greeting, report, medication, booking, appointments, discovery, fallback and escalation replies without a crash', t_reply_types)

    def t_no_invented():
        go(page, '/patient/assistant')
        m = send(page, 'What does my latest CBC report say?').inner_text()
        st = state(page)
        cbc = next((r for r in (st.get('reports') or []) if r.get('patientId') == 'P-1002' and r.get('status') == 'Released' and 'cbc' in r.get('name', '').lower()), None)
        must(cbc is not None, 'no released CBC for the demo patient in state')
        vals = [str(r.get('value')) for r in cbc['results'][:6]]
        missing = [v for v in vals if v not in m]
        must(not missing, f'values not read back: {missing}')
        must(not re.search(r'\bnormal\b|no acute|abnormalit', m, re.I), 'clinical conclusion in reply')
        return {'values_read_back': vals}
    check('3 · report reply repeats the record values exactly and draws no clinical conclusion', t_no_invented)

    def t_action_nav():
        go(page, '/patient/assistant')
        m = send(page, 'Book an appointment')
        m.locator('a.btn', has_text='Start a booking request').click()
        page.wait_for_load_state('networkidle')
        must(page.url.endswith('/patient/book'), f'action went to {page.url}')
        return page.url
    check('2 · an assistant action button navigates to its screen', t_action_nav)

    def t_attachment():
        go(page, '/patient/assistant')
        page.click('button[aria-label^="Attach a file"]')
        m = send(page, 'hello').inner_text()
        must("can't open attachments" in m, 'attachment note missing')
        return 'attachment note shown'
    check('1b · demo attachment gets an honest "not uploaded or read" note', t_attachment)

    def t_emergency():
        go(page, '/patient/assistant')
        m = send(page, 'I have chest pain')
        txt = m.locator('.bub').inner_text()  # bubble only (the timestamp sits outside it)
        must(m.locator('.notice.err').count() == 1, 'no emergency notice')
        must('triage' in txt.lower(), 'no triage disclaimer')
        must(not re.search(r'\d', txt), 'reply contains a number')
        must(m.locator('[data-testid="esc-open"]').count() == 0, 'emergency reply offers a front-desk request')
        snap(page, 'assistant__emergency__en__1440')
        return txt[:200]
    check('5 · emergency input shows guidance, no number, no escalation, says it is not triage', t_emergency)

    # ---- 6/7/8/9: escalation across portals -----------------------------------------------------
    esc = {}

    def t_create():
        sign_in(page, 'patient', reset=True)
        go(page, '/patient/assistant')
        m = send(page, 'Ask the front desk for help')
        m.locator('[data-testid="esc-open"]').click()
        form = page.locator('[data-testid="esc-form"]')
        must(form.count() == 1, 'confirm form missing')
        form.locator('select').nth(1).select_option('booking')
        form.locator('textarea').fill('Please help me move my visit to an evening slot.')
        snap(page, 'assistant__escalation-confirm__en__1440')
        btn = form.locator('[data-testid="esc-submit"]')
        # repeated clicks in the same moment
        btn.evaluate("b => { b.click(); b.click(); b.click(); }")
        page.wait_for_timeout(400)
        lst = state(page).get('escalations') or []
        mine = [e for e in lst if e['patientId'] == 'P-1002']
        must(len(mine) == 1, f'expected 1 record, got {len(mine)}')
        e = mine[0]
        must(e['status'] == 'Open' and e['tenantId'] and e['ref'].startswith('ESC-'), 'bad record')
        must('transcript' not in e and 'messages' not in e, 'conversation copied into record')
        card = page.locator('[data-testid="esc-status"]').last
        must(e['ref'] in card.inner_text() and 'Open' in card.inner_text(), 'confirmation lacks ref/status')
        # asking again does not create another
        send(page, 'I want to talk to a human')
        must(len([x for x in (state(page).get('escalations') or []) if x['patientId'] == 'P-1002']) == 1, 'duplicate after re-asking')
        esc.update(e)
        snap(page, 'assistant__escalation-created__en__1440', full=True)
        return {'ref': e['ref'], 'tenant': e['tenantId'], 'fields': sorted(e.keys())}
    check('6/8 · patient creates one front-desk request (triple click → 1 record), sees ref and Open status', t_create)

    def t_reception_sees():
        sign_in(page, 'reception')
        go(page, '/reception/escalations')
        row = page.locator('tr', has_text=esc['ref'])
        must(row.count() == 1, 'request not in reception queue')
        must('Open' in row.inner_text(), 'status not Open at reception')
        go(page, '/reception')
        must(page.locator('[data-testid="dash-esc"]', has_text=esc['ref']).count() == 1, 'not on reception dashboard')
        go(page, '/reception/escalations')
        page.locator('tr', has_text=esc['ref']).locator('button', has_text='View').click()
        dlg = page.locator('[role="dialog"]')
        txt = dlg.inner_text()
        must('evening slot' in txt and 'Penicillin' not in txt and 'Eczema' not in txt, 'detail leaks clinical data or lacks the note')
        snap(page, 'reception__escalation-detail__en__1440')
        dlg.locator('button', has_text='Close').last.click()
        return 'visible on queue and dashboard; detail shows note only'
    check('6 · request appears in the reception queue and dashboard of the same facility; detail has no clinical data', t_reception_sees)

    def t_transitions():
        row = page.locator('tr', has_text=esc['ref'])
        row.locator('button', has_text='Assign to me').click()
        page.wait_for_timeout(200)
        must('Assigned' in page.locator('tr', has_text=esc['ref']).inner_text(), 'not Assigned')
        sign_in(page, 'patient')
        go(page, '/patient/assistant')
        r = page.locator('[data-testid="my-esc-row"]', has_text=esc['ref'])
        must('Assigned' in r.inner_text(), 'patient does not see Assigned')
        sign_in(page, 'reception')
        go(page, '/reception/escalations')
        page.locator('tr', has_text=esc['ref']).locator('button', has_text='Resolve').click()
        dlg = page.locator('[role="dialog"]')
        dlg.locator('button', has_text='Resolve request').click()
        must(dlg.locator('.field-err').count() == 1, 'empty resolution note accepted')
        dlg.locator('textarea').fill('We moved your visit to 6 PM. See Appointments.')
        dlg.locator('button', has_text='Resolve request').click()
        page.wait_for_timeout(200)
        go(page, '/reception/escalations')
        page.locator('.seg button', has_text='All').click()
        must('Resolved' in page.locator('tr', has_text=esc['ref']).inner_text(), 'not Resolved')
        snap(page, 'reception__escalations-queue__en__1440', full=True)
        sign_in(page, 'patient')
        go(page, '/patient/assistant')
        r = page.locator('[data-testid="my-esc-row"]', has_text=esc['ref'])
        must('Resolved' in r.inner_text() and '6 PM' in r.inner_text(), 'patient does not see Resolved + reply')
        snap(page, 'assistant__my-requests-resolved__en__1440', full=True)
        hist = [h['status'] for h in next(e for e in state(page)['escalations'] if e['ref'] == esc['ref'])['history']]
        must(hist == ['Open', 'Assigned', 'Resolved'], f'history {hist}')
        return hist
    check('7 · Open → Assigned → Resolved at reception is reflected on the patient side; resolve needs a note', t_transitions)

    def t_scoping():
        sign_in(page, 'patient', reset=True)
        go(page, '/patient/assistant')
        m = send(page, 'Ask the front desk for help')
        m.locator('[data-testid="esc-open"]').click()
        form = page.locator('[data-testid="esc-form"]')
        form.locator('select').nth(0).select_option('pr2')
        form.locator('[data-testid="esc-submit"]').click()
        page.wait_for_timeout(300)
        e = next(x for x in state(page)['escalations'] if x['patientId'] == 'P-1002')
        must(e['tenantId'] == 'pr2', 'not routed to pr2')
        sign_in(page, 'reception')  # rec1 works at pr1
        go(page, '/reception/escalations')
        page.locator('.seg button', has_text='All').click()
        must(page.locator('tr', has_text=e['ref']).count() == 0, 'pr2 request visible at pr1 reception')
        seeded = page.locator('tbody tr').count()
        # patient sees only their own requests
        sign_in(page, 'patient')
        go(page, '/patient/assistant')
        rows = page.locator('[data-testid="my-esc-row"]')
        must(rows.count() == 1 and 'Tarek' not in page.inner_text('[data-testid="my-escalations"]'), 'patient sees other patients')
        return {'pr2_ref': e['ref'], 'pr1_rows_visible': seeded}
    check('9 · a request sent to another provider is not visible to this reception; patients see only their own', t_scoping)

    def t_reset():
        page.evaluate("k => localStorage.removeItem(k)", KEY)
        sign_in(page, 'patient')
        go(page, '/patient/assistant')
        must(page.locator('[data-testid="my-esc-row"]').count() == 0, 'reset did not clear the request')
        return 'demo reset restores the seed queue'
    check('8b · demo reset (cleared storage) restores the seed queue', t_reset)

    # ---- 10: clinician approval ------------------------------------------------------------------
    def t_approval():
        sign_in(page, 'doctor', reset=True)
        go(page, '/doctor/ai-reports/REP-AI-802')
        must(page.locator('.notice', has_text='AI draft').count() >= 1, 'no draft ribbon')
        snap(page, 'doctor__ai-draft-review__en__1440', full=True)
        page.click('[data-testid="open-approve"]')
        dlg = page.locator('[role="dialog"]')
        must(dlg.locator('textarea').input_value() == '', 'notes pre-filled')
        boxes = dlg.locator('input[type="checkbox"]')
        must(boxes.count() == 5 and all(not boxes.nth(i).is_checked() for i in range(5)), 'checklist pre-ticked')
        submit = dlg.locator('[data-testid="approve-submit"]')
        must(submit.is_disabled(), 'approve enabled before confirmation')
        for i in range(4):
            boxes.nth(i).check()
        must(submit.is_disabled(), 'approve enabled without attestation')
        boxes.nth(4).check()
        must(submit.is_enabled(), 'approve still disabled')
        snap(page, 'doctor__approve-dialog__en__1440')
        submit.click()
        page.wait_for_timeout(200)
        must(page.locator('[data-testid="draft-status"]').inner_text().strip() == 'Approved', 'status not Approved')
        must(page.locator('[data-testid="approved-banner"]').count() == 1, 'no approved banner')
        r = next(x for x in state(page)['reports'] if x['id'] == 'REP-AI-802')
        must(r['doctorApproval']['doctorNotes'] == '' and r['history'][-1]['status'] == 'Approved', 'approval record wrong')
        must(page.locator('[data-testid="open-approve"]').count() == 0, 'approve still offered after decision')
        snap(page, 'doctor__ai-draft-approved__en__1440', full=True)
        # patient now sees it; before approval they would not
        return {'history': r['history']}
    check('10 · approval needs 4 section checks + attestation, nothing pre-filled; approved draft is locked', t_approval)

    def t_reject_and_patient():
        sign_in(page, 'doctor', reset=True)
        go(page, '/doctor/ai-reports/REP-AI-802')
        page.locator('button', has_text='Reject draft').first.click()
        dlg = page.locator('[role="dialog"]')
        dlg.locator('button', has_text='Reject draft').click()
        must(dlg.locator('.field-err').count() == 1, 'empty reason accepted')
        dlg.locator('textarea').fill('Sections do not match the consultation.')
        dlg.locator('button', has_text='Reject draft').click()
        page.wait_for_timeout(200)
        must(page.locator('.notice.err', has_text='Rejected').count() == 1, 'no rejected banner')
        must(page.locator('button', has_text='Review & approve').count() == 0, 'approve still offered after rejection')
        snap(page, 'doctor__ai-draft-rejected__en__1440')
        r = next(x for x in state(page)['reports'] if x['id'] == 'REP-AI-802')
        must(r['status'] == 'Rejected', 'state not Rejected')
        return r['history']
    check('10b · rejection needs a reason; rejected draft shows a banner and cannot be approved', t_reject_and_patient)

    # ---- 11: error boundary ----------------------------------------------------------------------
    def t_boundary():
        sign_in(page, 'patient', reset=True)
        go(page, '/patient?mm-test-crash')
        eb = page.locator('[data-testid="error-boundary"]')
        must(eb.count() == 1, 'no recovery screen')
        txt = eb.inner_text()
        must('Controlled test crash' not in txt and 'at ' not in txt.split('Reference')[0][-40:], 'internals exposed')
        must(page.locator('.tabbar, .side, nav').count() >= 1, 'portal shell gone')
        snap(page, 'error-boundary__portal__en__1440')
        page.locator('[data-testid="error-boundary"] a', has_text='Go to my workspace').click()
        page.wait_for_load_state('networkidle')
        must(page.locator('[data-testid="error-boundary"]').count() == 0 and page.url.endswith('/patient'), 'recovery link failed')
        go(page, '/patient?mm-test-crash=app')
        must(page.locator('[data-testid="error-boundary"]').count() == 1, 'no app-level recovery screen')
        snap(page, 'error-boundary__app__en__1440')
        page.locator('button', has_text='Reload this screen').click()
        page.wait_for_load_state('networkidle')
        must(page.locator('[data-testid="error-boundary"]').count() == 1, 'reload keeps the probe (URL unchanged) — expected')
        sign_in(page, 'patient', lang='ar')
        go(page, '/patient?mm-test-crash')
        must('تعذّر عرض هذه الشاشة' in page.inner_text('[data-testid="error-boundary"]'), 'no Arabic fallback')
        snap(page, 'error-boundary__portal__ar__1440')
        go(page, '/reception')  # 403 pattern still works
        must(page.locator('text=/403|صلاحية|access/i').count() >= 1, '403 pattern missing')
        go(page, '/no-such-page')
        must(page.locator('text=404').count() >= 1, '404 missing')
        return 'portal + app boundaries recover; 403/404 intact'
    check('11 · controlled render error shows a recovery screen (portal and app level, EN/AR) and recovery works', t_boundary)

    # ---- 12: six portals --------------------------------------------------------------------------
    def t_portals():
        out = {}
        for role in ['patient', 'doctor', 'reception', 'provider', 'lab', 'admin']:
            if role not in acc:
                continue
            sign_in(page, role, reset=True)
            go(page, '/' + role)
            must(page.locator('[data-testid="error-boundary"]').count() == 0, f'{role} crashed')
            out[role] = page.inner_text('h1')[:60]
        must(len(out) == 6, f'only {list(out)} portals found in DEMO_ACCOUNTS: {list(acc)}')
        return out
    check('12 · all six portals open for their demo roles', t_portals)

    # ---- 13: responsive + Arabic ------------------------------------------------------------------
    def t_responsive():
        c2, m = new_page(390, 844)
        go(m, '/login')
        res = {}
        for role, path in [('patient', '/patient/assistant'), ('reception', '/reception/escalations'), ('doctor', '/doctor/ai-reports/REP-AI-802')]:
            for lang in ['en', 'ar']:
                m.evaluate("""([user, lang, k]) => { let s = {}; try { s = JSON.parse(localStorage.getItem(k)) || {} } catch (e) {}
                    s.user = user; s.token = 'mock-jwt-token-' + user.roleKey; s.lang = lang; localStorage.setItem(k, JSON.stringify(s)); }""", [acc[role], lang, KEY])
                go(m, path)
                ov = m.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                d = m.evaluate("document.querySelector('[dir]')?.getAttribute('dir')")
                res[f'{role}-{lang}'] = {'overflow': ov, 'dir': d}
                fn = f"{path.strip('/').replace('/', '-')}__{lang}__390"
                m.screenshot(path=os.path.join(OUT, fn + '.png'), full_page=True)
                shots.append(fn + '.png')
                must(ov <= 0, f'{role} {lang} overflows by {ov}px')
                if lang == 'ar':
                    must(d == 'rtl', f'{role} not RTL in Arabic')
        # Arabic assistant reply
        m.evaluate("""([user, k]) => { let s = JSON.parse(localStorage.getItem(k) || '{}'); s.user = user; s.token='mock-jwt-token-patient'; s.lang='ar'; localStorage.setItem(k, JSON.stringify(s)); }""", [acc['patient'], KEY])
        go(m, '/patient/assistant')
        m.fill('input[aria-label="رسالة إلى المساعد التجريبي"]', 'ما هي الأدوية المسجلة بملفي؟')
        m.keyboard.press('Enter')
        m.wait_for_timeout(1200)
        last = m.locator('[data-testid="msg-ai"]').last.inner_text()
        must('الأدوية المسجلة' in last, 'Arabic reply missing')
        m.screenshot(path=os.path.join(OUT, 'assistant__ar-reply__390.png'), full_page=False)
        shots.append('assistant__ar-reply__390.png')
        c2.close()
        return res
    check('13 · changed screens at 390 px: no overflow, RTL in Arabic, Arabic assistant reply', t_responsive)

    # desktop Arabic screenshots of changed screens
    def t_ar_desktop():
        for role, path in [('patient', '/patient/assistant'), ('reception', '/reception/escalations')]:
            sign_in(page, role, lang='ar')
            go(page, path)
            ov = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            must(ov <= 0, f'{path} AR overflow {ov}')
            snap(page, f"{path.strip('/').replace('/', '-')}__ar__1440", full=True)
        return 'ok'
    check('13b · Arabic desktop renders of the assistant and reception queue, no overflow', t_ar_desktop)

    br.close()

# console errors other than the intentional crash probe
unexpected = [e for e in errors if 'mm-test-crash' not in e[0] and 'Controlled test crash' not in e[1]]
report = {
    'base': BASE,
    'passed': sum(r['ok'] for r in results),
    'failed': sum(not r['ok'] for r in results),
    'results': results,
    'console_errors_total': len(errors),
    'console_errors_unexpected': unexpected[:20],
    'screenshots': shots
}
json.dump(report, open(os.path.join(OUT, 'phase2a-e2e-report.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(f"\n=== {report['passed']} passed, {report['failed']} failed; console errors: {len(errors)} total, {len(unexpected)} unexpected ===")
