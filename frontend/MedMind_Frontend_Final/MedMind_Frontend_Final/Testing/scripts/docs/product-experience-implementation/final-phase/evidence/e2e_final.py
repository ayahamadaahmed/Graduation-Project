"""Final-phase end-to-end scenarios A–L, driven through the real MedMind interface (headless Chromium).

  A  in-person visit, pay at the facility: instructions acknowledged -> ready -> desk check-in -> desk completes
  B  online consultation with a required advance payment: readiness -> join -> consent -> doctor ends -> Completed
  C  lab test with preparation (price confirmed by the lab): lab desk -> collection -> results -> review -> release
  D  simulated payment declined -> retry -> exactly one success
  E  provider admin turns every step off: a newly confirmed visit is "Ready - nothing to prepare";
     a visit confirmed before the change keeps its steps
  F  document shared for a visit: the treating doctor opens it, the front desk sees a count only,
     the provider admin sees metadata only
  G  authentication: fresh browser not signed in, guest redirect, wrong password / unknown account, return to the
     requested page, reload, new tab, remember-me off, logout, registration, admin portal
  H  reschedule and cancel with preparation and payment data (nothing paid twice; no automatic refund)
  I  consultation demo controls used at human pace (stay open >= 3 s, react to input)
  J  tenant and resource isolation
  K  care-relationship boundary through a real doctor login (replaces two older suite fixtures that forged a
     doctor identity in localStorage, which the hardened session restore now rightly rejects)
  L  session stability across two tabs of one browser (session-stability patch): sign-out and sign-in in one tab
     are followed by the other, a stale tab cannot write an old session back, records saved by either tab survive,
     remember me on and off

Rules: sign-in through the form; every workflow step through the visible UI. No localStorage / sessionStorage writes
and no calls into the application. Each group runs in a fresh browser context (fresh profile = fresh sample data).
The demo password is read from the source at run time and is never printed or saved.
Usage: python -I e2e_final.py OUTDIR      (MM_BASE=http://localhost:PORT targets another server)
"""
import os, re, sys, json, time, datetime, traceback
from playwright.sync_api import sync_playwright

BASE = os.environ.get('MM_BASE', 'http://localhost:5175').rstrip('/')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
SRC = os.path.join(ROOT, 'frontend', 'medmind-frontend-v4', 'medmind-frontend', 'src')
DEMO_PW = re.search(r"password:\s*'([^']+)'", open(os.path.join(SRC, 'data', 'mockAdmin.js'), encoding='utf-8').read()).group(1)
SAMPLE_PDF = os.path.join(ROOT, 'artifacts', 'final-acceptance-testing', 'evidence', 'synthetic_sample_report.pdf')
OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'e2e-final'))
SHOTS = os.path.join(OUT, 'shots')
os.makedirs(SHOTS, exist_ok=True)

TODAY = datetime.date.today()
def desk_day(d):  # the app's rule: Sunday-Thursday are clinic days; the desk works today or the next workday
    while d.weekday() not in (6, 0, 1, 2, 3):
        d += datetime.timedelta(days=1)
    return d
DESK = desk_day(TODAY)
DESK_LABEL = f"{DESK.strftime('%a')} {DESK.day} {DESK.strftime('%b')}"
PID = 'P-1002'                       # Marwan, the demo patient
OTHER_APPT = 'APT-20470'             # belongs to another patient (P-1001) in the sample data
OTHER_PATIENT = 'P-1004'             # has no visits at pr1 in the sample data
DOC_TITLE = 'E2E synthetic referral letter (demo)'
REG_PW = 'Demo-Tester-2026'          # fictional password for the throw-away registered account
# Times the demo patient already holds in the seed: a new booking must not clash with them.
SEED_TIMES = set()
for blk in open(os.path.join(SRC, 'data', 'mockAppointments.js'), encoding='utf-8').read().split("id: 'APT-")[1:]:
    if f"patientId: '{PID}'" in blk:
        m = re.search(r"time: '(\d{2}:\d{2})'", blk)
        if m:
            SEED_TIMES.add(m.group(1))

RESULTS = []
def ok(sc, cond, msg, **info):
    RESULTS.append({'scenario': sc, 'ok': bool(cond), 'check': msg, **({'info': info} if info else {})})
    extra = ('  ' + json.dumps(info, ensure_ascii=True)[:300]) if info else ''
    print(('PASS ' if cond else 'FAIL ') + f'[{sc}] {msg}{extra}', flush=True)
    return bool(cond)

HOME = {'marwan@demo.med': '/patient', 'salma@demo.med': '/doctor', 'rec1@demo.med': '/reception', 'labdesk@demo.med': '/reception',
        'lab2@demo.med': '/lab', 'labreview@demo.med': '/lab', 'padmin@demo.med': '/provider', 'admin@demo.med': '/admin'}


class UI:
    def __init__(self, ctx, tag):
        self.ctx, self.tag = ctx, tag
        self.pg = ctx.new_page()
        self.home = '/'
        self.errors = []
        self.watch(self.pg)

    def watch(self, pg):
        pg.on('pageerror', lambda e: self.errors.append(str(e)))
        pg.on('console', lambda m: self.errors.append('console: ' + m.text) if m.type == 'error' else None)

    def go(self, path, ms=350):
        self.pg.goto(BASE + path)
        self.pg.wait_for_load_state('networkidle')
        self.pg.wait_for_timeout(ms)

    def shot(self, name, full=False):
        self.pg.screenshot(path=os.path.join(SHOTS, f'{self.tag}-{name}.png'), full_page=full)

    def login(self, email, password=None, admin=False, remember=True, expect=True):
        pg = self.pg
        self.go('/login?portal=admin' if admin else '/login', 200)
        pg.fill('input[type=email]', email)
        pg.fill('input[autocomplete="current-password"]', password or DEMO_PW)
        rm = pg.get_by_label('Remember me on this browser')
        if rm.count() and rm.is_checked() != remember:
            rm.click()
        pg.click('button[type=submit]')
        self.home = HOME.get(email, '/patient')
        if expect:
            pg.wait_for_url(f'**{self.home}', timeout=10000)
        pg.wait_for_load_state('networkidle')
        pg.wait_for_timeout(300)

    def sign_out(self):
        pg = self.pg
        pg.keyboard.press('Escape')
        if not (pg.locator('.sb-user').count() and pg.locator('.sb-user').first.is_visible()):
            self.go(self.home, 300)   # e.g. after a refused page (403), which has no account menu
        pg.locator('.sb-user').first.click()
        pg.wait_for_timeout(150)
        pg.get_by_role('menu').get_by_role('button', name='Sign out').click()
        pg.wait_for_url('**/login', timeout=8000)

    def row(self, text, ms=6000):
        loc = self.pg.locator('table tbody tr').filter(has_text=text).first
        try:
            loc.wait_for(state='visible', timeout=ms)
        except Exception:
            pass
        return loc

    def main_text(self):
        return self.pg.locator('main').inner_text()


