"""MedMind interaction smoke test (real browser, real UI events).
Run with the dev server on :5179:  python -I e2e.py
Every step asserts an observable result; the run ends with a pass/fail summary and exit code."""
import sys, os, json, re
from playwright.sync_api import sync_playwright, expect

BASE = os.environ.get('MM_BASE', 'http://localhost:5179')
# Delivery copy: the demo password is read from the frontend source at run time and never printed.
_MOCK_ADMIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'frontend', 'medmind-frontend-v4', 'medmind-frontend', 'src', 'data', 'mockAdmin.js')
DEMO_PW = re.search(r"password:\s*'([^']+)'", open(_MOCK_ADMIN, encoding='utf-8').read()).group(1)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'e2e')
os.makedirs(OUT, exist_ok=True)
results, errors = [], []


def step(name, fn, page):
    try:
        fn()
        results.append((name, 'PASS', ''))
        print('PASS ', name)
    except Exception as e:  # noqa: BLE001 — report every failure, keep going
        msg = str(e).splitlines()[0][:220]
        results.append((name, 'FAIL', msg))
        print('FAIL ', name, '\n     ', msg)
        page.screenshot(path=os.path.join(OUT, 'fail-' + re.sub(r'\W+', '-', name)[:60] + '.png'))


def sign_in(page, email):
    page.goto(BASE + '/login')
    page.evaluate("localStorage.clear()")
    page.goto(BASE + '/login')
    page.get_by_label('E-mail').fill(email)
    page.get_by_label('Password', exact=True).fill(DEMO_PW)
    page.get_by_role('button', name='Sign in', exact=True).click()
    # Wait until the session is persisted (DemoContext writes localStorage in an effect).
    page.wait_for_function("e => (JSON.parse(localStorage.getItem('medmind-demo-v5') || '{}').user || {}).email === e", arg=email)