# ---------------------------------------------------------------- shared steps (all through the UI)
def pick_day(tp, label):
    day = tp.locator(f'.tp-days button[aria-label^="{label}"]')
    if day.count() == 0 and tp.get_by_role('button', name='Next week').count():
        tp.get_by_role('button', name='Next week').click()
        day = tp.locator(f'.tp-days button[aria-label^="{label}"]')
    day.click()


def finish_booking(ui, tp, avoid):
    pg = ui.pg
    pg.wait_for_timeout(250)
    slots = tp.locator('.tp-slots button:not([disabled])')
    chosen = None
    for i in range(slots.count()):
        t = re.search(r'\d{2}:\d{2}', slots.nth(i).inner_text()).group(0)
        if t not in avoid:
            slots.nth(i).click()
            chosen = t
            break
    assert chosen, 'no free slot that avoids the patient\'s other times'
    pg.locator('.tp-bar').get_by_role('button').click()
    pg.get_by_test_id('step-review').wait_for()
    pol = pg.get_by_test_id('review-policy')
    policy = pol.get_attribute('data-policy') if pol.count() else None
    pg.get_by_test_id('booking-submit').click()
    pg.get_by_test_id('booking-result').wait_for()
    return {'ref': pg.get_by_test_id('booking-ref').inner_text().strip(), 'time': chosen, 'policy': policy,
            'result': pg.get_by_test_id('booking-result').inner_text()}


def book_doctor(ui, visit, day_label=None, avoid=()):
    pg = ui.pg
    ui.go('/patient/book?doctor=d1')
    sv = pg.get_by_test_id('step-visit')
    sv.wait_for()
    sv.locator('button.opt', has_text=visit).first.click()
    pg.get_by_role('button', name='Continue to next step').click()
    tp = pg.get_by_test_id('time-picker')
    tp.wait_for()
    if day_label:
        pick_day(tp, day_label)
    return finish_booking(ui, tp, avoid)


def book_lab(ui, avoid=()):
    pg = ui.pg
    ui.go('/patient/providers/pr4')
    tests = pg.get_by_test_id('lab-tests').locator('a')
    tests.first.wait_for()
    name = tests.first.locator('b').inner_text().strip()
    tests.first.click()
    pg.wait_for_url('**/patient/book?provider=**')
    tp = pg.locator('.tp')
    tp.wait_for()
    pick_day(tp, DESK_LABEL)
    b = finish_booking(ui, tp, avoid)
    b['test'] = name
    return b


def desk_confirm(ui, ref):
    pg = ui.pg
    ui.go(f'/reception/requests?view=pending&q={ref}')
    r = ui.row(ref)
    if r.count() == 0:
        return False
    r.get_by_role('button', name='Confirm request').click()
    pg.wait_for_timeout(400)
    n = pg.locator('.notice.success').first
    return n.count() == 1 and 'confirmed' in n.inner_text().lower()


def desk_board(ui, ref, time_, button):
    pg = ui.pg
    ui.go('/reception')
    pg.locator('input[aria-label="Day"]').fill(DESK.isoformat())
    pg.wait_for_timeout(500)
    r = ui.row(ref, 3000)
    if r.count() == 0:
        r = pg.locator('table tbody tr').filter(has_text=time_).filter(has_text='Marwan').first
    btn = r.get_by_role('button', name=button)
    if btn.count() == 0:
        return f'no "{button}" button'
    btn.click()
    pg.wait_for_timeout(350)
    return r.locator('.badge').first.inner_text().strip()


def readiness(pg):
    c = pg.get_by_test_id('prep-readiness')
    return c.get_attribute('data-state') if c.count() else None


def attempts(pg):
    return pg.locator('[data-testid="prep-attempts"] li').count()


def confirm_details_and_form(pg):
    pg.get_by_test_id('prep-phone').fill('01012345678')
    pg.get_by_test_id('prep-confirm-info').click()
    pg.wait_for_timeout(300)
    pg.get_by_test_id('prep-form-companion').select_option('no')
    pg.get_by_test_id('prep-form-save').click()
    pg.wait_for_timeout(300)


def pay(pg, outcome):
    pg.get_by_test_id('prep-pay').click()
    pg.get_by_test_id('prep-sim').wait_for()
    pg.get_by_test_id('sim-pay-success' if outcome == 'ok' else 'sim-pay-fail').click()
    pg.wait_for_timeout(400)


def sim_open(pg):
    return pg.evaluate("() => !!document.querySelector('aside.tc-panel details.tc-sim')?.open")


# ---------------------------------------------------------------- G · authentication (own context)
def scenario_g(br):
    ctx = br.new_context(viewport={'width': 1280, 'height': 900})
    ui = UI(ctx, 'G')
    pg = ui.pg
    ui.go('/')
    ok('G', pg.locator('.sb-user').count() == 0, 'a fresh browser (sample data present) is not treated as signed in (D-2)')
    ui.go('/patient/appointments', 500)
    ok('G', '/login' in pg.url and pg.get_by_test_id('signin-required').count() == 1, 'guest on a protected page is sent to sign in with a notice', url=pg.url.replace(BASE, ''))
    ok('G', pg.input_value('input[type=email]') == '' and pg.input_value('input[autocomplete="current-password"]') == '', 'sign-in form starts empty (no pre-filled demo credentials)')
    ui.shot('guest-redirect')
    pg.fill('input[type=email]', 'marwan@demo.med'); pg.fill('input[autocomplete="current-password"]', 'Wrong-Password-2026'); pg.click('button[type=submit]'); pg.wait_for_timeout(400)
    e1 = pg.locator('.notice.err').first.inner_text() if pg.locator('.notice.err').count() else ''
    ok('G', '/login' in pg.url and e1, 'wrong password is refused (D-3)', message=e1[:120])
    pg.fill('input[type=email]', 'nobody@demo.med'); pg.fill('input[autocomplete="current-password"]', DEMO_PW); pg.click('button[type=submit]'); pg.wait_for_timeout(400)
    e2 = pg.locator('.notice.err').first.inner_text() if pg.locator('.notice.err').count() else ''
    ok('G', '/login' in pg.url and e2 and e2 == e1, 'unknown account is refused with the same message (no account discovery)')
    pg.fill('input[type=email]', 'marwan@demo.med'); pg.fill('input[autocomplete="current-password"]', DEMO_PW); pg.click('button[type=submit]')
    pg.wait_for_url('**/patient/appointments', timeout=10000)
    ui.home = '/patient'
    ok('G', pg.url.endswith('/patient/appointments'), 'correct sign-in returns to the requested page')
    ui.go('/patient/record')
    ok('G', '/patient/record' in pg.url, 'direct navigation right after sign-in keeps the session')
    pg.reload(); pg.wait_for_load_state('networkidle'); pg.wait_for_timeout(300)
    ok('G', '/patient/record' in pg.url, 'reload keeps the session')
    t2 = ctx.new_page(); ui.watch(t2); t2.goto(BASE + '/patient'); t2.wait_for_load_state('networkidle'); t2.wait_for_timeout(300)
    ok('G', '/login' not in t2.url and t2.url.endswith('/patient'), 'remember me on: a new tab is signed in'); t2.close()
    ui.go('/doctor', 400)
    ok('G', pg.get_by_text('This workspace isn’t available to your account').count() == 1, 'patient cannot open the doctor workspace')
    ui.sign_out()
    ui.go('/patient', 400)
    ok('G', '/login' in pg.url, 'after sign-out the patient pages need sign-in again')
    t3 = ctx.new_page(); ui.watch(t3); t3.goto(BASE + '/patient'); t3.wait_for_load_state('networkidle'); t3.wait_for_timeout(300)
    ok('G', '/login' in t3.url, 'after sign-out a new tab is signed out too'); t3.close()
    ui.login('marwan@demo.med', remember=False)
    t4 = ctx.new_page(); ui.watch(t4); t4.goto(BASE + '/patient'); t4.wait_for_load_state('networkidle'); t4.wait_for_timeout(300)
    ok('G', '/login' in t4.url, 'remember me off: a new tab starts signed out'); t4.close()
    pg.reload(); pg.wait_for_load_state('networkidle'); pg.wait_for_timeout(300)
    ok('G', pg.url.endswith('/patient'), 'remember me off: the original tab stays signed in across reload')
    ui.sign_out()
    # registration (fictional data)
    pg.get_by_role('link', name=re.compile('New to MedMind')).click(); pg.wait_for_url('**/register'); pg.wait_for_timeout(300)
    pg.locator('summary', has_text='Demo-only self-registration').click()
    pg.fill('#r-name', 'Nadia E2E Tester'); pg.fill('#r-nationalId', '29802021234561'); pg.fill('#r-dob', '1998-02-02')
    pg.locator('#r-gender').select_option('Female'); pg.fill('#r-email', 'nadia.e2e@example.com'); pg.fill('#r-phone', '01098765432')
    pg.fill('#r-district', 'Heliopolis'); pg.fill('#r-password', 'Short-12'); pg.fill('#r-confirm', 'Short-12')
    pg.locator('label.check').last.click()
    pg.get_by_role('button', name='Create demo patient').click(); pg.wait_for_timeout(400)
    ok('G', '/register' in pg.url and pg.locator('.field-err').count() >= 1, 'registration refuses a password under 10 characters')
    pg.fill('#r-password', REG_PW); pg.fill('#r-confirm', REG_PW)
    pg.get_by_role('button', name='Create demo patient').click()
    pg.wait_for_url('**/patient', timeout=10000); pg.wait_for_timeout(300)
    ok('G', 'Nadia' in pg.locator('.sb-user').first.inner_text(), 'valid registration creates and signs in the demo patient')
    ui.sign_out()
    ui.login('nadia.e2e@example.com', password='Wrong-Password-2026', expect=False)
    ok('G', '/login' in pg.url, 'registered account: wrong password refused')
    ui.login('nadia.e2e@example.com', password=REG_PW, expect=False)
    ok('G', pg.url.endswith('/patient'), 'registered account: its own password signs in')
    ui.sign_out()
    ui.login('marwan@demo.med', admin=True, expect=False)
    ok('G', '/admin' not in pg.url, 'patient credentials do not open the platform console', url=pg.url.replace(BASE, ''))
    ui.shot('admin-portal-patient')
    errs = list(ui.errors)
    ctx.close()
    return errs