with sync_playwright() as p:
    br = p.chromium.launch()
    ctx = br.new_context(viewport={'width': 1440, 'height': 900})
    page = ctx.new_page()
    page.on('pageerror', lambda e: errors.append('PAGEERROR ' + str(e)))
    page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)

    # --- Authentication --------------------------------------------------
    def login_validation():
        page.goto(BASE + '/login'); page.evaluate("localStorage.clear()"); page.reload()
        page.get_by_label('E-mail').fill('not-an-email')
        page.get_by_role('button', name='Sign in', exact=True).click()
        expect(page.get_by_text('Enter a valid e-mail address')).to_be_visible()
        page.get_by_label('E-mail').fill('nobody@demo.med')
        # Final phase (documented setup correction): the form no longer starts pre-filled with the demo password,
        # so a password is typed here; an unknown account must still produce the same ST-09 banner.
        page.locator('input[autocomplete="current-password"]').fill('not-the-demo-password')
        page.get_by_role('button', name='Sign in', exact=True).click()
        expect(page.get_by_text("We couldn't sign you in")).to_be_visible()
    step('Sign-in validates e-mail and shows the ST-09-error banner', login_validation, page)

    def password_toggle():
        btn = page.get_by_role('button', name='Show password')
        btn.click()
        expect(page.get_by_role('button', name='Hide password')).to_have_attribute('aria-pressed', 'true')
    step('Password visibility toggle is a pressed-state button', password_toggle, page)

    def forgot():
        page.get_by_role('button', name='Forgot password?').click()
        dlg = page.get_by_role('dialog', name='Forgot password')
        expect(dlg.get_by_text('Ask your administrator')).to_be_visible()
        dlg.get_by_role('tab', name='Patient').click()
        dlg.get_by_label('National ID').fill('123')
        dlg.get_by_role('button', name='Send code').click()
        expect(dlg.get_by_text('Enter your 14-digit national ID')).to_be_visible()
        page.keyboard.press('Escape')
        expect(page.get_by_role('dialog')).to_have_count(0)
    step('Forgot password: staff guidance, patient validation, Esc closes', forgot, page)

    def demo_fill_and_sign_in():
        page.get_by_role('button', name=re.compile('Provider Admin')).click()
        expect(page.get_by_label('E-mail')).to_have_value('padmin@demo.med')
        page.get_by_role('button', name='Sign in', exact=True).click()
        page.wait_for_url('**/provider')
        expect(page.get_by_role('heading', name='Overview', level=1)).to_be_visible()
    step('Demo account fills the form and signs in to the provider console', demo_fill_and_sign_in, page)

    # --- Provider admin ----------------------------------------------------
    def provider_period():
        page.get_by_role('tab', name='Last 30 days').click()
        expect(page.get_by_role('tab', name='Last 30 days')).to_have_attribute('aria-selected', 'true')
        page.get_by_role('tab', name='Today').click()
        expect(page.get_by_role('tab', name='Today')).to_have_attribute('aria-selected', 'true')
    step('A-01 period control switches the window', provider_period, page)

    def provider_nav():
        for label, url in [('Appointments', '/provider/appointments'), ('Patients', '/provider/patients'), ('Doctors', '/provider/doctors'),
                           ('Branches', '/provider/branches'), ('Diagnostic reports', '/provider/reports'), ('Analytics', '/provider/analytics')]:
            page.locator('.sb-nav').get_by_role('link', name=label).click()
            page.wait_for_url('**' + url)
            expect(page.locator('.sb-nav a.active')).to_have_text(label)
    step('Provider sidebar reaches every section and marks it active', provider_nav, page)

    def add_branch():
        page.locator('.sb-nav').get_by_role('link', name='Branches').click()
        page.wait_for_url('**/provider/branches')
        page.get_by_role('button', name='Add branch').first.click()
        dlg = page.get_by_role('dialog', name='Add branch')
        dlg.get_by_label('Branch name').fill('QA Test Branch')
        dlg.get_by_role('button', name='Add branch').click()
        expect(page.get_by_text('QA Test Branch')).to_be_visible()
    step('Add branch dialog adds a branch card', add_branch, page)

    def language_switch():
        page.locator('.sb-user').click()
        page.get_by_role('menu').get_by_role('button', name='العربية').click()
        expect(page.locator('html')).to_have_attribute('dir', 'rtl')
        expect(page.locator('.sb-nav').get_by_role('link', name='الفروع')).to_be_visible()
        page.locator('.sb-user').click()
        page.get_by_role('menu').get_by_role('button', name='English').click()
        expect(page.locator('html')).to_have_attribute('dir', 'ltr')
    step('Language switch flips dir=rtl, Arabic nav labels, and back', language_switch, page)

    def guard():
        page.goto(BASE + '/admin')
        expect(page.get_by_text('This workspace isn’t available to your account')).to_be_visible()
    step('Role guard shows the 403 pattern for another portal', guard, page)

    # --- Platform admin ----------------------------------------------------
    def admin_flow():
        sign_in(page, 'admin@demo.med'); page.wait_for_url('**/admin')
        page.goto(BASE + '/admin/providers')
        expect(page.locator('.table-foot:visible').get_by_text(re.compile(r'Showing\s*1–8\s*of'))).to_be_visible()
        page.locator('.table-foot:visible').get_by_role('button', name='Next page').click()
        expect(page.locator('.table-foot:visible').get_by_text(re.compile(r'Showing\s*9–16'))).to_be_visible()
        page.get_by_label('Search providers').fill('Cairo Scan')
        expect(page.locator('tbody tr')).to_have_count(1)
        page.locator('tbody tr').first.click()
        page.wait_for_url('**/admin/providers/**')
    step('PA-01: paging, search and whole-row navigation to PA-03', admin_flow, page)

    def suspend_activate():
        page.get_by_role('button', name='Suspend…').click()
        dlg = page.get_by_role('dialog')
        dlg.get_by_role('button', name='Suspend provider').click()
        expect(dlg.get_by_text('Enter a reason for the suspension')).to_be_visible()
        dlg.get_by_label('Reason').fill('Licence renewal pending (QA)')
        dlg.get_by_role('button', name='Suspend provider').click()
        expect(page.locator('.ph-actions .badge')).to_have_text('Suspended')
        expect(page.get_by_text('Licence renewal pending (QA)')).to_be_visible()
        page.get_by_role('button', name='Activate').click()
        page.get_by_role('dialog').get_by_role('button', name='Activate').click()
        expect(page.locator('.ph-actions .badge')).to_have_text('Active')
    step('PA-03: suspend requires a reason; activate restores Active', suspend_activate, page)

    def create_provider():
        page.goto(BASE + '/admin/providers')
        page.get_by_role('link', name='Create provider').click()
        page.wait_for_url('**/admin/providers/new')
        form = page.locator('form.pa-form')
        form.get_by_role('button', name='Create provider').click()
        expect(form.get_by_text('Enter the provider’s legal name')).to_be_visible()
        expect(form.get_by_text('Choose a provider type')).to_be_visible()
        form.get_by_label('Name', exact=False).first.fill('Fictiva QA Clinic')
        expect(form.get_by_label('Slug')).to_have_value('fictiva-qa-clinic')
        form.get_by_label('Type').select_option(index=1)
        form.get_by_label('Currency').fill('eg')
        form.get_by_label('Address').fill('1 Test St, Maadi, Cairo')
        form.get_by_role('button', name='Create provider').click()
        expect(form.get_by_text('Use a 3-letter ISO 4217 code, e.g. EGP')).to_be_visible()
        form.get_by_label('Currency').fill('EGP')
        form.get_by_role('button', name='Create provider').click()
        page.wait_for_url('**/admin/providers/pr1**')
        expect(page.get_by_role('heading', name='Fictiva QA Clinic')).to_be_visible()
    step('PA-02 create provider validates, creates and opens the detail', create_provider, page)

    # --- Front desk ---------------------------------------------------------
    def reception():
        sign_in(page, 'rec1@demo.med'); page.wait_for_url('**/reception')
        row = page.locator('tbody tr').filter(has=page.get_by_role('button', name='Check in')).first
        name = row.locator('td').nth(1).inner_text().split('\n')[0]
        row.get_by_role('button', name='Check in').click()
        expect(page.locator('tbody tr').filter(has_text=name).locator('.badge')).to_have_text('Checked In')
        page.locator('tbody tr').filter(has_text=name).get_by_role('button', name='Cancel…').click()
        dlg = page.get_by_role('alertdialog').or_(page.get_by_role('dialog'))
        expect(dlg.first).to_contain_text(name)
        dlg.first.get_by_role('button', name='Keep appointment').click()
        expect(page.locator('tbody tr').filter(has_text=name).locator('.badge')).to_have_text('Checked In')
    step('Front desk: check in updates the chip; cancel confirm names the patient', reception, page)

    # --- Laboratory --------------------------------------------------------
    def lab():
        sign_in(page, 'lab2@demo.med'); page.wait_for_url('**/lab')
        expect(page.locator('table caption', has_text='Result values as issued').first).to_be_attached()
        page.locator('.sb-nav').get_by_role('link', name='Report queue').click()
        page.wait_for_url('**/lab/queue')
        page.get_by_role('button', name='Review').first.click() if page.get_by_role('button', name='Review').count() else page.get_by_role('link', name='Review').first.click()
        page.wait_for_url('**/lab/review/**')
    step('Lab: result table renders; queue opens a review', lab, page)

    # --- Doctor -------------------------------------------------------------
    def doctor():
        sign_in(page, 'salma@demo.med'); page.wait_for_url('**/doctor')
        page.get_by_role('link', name='Open chart').first.click()
        page.wait_for_url('**/doctor/patients/**')
        page.get_by_role('button', name='Save note').click()
        expect(page.locator('.field-err', has_text='Select an encounter')).to_be_visible()
    step('Doctor: next patient opens the chart; note form validates', doctor, page)

    # --- Patient ------------------------------------------------------------
    def patient():
        sign_in(page, 'marwan@demo.med'); page.wait_for_url('**/patient')
        page.goto(BASE + '/patient/appointments')
        page.get_by_role('button', name='Cancel…').first.click()
        dlg = page.get_by_role('dialog')
        expect(dlg.get_by_role('button', name='Cancel appointment')).to_be_visible()
        dlg.get_by_role('button', name='Keep appointment').click()
        page.goto(BASE + '/patient/find-care')
        expect(page.get_by_text('Highest Rated')).to_have_count(0)
    step('Patient: cancel asks for confirmation; no ratings in Find care', patient, page)

    def provider_profile():
        page.goto(BASE + '/patient/providers/pr1')
        expect(page.get_by_role('tab', name=re.compile('Doctors'))).to_have_attribute('aria-selected', 'true')
        expect(page.locator('.doc-card')).not_to_have_count(0)
        page.get_by_role('tab', name=re.compile('Branches')).click()
        expect(page.get_by_text('Maadi Main Branch')).to_be_visible()
        page.get_by_role('tab', name=re.compile('Doctors')).click()
        page.locator('.doc-card').first.click()
        page.wait_for_url('**/patient/book?provider=pr1&doctor=**')
    step('P-11: provider tabs switch; a doctor card opens booking for that doctor', provider_profile, page)

    def time_picker():
        page.goto(BASE + '/patient/book?doctor=d1')
        page.get_by_role('button', name='Continue to Next Step').click()
        picker = page.locator('.tp')
        expect(picker.get_by_role('heading', name='Choose a time')).to_be_visible()
        cont = picker.get_by_role('button', name='Continue')
        expect(cont).to_be_disabled()
        expect(picker.locator('.tp-days button[aria-pressed=true]')).to_be_enabled()
        # Phase 2B.2 (Task A): the landing day is read so the Review screen can be checked against it.
        landed = picker.locator('.tp-days button[aria-pressed=true]').get_attribute('aria-label')
        num, mon = re.match(r'\S+ (\d{1,2}) (\S+)', landed).groups()
        free = picker.locator('.tp-slots button:not([disabled])').first
        t = free.inner_text()
        free.click()
        expect(free).to_have_attribute('aria-pressed', 'true')
        expect(picker.locator('.tp-bar')).to_contain_text(t)
        cont.click()
        # Phase 2B.1 removed the redundant "Step 9: Confirm Patient Identification" screen; the valid next
        # destination is the booking Review screen, which must carry the selected doctor, day and time.
        # Original assertion (kept in e2e.pre-phase2b2.py):
        #   expect(page.get_by_text('Step 9: Confirm Patient Identification')).to_be_visible()
        expect(page.get_by_test_id('step-review')).to_be_visible()
        ledger = page.get_by_test_id('review-ledger')
        expect(ledger).to_contain_text(t)
        expect(ledger).to_contain_text(f'{int(num):02d} {mon}')
        expect(ledger).to_contain_text('Salma Hassan')
    step('P-20: picker lands on a day with free slots; picking a slot enables Continue; Continue opens Review with the same doctor, day and time', time_picker, page)

    def register_focus():
        page.goto(BASE + '/register')
        page.get_by_text('Demo-only self-registration (prototype)').click()
        name = page.get_by_label('Full name (as on national ID)')
        name.click(); page.keyboard.type('Fictiva Tester')
        expect(name).to_have_value('Fictiva Tester')
    step('Register: typing keeps focus (no remount per keystroke)', register_focus, page)

    # --- Mobile shell --------------------------------------------------------
    def mobile():
        m = br.new_context(viewport={'width': 390, 'height': 844}).new_page()
        m.goto(BASE + '/login'); m.evaluate("localStorage.clear()"); m.goto(BASE + '/login')
        m.get_by_label('E-mail').fill('padmin@demo.med'); m.get_by_label('Password', exact=True).fill(DEMO_PW)
        m.get_by_role('button', name='Sign in', exact=True).click(); m.wait_for_url('**/provider')
        expect(m.locator('.tabbar')).to_be_visible()
        expect(m.locator('.sb-col')).to_be_hidden()
        m.locator('.tabbar').get_by_role('button', name='Me').click()
        m.get_by_role('dialog', name='Me').get_by_role('link', name='Branches').click()
        m.wait_for_url('**/provider/branches')
        assert m.evaluate('document.documentElement.scrollWidth - innerWidth') <= 0, 'horizontal overflow at 390'
        m.context.close()
    step('390 px: tab bar + Me sheet navigate; no horizontal overflow', mobile, page)

    ctx.close(); br.close()

fails = [r for r in results if r[1] == 'FAIL']
real_errors = [e for e in errors if 'favicon' not in e]
with open(os.path.join(OUT, 'e2e-report.json'), 'w', encoding='utf-8') as f:
    json.dump({'results': results, 'consoleErrors': real_errors}, f, indent=1, ensure_ascii=False)
print(f"\n=== {len(results) - len(fails)} passed, {len(fails)} failed; console errors: {len(real_errors)} ===")
for e in real_errors[:10]:
    print('  console:', e[:200])
sys.exit(1 if fails or real_errors else 0)