# ---------------------------------------------------------------- E · no requirements (own context)
def scenario_e(br):
    ctx = br.new_context(viewport={'width': 1280, 'height': 900})
    ui = UI(ctx, 'E')
    pg = ui.pg
    used = set(SEED_TIMES)
    ui.login('marwan@demo.med')
    X = book_doctor(ui, 'In-person', None, used); used.add(X['time'])
    ui.sign_out()
    ui.login('rec1@demo.med')
    ok('E', desk_confirm(ui, X['ref']), 'visit X confirmed before the settings change', ref=X['ref'])
    ui.sign_out()
    ui.login('padmin@demo.med')
    ui.go('/provider/preparation', 400)
    form = pg.get_by_test_id('prep-settings')
    if form.get_attribute('data-visit') != 'In-person':
        pg.get_by_role('radio', name='In-person visits').click(); pg.wait_for_timeout(200)
    ok('E', pg.get_by_test_id('prep-pay-required-advance').count() == 0, 'a required advance payment is not offered for in-person visits')
    pg.get_by_test_id('prep-pay-none').check()
    sels = pg.locator('[data-testid^="prep-step-"] select')
    for i in range(sels.count()):
        sels.nth(i).select_option('off')
    pg.get_by_test_id('prep-settings-save').click(); pg.wait_for_timeout(300)
    ok('E', pg.get_by_test_id('prep-settings-saved').count() == 1, 'provider admin saves: no payment, every step off', steps=sels.count())
    ui.shot('settings-all-off', True)
    ui.sign_out()
    ui.login('marwan@demo.med')
    Y = book_doctor(ui, 'In-person', None, used); used.add(Y['time'])
    ok('E', Y['policy'] == 'none', 'review shows the new policy for the new request', policy=Y['policy'])
    ui.sign_out()
    ui.login('rec1@demo.med')
    ok('E', desk_confirm(ui, Y['ref']), 'visit Y confirmed after the settings change', ref=Y['ref'])
    ui.sign_out()
    ui.login('marwan@demo.med')
    ui.go(f'/patient/prepare/{Y["ref"]}', 400)
    none = pg.get_by_test_id('prep-none')
    ok('E', none.count() == 1 and 'Ready · nothing to prepare' in none.inner_text(), 'no requirements -> "Ready · nothing to prepare"')
    ok('E', pg.get_by_test_id('prep-pay').count() == 0, 'nothing to pay for visit Y')
    ui.shot('Y-ready-nothing', True)
    ui.go(f'/patient/prepare/{X["ref"]}', 400)
    ok('E', pg.get_by_test_id('prep-item-instructions').count() == 1, 'visit X (confirmed earlier) keeps its preparation steps')
    errs = list(ui.errors)
    ctx.close()
    return errs


# ---------------------------------------------------------------- K · care relationship (own context)
def scenario_k(br):
    """Dr. Salma (d1, pr1) has no visit with P-1003 (whose pr1 visit APT-20471 is with another pr1 doctor, d3)
    or with P-1004 (pr2/pr4 visits only) in the sample data."""
    ctx = br.new_context(viewport={'width': 1280, 'height': 900})
    ui = UI(ctx, 'K')
    pg = ui.pg
    ui.login('salma@demo.med')
    ui.go('/doctor/schedule', 500)
    sched = ui.main_text()
    ui.go('/doctor/patients', 500)
    plist = ui.main_text()
    ok('K', 'Marwan' in plist and 'Patient A' in sched + plist, "control: the doctor's own patients are listed (Marwan, Patient A)")
    ok('K', 'Tarek Mahmoud' not in sched + plist and 'APT-20471' not in sched + plist,
       "another doctor's confirmed visit at the same provider (APT-20471, d3) is not on this doctor's schedule or patient list")
    for pid, rid in (('P-1003', 'R-5'), ('P-1004', 'LR-102')):
        ui.go(f'/doctor/patients/{pid}', 400)
        ok('K', 'You can’t open this chart' in ui.main_text(), f'chart of {pid} (no visit with this doctor) is refused by direct URL')
        ui.go(f'/doctor/patients/{pid}/reports/{rid}', 400)
        ok('K', 'isn’t available' in ui.main_text(), f'report {rid} of {pid} is refused by direct URL')
    ui.shot('chart-refused')
    ui.go('/doctor/patients/P-1002', 400)
    ok('K', 'You can’t open this chart' not in ui.main_text(), 'control: the chart of a patient with a confirmed visit with this doctor opens')
    ui.sign_out()
    errs = list(ui.errors)
    ctx.close()
    return errs


DENY = 'This workspace isn’t available to your account'


def who(ui):
    loc = ui.pg.locator('.sb-user')
    return loc.first.inner_text().replace('\n', ' / ') if loc.count() and loc.first.is_visible() else ''


def conv_count(pg):
    return pg.locator('[data-testid="conv-item"]').count()


def ask(pg, q):
    n0 = pg.get_by_test_id('msg-ai').count()
    pg.locator('input[aria-label="Message the demo assistant"]').fill(q)
    pg.keyboard.press('Enter')
    pg.wait_for_function("n => document.querySelectorAll('[data-testid=msg-ai]').length > n", arg=n0, timeout=12000)


def switch_lang_and_back(pg):
    # An ordinary, persisted change made by a tab (the language is part of the stored demo).
    pg.get_by_role('button', name='العربية').first.click()
    pg.wait_for_function("() => document.documentElement.dir === 'rtl'", timeout=5000)
    pg.get_by_role('button', name='English').first.click()
    pg.wait_for_function("() => document.documentElement.dir === 'ltr'", timeout=5000)


def scenario_l(br):
    """Two tabs of one browser profile share the stored demo (localStorage); each tab has its own sessionStorage."""
    errs = []
    # ---- remember me on
    ctx = br.new_context(viewport={'width': 1280, 'height': 900})
    t1, t2 = UI(ctx, 'L-tab1'), UI(ctx, 'L-tab2')
    t1.login('marwan@demo.med'); t1.home = t2.home = '/patient'
    t2.go('/patient', 400)
    ok('L', 'Marwan' in who(t2), 'remember me on: a second tab of the same browser opens signed in', tab2=who(t2))
    t1.pg.reload(); t2.pg.reload(); t1.pg.wait_for_load_state('networkidle'); t2.pg.wait_for_load_state('networkidle')
    ok('L', 'Marwan' in who(t1) and 'Marwan' in who(t2), 'reloading both tabs keeps the valid session')
    t2.go('/patient/assistant', 400)
    n0 = conv_count(t2.pg)
    t1.go('/patient/assistant', 400)
    ask(t1.pg, 'When is my next appointment?')
    t2.pg.wait_for_function("n => document.querySelectorAll('[data-testid=conv-item]').length > n", arg=n0, timeout=6000)
    ok('L', conv_count(t2.pg) > n0, 'a record saved in tab 1 (assistant conversation) appears in the open tab 2', before=n0, after=conv_count(t2.pg))
    t1.sign_out()
    t2.pg.wait_for_url('**/login*', timeout=6000)
    ok('L', '/login' in t2.pg.url and not who(t2), 'signing out in tab 1 signs out the open tab 2 without a reload', tab2=t2.pg.url.replace(BASE, ''))
    switch_lang_and_back(t2.pg)
    t1.go('/patient', 400)
    ok('L', '/login' in t1.pg.url, 'an unrelated change saved by tab 2 after the sign-out does not bring the session back', tab1=t1.pg.url.replace(BASE, ''))
    urls = {}
    for path in ['/patient', '/patient/appointments', '/patient/record', '/doctor', '/reception', '/lab', '/provider']:
        t2.go(path, 250); urls[path] = t2.pg.url.replace(BASE, '')
    t1.pg.reload(); t1.pg.wait_for_load_state('networkidle')
    ok('L', all('/login' in u for u in urls.values()) and '/login' in t1.pg.url, 'after sign-out, reloads and direct navigation to protected routes go to sign-in in both tabs', urls=urls)
    t1.login('salma@demo.med'); t1.home = t2.home = '/doctor'
    t2.go('/doctor', 400)
    ok('L', 'Salma' in who(t2) and who(t1) == who(t2), 'signing in as another demo account: both tabs show the same single identity', tab1=who(t1), tab2=who(t2))
    t2.go('/patient', 400)
    ok('L', DENY in t2.pg.locator('body').inner_text(), 'the earlier patient identity is gone: tab 2 cannot open the patient workspace')
    t2.go('/doctor', 300)
    t2.sign_out()
    t1.pg.wait_for_url('**/login*', timeout=6000)
    ok('L', '/login' in t1.pg.url and not who(t1), 'signing out in tab 2 signs out the open tab 1 without a reload')
    t1.login('marwan@demo.med'); t1.home = '/patient'
    t1.go('/patient/assistant', 400)
    ok('L', conv_count(t1.pg) >= 1, 'records saved before the sign-outs are intact after signing in again', conversations=conv_count(t1.pg))
    t1.shot('after-sign-in-again')
    errs += t1.errors + t2.errors
    ctx.close()
    # ---- remember me off
    ctx = br.new_context(viewport={'width': 1280, 'height': 900})
    t1, t2 = UI(ctx, 'L-off-tab1'), UI(ctx, 'L-off-tab2')
    t1.login('marwan@demo.med', remember=False); t1.home = '/patient'
    t2.go('/patient', 400)
    ok('L', '/login' in t2.pg.url, 'remember me off: a new tab starts as a guest', tab2=t2.pg.url.replace(BASE, ''))
    switch_lang_and_back(t2.pg)
    t1.pg.reload(); t1.pg.wait_for_load_state('networkidle')
    ok('L', 'Marwan' in who(t1), "remember me off: the guest tab's saves do not sign the first tab out; its reload keeps the session")
    t1.sign_out()
    t1.pg.reload(); t1.pg.wait_for_load_state('networkidle'); t2.go('/patient', 300)
    ok('L', '/login' in t1.pg.url and '/login' in t2.pg.url, 'remember me off: after sign-out, neither tab is signed in after reload')
    errs += t1.errors + t2.errors
    ctx.close()
    return errs


# ---------------------------------------------------------------- A B C D F H I J · one shared context
def scenario_main(br):
    ctx = br.new_context(viewport={'width': 1280, 'height': 900})
    ui = UI(ctx, 'M')
    pg = ui.pg
    used = set(SEED_TIMES)

    # 1 · patient requests four visits
    ui.login('marwan@demo.med')
    A = book_doctor(ui, 'In-person', DESK_LABEL, used); used.add(A['time'])
    ok('A', A['policy'] == 'at-facility' and 'Not confirmed yet' in A['result'], 'in-person request: pay at the facility; "Not confirmed yet"', ref=A['ref'], time=A['time'])
    B = book_doctor(ui, 'Online', None, used); used.add(B['time'])
    ok('B', B['policy'] == 'required-advance', 'online request: required advance payment shown before submitting', ref=B['ref'])
    D = book_doctor(ui, 'Online', None, used); used.add(D['time'])
    ok('D', bool(D['ref']), 'second online request created', ref=D['ref'])
    C = book_lab(ui, used); used.add(C['time'])
    ok('C', C['policy'] == 'price-pending', 'lab request: price confirmed by the lab, no online payment', ref=C['ref'], test=C['test'])
    ui.go(f'/patient/prepare/{A["ref"]}')
    ok('A', pg.get_by_test_id('prep-awaiting').count() == 1, 'preparation opens only after the desk confirms')
    ui.go('/patient/reports', 400)
    reports_before = pg.locator('table tbody tr').filter(has_text=C['test']).count()
    ui.sign_out()

    # 2 · desks confirm (each desk sees only its own organisation)
    ui.login('rec1@demo.med')
    for sc, b in (('A', A), ('B', B), ('D', D)):
        ok(sc, desk_confirm(ui, b['ref']), f'clinic front desk confirms {b["ref"]}')
    ui.go(f'/reception/requests?view=all&q={C["ref"]}', 500)
    ok('J', pg.locator('table tbody tr').filter(has_text=C['ref']).count() == 0, 'clinic front desk (pr1) does not see the lab booking (pr4)')
    ui.sign_out()
    ui.login('labdesk@demo.med')
    ok('C', desk_confirm(ui, C['ref']), 'lab front desk confirms the lab request')
    ui.go(f'/reception/requests?view=all&q={A["ref"]}', 500)
    ok('J', pg.locator('table tbody tr').filter(has_text=A['ref']).count() == 0, 'lab front desk (pr4) does not see the clinic booking (pr1)')
    ui.sign_out()

    # 3 · patient prepares
    ui.login('marwan@demo.med')
    # A — in-person, pay at the facility
    ui.go(f'/patient/prepare/{A["ref"]}', 400)
    ok('A', readiness(pg) == 'required', 'A starts "required" (mandatory instructions)', state=readiness(pg))
    ptxt = pg.get_by_test_id('prep-item-payment').inner_text()
    ok('A', pg.get_by_test_id('prep-pay').count() == 0 and 'paid at the reception desk' in ptxt, 'pay at the facility: no online payment button')
    pg.get_by_test_id('prep-ack').click(); pg.wait_for_timeout(200)
    ok('A', pg.locator('#prep-ack-err').count() == 1, 'acknowledging without ticking the box is refused')
    pg.get_by_test_id('prep-ack-box').check(); pg.get_by_test_id('prep-ack').click(); pg.wait_for_timeout(300)
    ok('A', readiness(pg) == 'ready', 'instructions acknowledged -> ready', state=readiness(pg))
    ui.shot('A-prepare-ready', True)
    # B — online, required advance payment
    ui.go(f'/patient/teleconsult/room/{B["ref"]}', 400)
    ok('B', pg.get_by_test_id('tc-join-blocked').count() == 1 and pg.locator('button.tc-join').is_disabled(), 'joining is blocked until the required payment is done')
    pg.get_by_test_id('tc-join-prepare').click(); pg.wait_for_url(f'**/patient/prepare/{B["ref"]}'); pg.wait_for_timeout(300)
    confirm_details_and_form(pg)
    ok('B', readiness(pg) == 'partial' and pg.get_by_test_id('prep-item-payment').get_attribute('data-state') != 'done', 'details and form done; required payment still open (partial)', state=readiness(pg))
    # F — share a document for this visit
    pg.get_by_test_id('prep-upload').click()
    dlg = pg.get_by_role('dialog'); dlg.wait_for()
    link_txt = dlg.get_by_test_id('upload-prep-link').inner_text()
    ok('F', B['ref'] in link_txt and 'only' in link_txt, 'upload dialog says the document is shared for this appointment only')
    dlg.get_by_label('Report title').fill(DOC_TITLE)
    dlg.get_by_label('Report date').fill((TODAY - datetime.timedelta(days=3)).isoformat())
    dlg.locator('input[type=file]').set_input_files(SAMPLE_PDF)
    dlg.get_by_role('button', name='Upload', exact=True).click()
    pg.get_by_test_id('prep-docs').filter(has_text=DOC_TITLE).wait_for(timeout=8000)
    ok('F', True, 'document shared for the visit is listed on the prepare page')
    pay(pg, 'ok')
    paid = pg.get_by_test_id('prep-paid')
    ref_txt = paid.inner_text() if paid.count() else ''
    ok('B', paid.count() == 1 and 'SIM' in ref_txt and 'simulation' in ref_txt.lower(), 'simulated payment succeeded and is labelled as a simulation', ref=ref_txt[-30:])
    ok('B', readiness(pg) == 'ready', 'readiness: ready after the payment', state=readiness(pg))
    ui.shot('B-prepare-ready', True)
    ui.go(f'/patient/teleconsult/room/{B["ref"]}', 400)
    ok('B', pg.get_by_test_id('tc-join-blocked').count() == 0 and not pg.locator('button.tc-join').is_disabled(), 'join enabled after the payment')
    pg.get_by_test_id('tc-before').locator('input[type=checkbox]').check(); pg.wait_for_timeout(250)
    ok('B', pg.get_by_test_id('tc-consent-chip').first.get_attribute('data-state') == 'given', 'recording consent shown as given')
    pg.locator('button.tc-join').click(); pg.get_by_test_id('tc-call').wait_for()
    # I — consultation demo controls at human pace
    pg.wait_for_timeout(1200)
    pg.locator('aside.tc-panel details.tc-sim summary').click()
    pg.wait_for_timeout(3500)
    ok('I', sim_open(pg), 'demo controls still open 3.5 s after opening while the call timer runs (D-1)')
    pg.get_by_role('radio', name='Connection lost').check(); pg.wait_for_timeout(1500)
    rc = pg.get_by_role('button', name='Reconnect')
    ok('I', rc.count() >= 1 and rc.first.is_visible(), '"Connection lost" shows the reconnect overlay')
    ui.shot('I-connection-lost')
    pg.wait_for_timeout(1000)
    rc.first.click(); pg.wait_for_timeout(1500)
    ok('I', pg.get_by_role('button', name='Reconnect').count() == 0 and sim_open(pg), 'Reconnect restores the call; controls stay open')
    pg.fill('.tc-compose input', 'Hello doctor (demo message)'); pg.click('.tc-compose button'); pg.wait_for_timeout(1500)
    ok('I', sim_open(pg), 'controls still open after a chat message and its simulated reply')
    pg.locator('button[title="Leave the call"]').click(); pg.get_by_test_id('tc-after').wait_for()
    ok('B', pg.get_by_test_id('tc-after').get_attribute('data-ended') == 'left', 'patient leaves the call (the patient does not complete the visit)')
    # D — declined -> retry -> one success; then H — reschedule
    ui.go(f'/patient/prepare/{D["ref"]}', 400)
    confirm_details_and_form(pg)
    pay(pg, 'fail')
    ok('D', pg.get_by_test_id('prep-item-payment').get_attribute('data-state') == 'failed' and readiness(pg) == 'attention', 'declined simulated payment: step failed, readiness "attention"', state=readiness(pg))
    ok('D', pg.get_by_role('button', name='Try the payment again').count() == 1, 'retry is offered')
    ui.shot('D-declined', True)
    pg.get_by_test_id('prep-pay').click(); pg.get_by_test_id('prep-sim').wait_for()
    pg.get_by_test_id('sim-pay-success').dblclick(); pg.wait_for_timeout(500)
    lis = pg.locator('[data-testid="prep-attempts"] li')
    outcomes = [lis.nth(i).text_content() for i in range(lis.count())]   # list sits inside a closed <details>
    ok('D', len(outcomes) == 2 and sum('Succeeded' in o for o in outcomes) == 1 and sum('Declined' in o for o in outcomes) == 1,
       'attempt history: one declined, exactly one succeeded (double click did not pay twice)', attempts=outcomes)
    ok('D', readiness(pg) == 'ready', 'readiness: ready after the retry', state=readiness(pg))
    ui.go(f'/patient/appointments?open={D["ref"]}', 400)
    pg.get_by_role('dialog').get_by_role('button', name='Reschedule…').click()
    rd = pg.get_by_role('dialog'); rd.locator('.tp').wait_for(); pg.wait_for_timeout(300)
    slots = rd.locator('.tp-slots button:not([disabled])')
    for i in range(slots.count()):
        t = re.search(r'\d{2}:\d{2}', slots.nth(i).inner_text()).group(0)
        if t not in used:
            slots.nth(i).click(); used.add(t); D['new_time'] = t; break
    rd.get_by_role('button', name='Request this time').click(); pg.wait_for_timeout(500)
    ok('H', pg.get_by_text('New time requested').count() >= 1, 'reschedule requested; the visit goes back to Pending', new_time=D.get('new_time'))
    ui.go(f'/patient/appointments?open={D["ref"]}', 400)
    dp = pg.get_by_test_id('details-prep')
    ok('H', dp.count() == 1 and 'nothing is paid twice' in dp.inner_text(), 'details: the advance payment stays with the booking')
    ui.shot('H-rescheduled-details')
    pg.keyboard.press('Escape')
    # C — lab preparation (price confirmed by the lab)
    ui.go(f'/patient/prepare/{C["ref"]}', 400)
    ctext = pg.get_by_test_id('prep-item-payment').inner_text() if pg.get_by_test_id('prep-item-payment').count() else ''
    ok('C', pg.get_by_test_id('prep-pay').count() == 0 and 'no online payment' in ctext.lower(), 'lab: price confirmed by the lab, nothing to pay online')
    ok('C', readiness(pg) == 'required', 'lab: mandatory instructions first', state=readiness(pg))
    pg.get_by_test_id('prep-ack-box').check(); pg.get_by_test_id('prep-ack').click(); pg.wait_for_timeout(300)
    ok('C', readiness(pg) == 'ready', 'lab: instructions acknowledged -> ready', state=readiness(pg))
    # J — another patient's appointment
    ui.go(f'/patient/prepare/{OTHER_APPT}', 400)
    ok('J', pg.get_by_test_id('prep-not-found').count() == 1, "patient cannot open another patient's preparation page")
    ui.sign_out()

    # 4 · clinic desk: B summary (count only), A check-in, D re-confirmation
    ui.login('rec1@demo.med')
    ui.go(f'/reception/requests?view=confirmed&q={B["ref"]}&open={B["ref"]}', 500)
    dk = pg.get_by_test_id('desk-prep')
    dtxt = dk.inner_text() if dk.count() else ''
    ok('F', 'Documents shared: 1' in dtxt and DOC_TITLE not in dtxt, 'front desk sees only that one document was shared')
    ok('J', '01012345678' not in dtxt and 'companion' not in dtxt.lower(), 'front desk does not see the form answers')
    ok('B', 'Paid in advance' in dtxt or 'paid' in dtxt.lower(), 'front desk sees the payment summary', summary=dtxt[:160].replace('\n', ' | '))
    ui.shot('F-desk-summary')
    pg.keyboard.press('Escape')
    badge = desk_board(ui, A['ref'], A['time'], 'Check in')
    ok('A', badge == 'Checked In', f'desk checks the patient in on the clinic day ({DESK_LABEL})', badge=badge)
    ok('H', desk_confirm(ui, D['ref']), 'front desk confirms the new time')
    ui.sign_out()

    # 5 · doctor: pre-visit information without payment; opens the shared document; ends the online visit
    ui.login('salma@demo.med')
    ui.go(f'/doctor/patients/{PID}?appt={B["ref"]}', 600)
    dc = pg.get_by_test_id('doc-prep')
    txt = dc.inner_text() if dc.count() else ''
    ok('B', dc.count() == 1 and '01012345678' in txt, "doctor sees the patient's pre-visit answers")
    ok('J', 'EGP' not in txt and 'paid' not in txt.lower() and 'SIM' not in txt, 'doctor sees no payment information')
    link = dc.get_by_role('link', name=DOC_TITLE)
    ok('F', link.count() == 1, 'doctor sees the document shared for this visit')
    rid = link.get_attribute('href').rstrip('/').split('/')[-1] if link.count() else None
    if link.count():
        link.click(); pg.wait_for_url('**/reports/**'); pg.wait_for_timeout(600)
        mt = ui.main_text()
        ok('F', DOC_TITLE in mt and 'Metadata only' not in mt, 'treating doctor opens the shared document')
        ui.shot('F-doctor-document')
    ui.go(f'/doctor/teleconsult/room/{B["ref"]}', 500)
    cs = pg.get_by_test_id('tc-consent-status').inner_text()
    ok('B', 'given' in cs.lower() and pg.get_by_test_id('tc-before').locator('input[type=checkbox]').count() == 0, 'doctor sees consent given, read-only', status=cs[:80])
    ok('J', 'SIM-' not in ui.main_text() and 'EGP 350' not in ui.main_text(), 'doctor room shows no payment details')
    pg.locator('button.tc-join').click(); pg.get_by_test_id('tc-call').wait_for(); pg.wait_for_timeout(1500)
    pg.locator('button[title="End Consultation"]').click(); pg.get_by_test_id('tc-after').wait_for(); pg.wait_for_timeout(300)
    ok('B', True, 'doctor ends the online consultation')
    ui.sign_out()

    # 6 · clinic desk completes the in-person visit
    ui.login('rec1@demo.med')
    badge = desk_board(ui, A['ref'], A['time'], 'Complete')
    ok('A', badge == 'Completed', 'desk completes the in-person visit', badge=badge)
    ui.sign_out()

    # 7 · provider admin: metadata only; other organisation's patient refused
    ui.login('padmin@demo.med')
    if rid:
        ui.go(f'/provider/patients/{PID}/reports/{rid}', 500)
        mt = ui.main_text()
        ok('F', 'Metadata only' in mt, 'provider admin sees the shared document as metadata only', rid=rid)
        ui.shot('F-provider-metadata')
    ui.go(f'/provider/patients/{OTHER_PATIENT}', 400)
    ok('J', 'does not belong to your organization' in ui.main_text(), "provider admin cannot open another organisation's patient")
    ui.sign_out()

    # 8 · laboratory: check-in, preparation visible to the lab desk, collection, results, independent review, release
    ui.login('labdesk@demo.med')
    ui.go(f'/reception/requests?view=confirmed&q={C["ref"]}&open={C["ref"]}', 500)
    lp = pg.get_by_test_id('desk-prep')
    ok('C', lp.count() == 1 and lp.get_attribute('data-state') == 'ready', 'lab desk sees the preparation as ready', state=lp.get_attribute('data-state') if lp.count() else None)
    pg.keyboard.press('Escape')
    badge = desk_board(ui, C['ref'], C['time'], 'Check in')
    ok('C', badge == 'Checked In', 'lab desk checks the patient in', badge=badge)
    ui.sign_out()
    ui.login('lab2@demo.med')
    ui.go('/lab/bookings?view=arrived', 500)
    r = ui.row(C['ref'])
    r.get_by_role('button', name='Collect specimen').click()
    f = pg.get_by_test_id('collect-form')
    f.locator('select').select_option(index=1); f.locator('input').fill('ACC-E2E-0001')
    f.get_by_role('button', name='Record collection').click(); pg.wait_for_timeout(500)
    ui.go('/lab/bookings?view=collected', 500)
    r = ui.row(C['ref'])
    ok('C', r.count() == 1, 'specimen recorded; booking awaits results')
    r.get_by_role('link', name='Enter results').click(); pg.wait_for_url('**/results'); pg.wait_for_timeout(400)
    rf = pg.get_by_test_id('result-form')
    v = rf.locator('fieldset').first.locator('input')
    v.nth(0).fill('Hemoglobin'); v.nth(1).fill('13.4'); v.nth(2).fill('g/dL'); v.nth(3).fill('13.0 - 17.5')
    rf.get_by_role('button', name='Save draft').click(); pg.wait_for_url('**/lab/review/**'); pg.wait_for_timeout(400)
    lrid = pg.url.split('/lab/review/')[1].split('?')[0]
    pg.get_by_role('button', name='Submit for review').click()
    pg.get_by_role('dialog').get_by_role('button', name='Submit for review').click(); pg.wait_for_timeout(400)
    ok('C', pg.get_by_role('button', name='Approve review').count() == 0, 'the author cannot approve their own result (four-eyes)', review=lrid)
    ui.sign_out()
    ui.login('labreview@demo.med')
    ui.go(f'/lab/review/{lrid}', 500)
    pg.get_by_role('button', name='Approve review').click()
    pg.get_by_role('dialog').get_by_role('button', name='Approve review').click(); pg.wait_for_timeout(400)
    pg.get_by_role('button', name='Release to patient…').click()
    pg.get_by_role('dialog').get_by_role('button', name='Release to patient').click(); pg.wait_for_timeout(500)
    ok('C', 'Released' in ui.main_text(), 'a second lab staff member approves and releases the result')
    ui.shot('C-released')
    ui.sign_out()

    # 9 · patient: outcomes, then cancel D (H)
    ui.login('marwan@demo.med')
    ui.go('/patient/reports', 500)
    after = pg.locator('table tbody tr').filter(has_text=C['test']).count()
    ok('C', after == reports_before + 1, 'the released lab result reaches the patient', before=reports_before, after=after)
    for sc, b in (('A', A), ('B', B)):
        ui.go(f'/patient/appointments?open={b["ref"]}', 400)
        ok(sc, 'Completed' in pg.get_by_role('dialog').inner_text(), f'patient sees {b["ref"]} as Completed')
        pg.keyboard.press('Escape')
    ui.go(f'/patient/prepare/{D["ref"]}', 400)
    ok('H', readiness(pg) == 'ready' and pg.get_by_test_id('prep-paid').count() == 1 and pg.get_by_test_id('prep-pay').count() == 0,
       'after re-confirmation: still ready, payment kept, nothing to pay again', state=readiness(pg))
    ok('H', attempts(pg) == 2, 'no new payment attempt after the reschedule', attempts=attempts(pg))
    ui.go(f'/patient/appointments?open={D["ref"]}', 400)
    pg.get_by_role('dialog').get_by_role('button', name='Cancel…').click()
    cd = pg.get_by_role('dialog')
    cd.locator('select').select_option(index=1)
    cd.get_by_role('button', name='Cancel appointment').click(); pg.wait_for_timeout(500)
    ok('H', pg.get_by_text('Appointment cancelled').count() >= 1, 'patient cancels the paid visit')
    ui.go(f'/patient/prepare/{D["ref"]}', 400)
    cl = pg.get_by_test_id('prep-closed')
    ok('H', cl.count() == 1 and 'does not refund automatically' in pg.locator('main').inner_text(), 'closed: payment kept in history, no automatic refund')
    ok('H', attempts(pg) in (0, 2), 'cancellation added no payment attempt', attempts=attempts(pg))
    ui.go(f'/patient/appointments?open={D["ref"]}', 400)
    ok('H', pg.get_by_test_id('details-refund-note').count() == 1, 'details: no-automatic-refund note')
    ui.shot('H-cancelled-details')
    pg.keyboard.press('Escape')
    ui.sign_out()

    # 10 · platform admin: no patient payment data; no patient pages
    ui.login('admin@demo.med', admin=True)
    seen = []
    for path in ('/admin', '/admin/audit', '/admin/users', '/admin/providers'):
        ui.go(path, 400)
        if 'SIM-' in ui.main_text() or DOC_TITLE in ui.main_text():
            seen.append(path)
    ok('J', not seen, 'platform admin pages show no payment references or patient documents', pages=seen)
    ui.go(f'/patient/prepare/{B["ref"]}', 400)
    ok('J', pg.get_by_test_id('prep-summary').count() == 0, "platform admin cannot open a patient's preparation page")
    ui.sign_out()
    errs = list(ui.errors)
    ctx.close()
    return errs


def run(name, fn, br):
    try:
        errs = fn(br)
        ok(name, not errs, f'{name}: no page or console errors', errors=errs[:5])
    except Exception as e:
        ok(name, False, f'{name}: scenario stopped by an exception', error=f'{type(e).__name__}: {e}'.splitlines()[0][:300])
        traceback.print_exc()


if __name__ == '__main__':
    t0 = time.time()
    with sync_playwright() as p:
        br = p.chromium.launch()
        run('G', scenario_g, br)
        run('E', scenario_e, br)
        run('K', scenario_k, br)
        run('L', scenario_l, br)
        run('MAIN', scenario_main, br)
        br.close()
    summary = {'base': BASE, 'date': TODAY.isoformat(), 'desk_day': DESK.isoformat(), 'seconds': round(time.time() - t0),
               'passed': sum(r['ok'] for r in RESULTS), 'failed': sum(not r['ok'] for r in RESULTS), 'results': RESULTS}
    json.dump(summary, open(os.path.join(OUT, 'e2e_final.json'), 'w', encoding='utf-8'), indent=2, ensure_ascii=False)
    print(f"=== {summary['passed']} passed, {summary['failed']} failed ({summary['seconds']} s) ===")
