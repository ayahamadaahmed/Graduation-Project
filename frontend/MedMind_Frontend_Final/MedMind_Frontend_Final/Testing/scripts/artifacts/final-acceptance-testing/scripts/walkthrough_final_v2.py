"""MedMind — FINAL acceptance walkthrough, v2 (session-stability patch): headed, presentation-paced, recorded.

Copy of walkthrough_final.py (kept unchanged as the evidence of the previous final run). v2 changes ONLY the
presentation, never what is checked:
  * pacing for a viewer: the pointer glides visibly to each control (about 0.6 s), waits about 0.65 s before the
    click, about 1.3 s after it; typing at about 85 ms per character; pauses on results of 2.2-5 s;
  * step markers (step_start / step_end) in the event log, so the video editor can choose which checked steps
    appear in the presentation while every step is still executed and verified here;
  * captions name the appointment / request references, so connected scenes are recognisable across roles;
  * staff sign-ins after the first one are marked as cuttable transitions;
  * P1 also opens the notification centre and verifies the "Your visit is confirmed" notice.

Inherited from walkthrough_final.py (final phase):
  * a wrong password is refused before the demo sign-in (D-3); the form starts empty (D-2);
  * an online consultation is requested as well, confirmed by the front desk with its preparation summary;
  * scene "Visit preparation & arrival": pay-at-facility instructions -> ready; required advance payment declined ->
    retried -> ready -> join enabled; consent states; the consultation demo controls used at human pace with no
    waiting workaround (D-1 retest); then the front desk checks the patient in;
  * the doctor sees the pre-visit information (no payment) and ends that online consultation;
  * the lab desk sees an unprepared lab visit and still checks it in (preparation never blocks clinical work);
  * the provider admin opens the visit-preparation settings.

Drives the real MedMind frontend through its user interface only:
  * signs in with the demo account cards on the sign-in page (no passwords in this file);
  * never writes localStorage, never calls application modules, never edits state;
  * reads outcomes from the rendered screens.
Recording: Chrome DevTools screencast frames (JPEG + timestamp) of the visible window, plus an
event log (scenes, captions, holds, cuts) used by make_video.py to produce the edited MP4.
A small orange pointer ring is injected so viewers can follow the clicks (visual only,
pointer-events: none, aria-hidden).

Usage:  python -I walkthrough_final.py <out_dir> [--rehearse]
  MM_BASE     default http://localhost:5175 (the final acceptance run targets the frozen snapshot server)
  MM_INSPECT  page left open for inspection at the end (default MM_BASE)
  --rehearse  headless, fast pacing, no frames (used once to check selectors before the live run)
"""
import base64, datetime, json, os, re, sys, time, traceback
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

OUT = os.path.abspath(sys.argv[1])
REHEARSE = '--rehearse' in sys.argv
BASE = os.environ.get('MM_BASE', 'http://localhost:5175').rstrip('/')
PACE = 0.18 if REHEARSE else 1.0
HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE_PDF = os.path.join(os.path.dirname(HERE), 'evidence', 'synthetic_sample_report.pdf')
os.makedirs(OUT, exist_ok=True)
SHOTS = os.path.join(OUT, 'screens'); os.makedirs(SHOTS, exist_ok=True)
FRAMES = os.path.join(OUT, 'frames'); os.makedirs(FRAMES, exist_ok=True)

TODAY = datetime.date.today()
def desk_day(d):  # the app's rule: Sunday–Thursday are clinic days; the desk works today or the next workday
    while d.weekday() not in (6, 0, 1, 2, 3):
        d += datetime.timedelta(days=1)
    return d
DESK = desk_day(TODAY)
DESK_LABEL = f"{DESK.strftime('%a')} {DESK.day} {DESK.strftime('%b')}"
DAY2 = desk_day(DESK + datetime.timedelta(days=1))          # the online consultation goes on the next clinic day
DAY2_LABEL = f"{DAY2.strftime('%a')} {DAY2.day} {DAY2.strftime('%b')}"
# Times the demo patient already holds in the sample data (a new request at the same time would be refused as a clash).
_APPTS = os.path.join(HERE, '..', '..', '..', 'frontend', 'medmind-frontend-v4', 'medmind-frontend', 'src', 'data', 'mockAppointments.js')
SEED_TIMES = {m.group(1) for blk in open(_APPTS, encoding='utf-8').read().split("id: 'APT-")[1:] if "patientId: 'P-1002'" in blk
              for m in [re.search(r"time: '(\d{2}:\d{2})'", blk)] if m}

EV, RESULTS, FRAME_INDEX = [], [], []
T0 = time.time()
def ev(kind, **kw):
    EV.append(dict(t=time.time(), kind=kind, **kw))

CURSOR_JS = r"""(() => {
  if (window.__mmCursor) return; window.__mmCursor = 1;
  const add = () => {
    const c = document.createElement('div'); c.id = '__mm_cursor'; c.setAttribute('aria-hidden', 'true');
    c.style.cssText = 'position:fixed;left:0;top:0;width:24px;height:24px;margin:-12px 0 0 -12px;border-radius:50%;' +
      'background:rgba(232,128,76,.30);border:2.5px solid rgba(201,93,45,.95);box-shadow:0 0 0 2px rgba(255,255,255,.85);' +
      'pointer-events:none;z-index:2147483647;transition:transform .14s ease-out, background .12s;transform:translate(-80px,-80px)';
    document.documentElement.appendChild(c);
    let x = -80, y = -80;
    addEventListener('mousemove', e => { x = e.clientX; y = e.clientY; c.style.transform = `translate(${x}px,${y}px)`; }, true);
    addEventListener('mousedown', () => { c.style.transform = `translate(${x}px,${y}px) scale(.65)`; c.style.background = 'rgba(201,93,45,.65)'; }, true);
    addEventListener('mouseup', () => { c.style.transform = `translate(${x}px,${y}px)`; c.style.background = 'rgba(232,128,76,.30)'; }, true);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', add); else add();
})();"""


class Recorder:
    def __init__(self, ctx, page, tag):
        self.tag, self.n, self.on = tag, 0, False
        self.dir = os.path.join(FRAMES, tag); os.makedirs(self.dir, exist_ok=True)
        self.cdp = ctx.new_cdp_session(page)
        self.cdp.on('Page.screencastFrame', self._frame)

    def _frame(self, e):
        fn = os.path.join(self.dir, f'{self.n:06d}.jpg'); self.n += 1
        with open(fn, 'wb') as f:
            f.write(base64.b64decode(e['data']))
        FRAME_INDEX.append((e['metadata']['timestamp'], self.tag, os.path.relpath(fn, FRAMES)))
        try:
            self.cdp.send('Page.screencastFrameAck', {'sessionId': e['sessionId']})
        except Exception:
            pass

    def start(self):
        if REHEARSE: return
        self.cdp.send('Page.startScreencast', {'format': 'jpeg', 'quality': 80, 'maxWidth': 1920, 'maxHeight': 1080, 'everyNthFrame': 1})
        self.on = True; ev('rec_start', tag=self.tag)

    def stop(self):
        if self.on:
            self.cdp.send('Page.stopScreencast'); self.on = False; ev('rec_stop', tag=self.tag)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=REHEARSE, args=['--window-position=0,0', '--disable-features=Translate'])
        ctx = browser.new_context(viewport={'width': 1280, 'height': 720}, device_scale_factor=1.25, locale='en-GB')
        ctx.add_init_script(CURSOR_JS)
        page = ctx.new_page()
        rec = Recorder(ctx, page, 'desk')
        S = {}  # values discovered during the run (references, report ids)

        # ------------------------------------------------------------------ helpers
        SLOW = 1.0 if REHEARSE else 1.5   # v2: presentation pacing

        def pause(s):
            page.wait_for_timeout(max(40, int(s * 1000 * PACE * SLOW)))

        def beat():
            pause(0.65)

        def hold(s=1.6, pg=None):
            # v2: results stay on screen 2.2-5 s in the live run (the 3.4 s D-1 retest hold becomes 5 s, never shorter)
            d = s * PACE if REHEARSE else max(2.2, min(s * 1.7, 5.0))
            ev('hold_start'); (pg or page).wait_for_timeout(max(40, int(d * 1000))); ev('hold_end')

        class cut:
            def __enter__(self): ev('cut_start')
            def __exit__(self, *a): ev('cut_end')

        def cap(text):
            ev('cap', text=text); print('  ·', text, flush=True)

        def scene(key, title, sub):
            ev('scene', key=key, title=title, sub=sub); print(f'\n=== {title} — {sub}', flush=True)

        def must(cond, msg):
            if not cond:
                raise AssertionError(msg)

        def chk(cid, area, name, expected, fn):
            ev('step_start', id=cid)
            try:
                actual = fn()
                RESULTS.append(dict(id=cid, area=area, name=name, expected=expected, actual=str(actual or 'as expected'), status='PASS'))
                print(f'PASS {cid} {name}', flush=True)
                ev('step_end', id=cid, status='PASS')
            except Exception as e:
                msg = (str(e).strip().split('\n')[0])[:400]
                RESULTS.append(dict(id=cid, area=area, name=name, expected=expected, actual=msg, status='FAIL'))
                print(f'FAIL {cid} {name}: {msg}', flush=True)
                ev('step_end', id=cid, status='FAIL')
                try:
                    page.screenshot(path=os.path.join(SHOTS, f'FAIL_{cid}.png'))
                    page.keyboard.press('Escape')
                except Exception:
                    pass

        def shot(name, pg=None):
            try:
                (pg or page).screenshot(path=os.path.join(SHOTS, name + '.png'))
            except Exception:
                pass

        MOUSE = {}

        def glide(loc, pg=None):
            # v2: an eased, visible pointer movement (about 0.6 s), then a short pause so the target is recognisable
            pg = pg or page
            loc.scroll_into_view_if_needed(timeout=8000)
            b = loc.bounding_box()
            if b:
                tx, ty = b['x'] + b['width'] / 2, b['y'] + b['height'] / 2
                if REHEARSE:
                    pg.mouse.move(tx, ty); return
                x0, y0 = MOUSE.get(id(pg), (tx - 160, ty - 90))
                n = 18
                for i in range(1, n + 1):
                    e = (i / n) ** 2 * (3 - 2 * i / n)
                    pg.mouse.move(x0 + (tx - x0) * e, y0 + (ty - y0) * e)
                    pg.wait_for_timeout(28)
                MOUSE[id(pg)] = (tx, ty)
                pg.wait_for_timeout(650)

        def click(loc, pg=None, after=True):
            pg = pg or page
            loc = loc.first
            glide(loc, pg)
            loc.click()
            if after:
                pg.wait_for_timeout(max(40, int(650 * PACE * (1 if REHEARSE else 2))))

        def type_in(loc, text, pg=None, clear=True):
            pg = pg or page
            loc = loc.first
            click(loc, pg, after=False)
            if clear:
                loc.fill('')
            loc.press_sequentially(text, delay=max(5, int(38 * PACE)) if REHEARSE else 85)
            pg.wait_for_timeout(max(40, int(400 * PACE)) if REHEARSE else 900)

        def scroll(total, steps=14, pg=None):
            pg = pg or page
            for _ in range(steps):
                pg.mouse.wheel(0, total / steps)
                pg.wait_for_timeout(max(20, int(70 * PACE)) if REHEARSE else 120)
            pg.wait_for_timeout(max(40, int(300 * PACE)) if REHEARSE else 700)

        def nav(label, url_part):
            click(page.locator('.sb-nav').get_by_role('link', name=label, exact=True))
            page.wait_for_url(f'**{url_part}', timeout=10000)
            settle()
            pause(0.4)

        def settle(ms=4000):
            try:
                page.wait_for_load_state('networkidle', timeout=ms)
            except Exception:
                pass

        def main_text():
            return page.locator('main').inner_text()

        def sign_out():
            with cut():
                btn = page.locator('.sb-user')
                if btn.count():
                    click(btn)
                    click(page.get_by_role('menu').get_by_role('button', name='Sign out'))
                    page.wait_for_url('**/login', timeout=10000)
                else:
                    page.goto(BASE + '/login')
                settle()

        def sign_in(email, home, show=False):
            # v2: role switches are marked as a cuttable transition (the chapter card names the role); show=True
            # keeps a sign-in visible (A8 demonstrates authentication).
            ev('signin_start', email=email, show=show)
            if '/login' not in page.url:
                page.goto(BASE + '/login'); settle()
            click(page.locator('.demo-acc', has_text=email))
            click(page.get_by_role('button', name='Sign in', exact=True), after=False)
            page.wait_for_url(f'**/{home}', timeout=15000)
            settle()
            ev('signin_end', email=email)
            pause(0.5)

        def row(text, wait=6000):
            loc = page.locator('table tbody tr').filter(has_text=text).first
            try:
                loc.wait_for(state='visible', timeout=int(wait))
            except Exception:
                pass
            return loc

        def waitvis(loc, ms=6000):
            try:
                loc.first.wait_for(state='visible', timeout=ms)
            except Exception:
                pass
            return loc

        def choose_view(name):
            for role in ('tab', 'radio', 'button'):
                v = page.get_by_role(role, name=re.compile('^' + name + r'(\s|$|\()'))
                if v.count():
                    click(v.first); return True
            sel = page.locator('select').filter(has=page.locator('option[value="all"]'))
            if sel.count():
                glide(sel.first); sel.first.select_option('all'); beat(); return True
            return False

        rec.start()

        # ================================================================== A · PUBLIC WEBSITE
        scene('public', 'Public website', 'Homepage · search · language · registration · sign-in')
        page.goto(BASE + '/'); settle()
        cap('The public MedMind homepage (sample data, prototype)')

        def a1():
            hold(1.4)
            must(page.locator('.hx-hero h1').count() == 1, 'hero heading missing')
            scroll(2600, 26); hold(0.8); scroll(2600, 26); hold(0.8)
            scroll(2400, 20)
            foot = page.locator('footer.app-footer')
            must(foot.count() == 1, 'footer missing')
            links = foot.locator('a')
            hrefs = [links.nth(i).get_attribute('href') for i in range(links.count())]
            hold(1.2)
            with cut():
                page.keyboard.press('Home'); pause(0.6)
            return f'all sections render; footer with {len(hrefs)} links: {", ".join(h for h in hrefs if h)[:200]}'
        chk('A1', 'Public', 'Homepage sections and footer render', 'Hero, sections and footer render without errors', a1)

        def a2():
            cap('Section navigation in the header')
            navl = page.locator('.pub-nav a')
            n = navl.count()
            must(n >= 3, f'only {n} header links')
            click(navl.nth(1)); hold(0.9)
            target = navl.nth(1).get_attribute('href')
            must(target and target.startswith('#') and page.locator(target).count() == 1, f'anchor {target} has no section')
            with cut():
                page.keyboard.press('Home'); pause(0.5)
            return f'{n} header links; "{navl.nth(1).inner_text()}" scrolls to {target}'
        chk('A2', 'Public', 'Header section links scroll to their sections', 'Each header link targets an existing section', a2)

        def a3():
            cap('Guest search: specialty with total vs shown count')
            type_in(page.get_by_placeholder('Specialty, doctor, test or lab'), 'Cardiology')
            click(page.locator('button.hx-find'))
            res = page.get_by_test_id('home-results'); res.wait_for()
            res.scroll_into_view_if_needed(); hold(1.4)
            t1 = res.inner_text()
            m = re.search(r'Showing (\d+) of (\d+)', t1)
            must(m, f'no "Showing X of N" line: {t1[:160]}')
            shown, total = int(m.group(1)), int(m.group(2))
            more = res.get_by_role('button', name=re.compile(r'^Show \d+ more'))
            if total > shown:
                must(more.count() == 1, 'no Show more button')
                click(more); hold(1.2)
                t2 = res.inner_text()
                m2 = re.search(r'Showing (\d+) of (\d+)', t2)
                shown2 = int(m2.group(1)) if m2 else (total if f'{total} matches' in t2 else 0)
                must(shown2 > shown, f'Show more did not reveal more results: {t2[:120]}')
                cards = res.locator('.hx-prov').count()
                must(cards == shown2, f'{cards} cards for {shown2} announced')
            else:
                shown2 = shown
            shot('A3_home_search')
            return f'Cardiology: showing {shown} of {total}, after "Show more" {shown2}'
        chk('A3', 'Public', 'Search counts and Show more', 'Total matches vs displayed results; Show more reveals the rest', a3)

        def a4():
            cap('Search by doctor name: the match is shown on the card')
            type_in(page.get_by_placeholder('Specialty, doctor, test or lab'), 'Salma')
            click(page.locator('button.hx-find'))
            res = page.get_by_test_id('home-results'); res.wait_for(); hold(1.3)
            txt = res.inner_text()
            must('Salma' in txt, 'doctor not shown as the match')
            return txt.split('\n')[0][:120]
        chk('A4', 'Public', 'Search by doctor name', 'Provider found and the matched doctor is shown', a4)

        def a5():
            cap('Language switch: Arabic, right-to-left')
            with cut():
                page.keyboard.press('Home'); pause(0.4)
            click(page.locator('.hx-lang')); pause(0.6)
            must(page.evaluate('document.documentElement.dir') == 'rtl', 'not RTL')
            hold(1.6)
            h1 = page.locator('.hx-hero h1').inner_text()
            click(page.locator('.hx-lang')); pause(0.5)
            must(page.evaluate('document.documentElement.dir') == 'ltr', 'did not switch back')
            return f'Arabic hero: {h1[:60]} · back to English'
        chk('A5', 'Public', 'Arabic / English switch', 'Page switches to Arabic RTL and back', a5)

        def a6():
            cap('Booking from public search requires sign-in')
            type_in(page.get_by_placeholder('Specialty, doctor, test or lab'), 'Dermatology')
            click(page.locator('button.hx-find'))
            res = page.get_by_test_id('home-results'); res.wait_for(); pause(0.6)
            book = res.locator('.hx-prov').first.get_by_test_id('home-result-book')
            must('Sign in to book' in book.inner_text(), 'guest result does not say "Sign in to book"')
            # Final phase: the link opens the provider's booking page; the route guard sends a guest to sign-in first.
            click(book, after=False)
            page.wait_for_url('**/login', timeout=8000); settle()
            hold(1.2)
            must(page.get_by_role('button', name='Sign in', exact=True).count() == 1, 'not on the sign-in page')
            return 'Sign in to book → provider booking page → guard → /login (guest is not signed in)'
        chk('A6', 'Public', 'Public search hands booking to authentication', 'Book on a result opens sign-in', a6)

        def a7():
            cap('Registration with fictional demo data (validation first)')
            click(page.get_by_role('link', name=re.compile('New to MedMind')), after=False)
            page.wait_for_url('**/register'); settle(); pause(0.6)
            hold(1.0)
            click(page.locator('summary', has_text='Demo-only self-registration'))
            click(page.get_by_role('button', name='Create demo patient'))
            errs = page.locator('.field-err')
            must(errs.count() >= 4, f'empty form accepted ({errs.count()} errors)')
            hold(1.2)
            n_err = errs.count()
            type_in(page.locator('#r-name'), 'Nour Demo Tester')
            type_in(page.locator('#r-nationalId'), '29901011234567')
            page.locator('#r-dob').fill('1999-01-01'); beat()
            glide(page.locator('#r-gender')); page.locator('#r-gender').select_option('Female'); beat()
            type_in(page.locator('#r-email'), 'nour.tester@example.com')
            type_in(page.locator('#r-phone'), '01012345678')
            type_in(page.locator('#r-district'), 'Nasr City')
            type_in(page.locator('#r-password'), 'Demo-Tester-2026')
            type_in(page.locator('#r-confirm'), 'Demo-Tester-2026')
            click(page.locator('label.check').last)
            click(page.get_by_role('button', name='Create demo patient'), after=False)
            page.wait_for_url('**/patient', timeout=10000); settle()
            hold(1.6)
            who = page.locator('.sb-user').inner_text()
            must('Nour' in who, f'new patient not signed in: {who}')
            shot('A7_registered_patient_home')
            return f'{n_err} validation errors on empty submit; registered and signed in as "{who.splitlines()[0]}"'
        chk('A7', 'Public', 'Demo self-registration', 'Validation on empty form; valid fictional data creates and signs in a demo patient', a7)

        def a8():
            cap('Sign out, then sign in with the patient demo account')
            sign_out()
            must('/login' in page.url, 'sign out did not return to sign-in')
            must(page.input_value('input[type=email]') == '' and page.input_value('input[autocomplete="current-password"]') == '', 'sign-in form not empty (D-2)')
            cap('A wrong password is refused (the form is no longer a length-only check)')
            type_in(page.locator('input[type=email]'), 'marwan@demo.med')
            type_in(page.locator('input[autocomplete="current-password"]'), 'Not-the-password-1')
            click(page.get_by_role('button', name='Sign in', exact=True))
            err = page.locator('.notice.err').first
            must(err.count() == 1 and '/login' in page.url, 'wrong password accepted (D-3)')
            refused = err.inner_text().splitlines()[-1][:70]   # read before signing in (the notice leaves with the page)
            hold(1.4)
            shot('A8_wrong_password_refused')
            sign_in('marwan@demo.med', 'patient', show=True)
            must('Marwan' in page.locator('.sb-user').inner_text(), 'not signed in as Marwan')
            return f'logout → /login (empty form); wrong password refused: "{refused}"; demo patient signed in'
        chk('A8', 'Public', 'Logout, wrong password, login', 'Sign-out returns to an empty sign-in form; a wrong password is refused; the demo account signs in', a8)

        # ================================================================== B · PATIENT
        scene('patient', 'Patient', 'Booking (in-person and online) · appointments · records · upload · assistant')

        def b1():
            cap('Patient home: next visit, requests, results')
            hold(1.5)
            scroll(700, 8); hold(0.8)
            with cut():
                page.keyboard.press('Home'); pause(0.3)
            return main_text().split('\n')[0][:80]
        chk('B1', 'Patient', 'Patient dashboard', 'Dashboard renders the patient’s next steps', b1)

        def b2():
            cap('Find care: search a doctor, open the facility')
            nav('Find care', '/patient/find-care')
            type_in(page.get_by_label('Search facility, doctor or specialty'), 'Salma')
            pause(0.5)
            cards = page.get_by_test_id('fc-card')
            must(cards.count() >= 1, 'no result for Salma')
            hold(1.0)
            click(cards.first.get_by_role('link', name='View facility'), after=False)
            page.wait_for_url('**/patient/providers/**'); settle(); pause(0.7)
            hold(1.0)
            doc = page.locator('.doc-card', has_text='Salma')
            must(doc.count() >= 1, 'doctor card missing on the facility page')
            click(doc, after=False)
            page.wait_for_url('**/patient/book?**doctor=**'); settle(); pause(0.6)
            return page.url.replace(BASE, '')
        chk('B2', 'Patient', 'Find care → facility → doctor', 'Search finds the doctor; facility page; doctor opens booking', b2)

        def b3():
            cap('Visit type: in-person (fee shown)')
            sv = page.get_by_test_id('step-visit'); sv.wait_for()
            click(sv.locator('button.opt', has_text='In-person'))
            hold(0.8)
            click(page.get_by_role('button', name='Continue to next step'))
            tp = page.get_by_test_id('time-picker'); tp.wait_for()
            cap(f'Date: the clinic day {DESK_LABEL}; times in morning, afternoon and evening light')
            day = tp.locator(f'.tp-days button[aria-label^="{DESK_LABEL}"]')
            if day.count() == 0:
                nxt = tp.get_by_role('button', name='Next week')
                if nxt.count():
                    click(nxt)
            day = tp.locator(f'.tp-days button[aria-label^="{DESK_LABEL}"]')
            must(day.count() == 1 and day.is_enabled(), f'{DESK_LABEL} not offered')
            click(day); pause(0.5)
            parts = {}
            chosen = None
            for part, label in [('morning', 'Morning'), ('afternoon', 'Afternoon'), ('evening', 'Evening')]:
                grp = tp.locator('section.tp-group').filter(has_text=label)
                free = grp.locator('.tp-slots button:not([disabled])')
                if grp.count() == 0 or free.count() == 0:
                    parts[part] = 'no free slot'
                    continue
                b = free.nth(min(1, free.count() - 1))
                click(b); pause(0.4)
                dp = tp.get_attribute('data-daypart')
                parts[part] = dp
                must(dp == part, f'{part} slot gave data-daypart={dp}')
                hold(1.5)
                shot(f'B3_booking_{part}')
                chosen = b.inner_text().strip()
            must(chosen, 'no free slot on the clinic day')
            S['time'] = chosen
            return f'{DESK_LABEL}; day parts {parts}; chosen {chosen}'
        chk('B3', 'Patient', 'Visit type, date and time with day-part atmosphere', 'Morning/afternoon/evening slots change the light; a free slot can be chosen', b3)

        def b4():
            cap('Review and submit: the request is Pending until the front desk confirms')
            click(page.locator('.tp-bar').get_by_role('button'))
            rv = page.get_by_test_id('step-review'); rv.wait_for(); hold(1.2)
            led = page.get_by_test_id('review-ledger').inner_text()
            must(S['time'] in led and 'In-person' in led, 'review does not show the choices')
            click(page.get_by_test_id('booking-submit'), after=False)
            res = page.get_by_test_id('booking-result'); res.wait_for(); pause(0.4)
            ref = page.get_by_test_id('booking-ref').inner_text().strip()
            S['ref'] = ref
            cap(f'Request {ref} sent: status Pending — not confirmed until the front desk confirms it')
            txt = res.inner_text()
            must('Not confirmed yet' in txt, 'result does not say "Not confirmed yet"')
            hold(1.8)
            shot('B4_booking_result')
            return f'{ref} · "Not confirmed yet" · {S["time"]} on {DESK_LABEL}'
        chk('B4', 'Patient', 'Submit appointment request', 'One request is created with Pending / not confirmed status and a reference', b4)

        def b4b():
            cap('Second request: an online consultation — this provider asks for advance payment before joining')
            with cut():
                page.goto(BASE + '/patient/book?doctor=d1'); settle()
                sv = page.get_by_test_id('step-visit'); sv.wait_for()
                click(sv.locator('button.opt', has_text='Online'))
                click(page.get_by_role('button', name='Continue to next step'))
                tp = page.get_by_test_id('time-picker'); tp.wait_for(); pause(0.3)
                day = tp.locator(f'.tp-days button[aria-label^="{DAY2_LABEL}"]')
                if day.count() == 0 and tp.get_by_role('button', name='Next week').count():
                    click(tp.get_by_role('button', name='Next week'))
                    day = tp.locator(f'.tp-days button[aria-label^="{DAY2_LABEL}"]')
                must(day.count() == 1 and day.is_enabled(), f'{DAY2_LABEL} not offered')
                click(day); pause(0.4)
                avoid = SEED_TIMES | {S['time']}
                free = tp.locator('.tp-slots button:not([disabled])')
                pick = next((i for i in range(free.count()) if re.search(r'\d{2}:\d{2}', free.nth(i).inner_text()).group(0) not in avoid), None)
                must(pick is not None, 'no free online slot')
                S['otime'] = re.search(r'\d{2}:\d{2}', free.nth(pick).inner_text()).group(0)
                click(free.nth(pick))
                click(page.locator('.tp-bar').get_by_role('button'))
            page.get_by_test_id('step-review').wait_for(); pause(0.4)
            pol = page.get_by_test_id('review-policy')
            must(pol.get_attribute('data-policy') == 'required-advance', f'policy {pol.get_attribute("data-policy")}')
            glide(pol); hold(1.6)
            click(page.get_by_test_id('booking-submit'), after=False)
            res = page.get_by_test_id('booking-result'); res.wait_for(); pause(0.4)
            S['oref'] = page.get_by_test_id('booking-ref').inner_text().strip()
            txt = res.inner_text()
            must('Not confirmed yet' in txt and 'Prepare for your visit' in txt, 'result does not explain the next steps')
            hold(1.4)
            shot('B4b_online_request')
            return f'{S["oref"]} · online {S["otime"]} on {DAY2_LABEL} · review showed "advance payment required"; Pending'
        chk('B4b', 'Patient', 'Online consultation request', 'Review shows the provider’s required advance payment; the request is Pending with next steps', b4b)

        def b5():
            cap('Appointments → Requests: the new request is Pending')
            nav('Appointments', '/patient/appointments')
            click(page.get_by_role('tab', name=re.compile('^Requests')))
            card = waitvis(page.locator('.appt-card', has_text=S['time']).filter(has_text='Salma'))
            must(card.count() >= 1, 'request not under Requests')
            must(card.first.get_attribute('data-status') == 'Pending', 'not Pending')
            hold(1.4)
            return f'{S["ref"]} listed under Requests as Pending'
        chk('B5', 'Patient', 'Request visible with Pending status', 'Request appears under Requests as Pending', b5)

        def b6():
            cap('Cancelling needs a reason (kept here); rescheduling refuses the same time')
            click(page.get_by_role('tab', name=re.compile('^Upcoming')))
            cbtn = page.get_by_role('button', name='Cancel…')
            must(cbtn.count() >= 1, 'no cancellable upcoming visit')
            click(cbtn.first)
            dlg = page.get_by_role('dialog')
            click(dlg.get_by_role('button', name='Cancel appointment'))
            must(dlg.locator('.field-err').count() >= 1, 'cancellation accepted without a reason')
            hold(1.2)
            click(dlg.get_by_role('button', name='Keep appointment'))
            out = 'cancel: reason required → kept'
            card = page.locator('.appt-card[data-status="Confirmed"]').filter(has=page.get_by_role('button', name='Reschedule…')).first
            if card.count():
                ctime = re.search(r'\b(\d{2}:\d{2})\b', card.inner_text()).group(1)
                click(card.get_by_role('button', name='Reschedule…'))
                dlg = page.get_by_role('dialog'); dlg.locator('.tp').wait_for(); pause(0.4)
                cur = dlg.locator('.tp-slots button', has_text=ctime)
                if cur.count() == 1 and cur.is_enabled():
                    click(cur)
                    click(dlg.get_by_role('button', name='Request this time'))
                    same = 'That is your current time' in dlg.inner_text()
                    must(same, 'same time accepted as a new request')
                    hold(1.2)
                    out += f'; reschedule to the same time ({ctime}) refused'
                else:
                    out += '; current slot not on the first picker day — reschedule left untouched'
                page.keyboard.press('Escape'); pause(0.5)
                must(page.get_by_role('dialog').count() == 0, 'reschedule dialog did not close')
            return out
        chk('B6', 'Patient', 'Cancellation and reschedule safeguards', 'Cancel requires a reason; reschedule dialog validates the new time', b6)

        def b7():
            cap('Lab test booking at Nile Diagnostic Labs (for the laboratory journey)')
            nav('Find care', '/patient/find-care')
            type_in(page.get_by_label('Search facility, doctor or specialty'), 'Nile')
            pause(0.4)
            labcard = page.get_by_test_id('fc-card').filter(has_text='Nile Diagnostic')
            must(labcard.count() >= 1, 'Nile Diagnostic Labs not found')
            click(labcard.first.get_by_role('link', name='View facility'), after=False)
            page.wait_for_url('**/patient/providers/**'); settle(); pause(0.6)
            tests = page.get_by_test_id('lab-tests').locator('a')
            must(tests.count() >= 1, 'no lab tests listed')
            S['test'] = tests.first.locator('b').inner_text().strip()
            click(tests.first, after=False)
            page.wait_for_url('**/patient/book?provider=**&test=**'); settle()
            tp = page.locator('.tp'); tp.wait_for(); pause(0.5)
            day = tp.locator(f'.tp-days button[aria-label^="{DESK_LABEL}"]')
            if day.count() == 0 and tp.get_by_role('button', name='Next week').count():
                click(tp.get_by_role('button', name='Next week'))
            day = tp.locator(f'.tp-days button[aria-label^="{DESK_LABEL}"]')
            must(day.count() == 1 and day.is_enabled(), f'{DESK_LABEL} not offered for the lab test')
            click(day)
            free = tp.locator('.tp-slots button:not([disabled])')
            avoid = SEED_TIMES | {S['time']}
            pick = next((i for i in range(free.count()) if re.search(r'\d{2}:\d{2}', free.nth(i).inner_text()).group(0) not in avoid), 0)
            click(free.nth(pick))
            S['labtime'] = tp.locator('.tp-slots button[aria-pressed="true"]').first.inner_text().strip()
            click(page.locator('.tp-bar').get_by_role('button'))
            page.get_by_test_id('step-review').wait_for(); pause(0.5)
            click(page.get_by_test_id('booking-submit'), after=False)
            page.get_by_test_id('booking-result').wait_for(); pause(0.4)
            S['labref'] = page.get_by_test_id('booking-ref').inner_text().strip()
            hold(1.2)
            return f'{S["test"]} · {S["labref"]} · {S["labtime"]} on {DESK_LABEL} · Pending'
        chk('B7', 'Patient', 'Lab test request', 'Test-first booking (no doctor) is saved as a Pending request', b7)

        def b8():
            cap('Medical record and a released report')
            nav('Medical record', '/patient/record')
            hold(1.0)
            tabs = page.get_by_role('tab')
            names = [tabs.nth(i).inner_text().strip() for i in range(tabs.count())]
            for nm in ('Clinical Notes', 'Lab Results'):
                t = page.get_by_role('tab', name=nm, exact=True)
                if t.count():
                    click(t); hold(0.9)
            nav('Reports', '/patient/reports')
            hold(0.8)
            view = page.get_by_role('link', name=re.compile('View report'))
            must(view.count() >= 1, 'no released report to open')
            click(view.first, after=False)
            page.wait_for_url('**/patient/reports/**'); settle(); pause(0.6)
            hold(1.5)
            title = page.locator('h1').first.inner_text()
            with cut():
                page.go_back(); settle(); pause(0.4)
            return f'record tabs {names}; opened "{title[:60]}"'
        chk('B8', 'Patient', 'Medical record and released reports', 'Record tabs render; a released report opens', b8)

        def b9():
            cap('Upload a synthetic sample report through the interface')
            click(page.get_by_role('button', name='Upload a document'))
            dlg = page.get_by_role('dialog')
            type_in(dlg.get_by_label('Report title'), 'Synthetic CBC sample (demo upload)')
            dlg.get_by_label('Report date').fill((TODAY - datetime.timedelta(days=5)).isoformat()); beat()
            dlg.locator('input[type=file]').set_input_files(SAMPLE_PDF); beat()
            prov = dlg.get_by_test_id('upload-provider')
            if prov.count():
                glide(prov); prov.select_option('pr4'); beat()
            click(dlg.get_by_role('button', name='Upload', exact=True), after=False)
            page.get_by_text('Upload complete').wait_for(timeout=8000)
            hold(1.4)
            r = row('Synthetic CBC sample (demo upload)')
            must(r.count() == 1, 'uploaded document not listed')
            st = r.locator('[data-testid="patient-report-status"]').inner_text()
            must(st == 'Not reviewed yet', f'upload status "{st}"')
            shot('B9_upload_saved')
            return f'listed as "{st}" (patient upload, unverified)'
        chk('B9', 'Patient', 'Upload a synthetic report', 'File is saved once as the patient’s own unverified document', b9)

        def b10():
            cap('Notification centre (in-app only; nothing is sent by SMS or e-mail)')
            bell = page.locator('[data-testid="notification-bell"]:visible').first
            click(bell)
            panel = page.get_by_test_id('notification-centre'); panel.wait_for()
            n = panel.get_by_test_id('nc-item').count()
            hold(1.6)
            txt = panel.inner_text()
            must('Nothing is sent by SMS, e-mail or push' in txt, 'no-delivery statement missing')
            page.keyboard.press('Escape'); pause(0.4)
            must(page.get_by_test_id('notification-centre').count() == 0, 'Escape did not close the panel')
            return f'{n} notifications; panel closes with Escape'
        chk('B10', 'Patient', 'Notification centre', 'Panel lists in-app notifications and closes', b10)

        def ask(q, wait_more=0.0):
            inp = page.locator('input[aria-label="Message the demo assistant"]')
            before = page.get_by_test_id('msg-ai').count()
            type_in(inp, q)
            page.keyboard.press('Enter')
            page.wait_for_function("n => document.querySelectorAll('[data-testid=msg-ai]').length > n", arg=before, timeout=12000)
            pause(0.5 + wait_more)
            return page.get_by_test_id('msg-ai').last.inner_text()

        def b11():
            cap('Assistant (simulated): next appointment')
            nav('AI assistant', '/patient/assistant')
            hold(0.8)
            a1 = ask('When is my next appointment?'); hold(1.6)
            cap('Assistant: latest released results (quoted exactly, no interpretation)')
            a2 = ask('Show my latest results'); hold(1.6)
            must('Synthetic CBC sample' not in a2, 'assistant quoted the patient upload as a result')
            cap('Assistant: finding care')
            a3 = ask('Find a cardiologist in Cairo'); hold(1.4)
            last = page.get_by_test_id('msg-ai').last
            acts = last.locator('a, button')
            act_names = [acts.nth(i).inner_text().strip() for i in range(min(acts.count(), 4))]
            return f'next-visit reply: "{a1[:70]}…"; results reply: "{a2[:60]}…"; actions offered: {act_names}'
        chk('B11', 'Patient', 'Assistant answers appointment, results and find-care questions', 'Simulated replies from the shared demo data, with actions', b11)

        def b12():
            cap('Assistant → front desk: create an escalation request')
            a = ask('I need help from the front desk with my booking')
            last = page.get_by_test_id('msg-ai').last
            must(last.locator('[data-testid="esc-open"]').count() == 1, 'no front-desk action in the reply')
            click(last.locator('[data-testid="esc-open"]'))
            form = page.locator('[data-testid="esc-form"]'); form.wait_for()
            sel = form.locator('select')
            must(sel.nth(0).locator('option[value="pr1"]').count() == 1, 'Al Salam not offered as a destination')
            glide(sel.nth(0)); sel.nth(0).select_option('pr1'); beat()
            S['esc_default_note'] = 'destination chosen explicitly: Al Salam International Hospital (pr1)'
            if sel.count() > 1:
                glide(sel.nth(1)); sel.nth(1).select_option('booking'); beat()
            type_in(form.locator('textarea'), 'Please help me confirm my Sunday evening visit.') if form.locator('textarea').count() else None
            click(form.locator('[data-testid="esc-submit"]'))
            hold(1.4)
            rowx = page.locator('[data-testid="my-esc-row"]').first
            must(rowx.count() == 1, 'my front-desk request not listed')
            txt = rowx.inner_text()
            m = re.search(r'(ESC-[\w-]+|REQ-[\w-]+|#\w[\w-]+)', txt)
            S['esc'] = m.group(1) if m else txt.split('\n')[0]
            must('Open' in txt, f'new request not Open: {txt[:80]}')
            return f'request {S["esc"]} Open'
        chk('B12', 'Patient', 'Assistant escalation to the front desk', 'A front-desk request is created and shown as Open', b12)

        def b13():
            cap('Conversation history: start a new chat, restore the earlier one')
            click(page.get_by_role('button', name='Start a new conversation')); pause(0.5)
            must(page.get_by_test_id('msg-user').count() == 0, 'new conversation kept old messages')
            hist_btn = page.get_by_test_id('conv-history-btn')
            if hist_btn.count() and hist_btn.is_visible():
                click(hist_btn)
            items = waitvis(page.locator('[data-testid="conv-item"]:visible'))
            must(items.count() >= 1, 'no saved conversation')
            hold(1.0)
            click(items.first.locator('.asst-hist-open'))
            must(page.get_by_test_id('msg-user').count() >= 1, 'restored conversation is empty')
            hold(1.2)
            return f'{items.count()} saved conversation(s); restore works'
        chk('B13', 'Patient', 'Conversation history', 'Conversations are saved and can be restored', b13)

        # ================================================================== C · RECEPTION
        sign_out()
        scene('reception', 'Front desk (Receptionist)', 'Confirm · preparation summary · search · walk-in · escalation')

        def c1():
            sign_in('rec1@demo.med', 'reception')
            cap('Front-desk home: counters for the clinic day and pending requests')
            hold(1.5)
            kp = page.get_by_test_id('desk-kpis').inner_text().replace('\n', ' ')
            return kp[:160]
        chk('C1', 'Reception', 'Front-desk dashboard', 'Desk counters and pending requests render', c1)

        def c2():
            cap(f'Front desk: the patient’s request {S.get("ref", "")} is waiting — find it by its reference and confirm it')
            nav('Appointments & requests', '/reception/requests')
            type_in(page.get_by_label('Patient name, patient ID, phone or reference'), S['ref'])
            pause(0.5)
            r = row(S['ref'])
            must(r.count() == 1, f'{S["ref"]} not in the queue')
            hold(1.0)
            click(r.get_by_role('button', name='Confirm request'))
            note = page.locator('.notice.success').first
            must(note.count() == 1 and 'confirmed' in note.inner_text().lower(), 'no confirmation feedback')
            hold(1.6)
            shot('C2_request_confirmed')
            return note.inner_text().split('\n')[0][:120]
        chk('C2', 'Reception', 'Confirm the patient’s request', 'Request found by reference and confirmed', c2)

        def c2b():
            cap(f'Confirm the online request {S.get("oref", "")}: the desk sees a preparation summary (step states and payment status only)')
            type_in(page.get_by_label('Patient name, patient ID, phone or reference'), S['oref'])
            pause(0.5)
            r = row(S['oref'])
            must(r.count() == 1, f'{S["oref"]} not in the queue')
            click(r.get_by_role('button', name='Confirm request'))
            must(page.locator('.notice.success').count() >= 1, 'no confirmation feedback')
            with cut():
                page.goto(BASE + f'/reception/requests?view=confirmed&q={S["oref"]}&open={S["oref"]}'); settle(); pause(0.5)
            dp = waitvis(page.get_by_test_id('desk-prep'))
            must(dp.count() == 1, 'no preparation summary in the details')
            txt = dp.first.inner_text()
            must('Not paid in advance' in txt, f'payment status missing: {txt[:80]}')
            glide(dp.first); hold(1.8)
            shot('C2b_desk_preparation_summary')
            st = dp.first.get_attribute('data-state')
            page.keyboard.press('Escape'); pause(0.4)
            return f'{S["oref"]} confirmed; desk summary "{st}", payment "Not paid in advance"; no form answers shown'
        chk('C2b', 'Reception', 'Confirm the online request; preparation summary', 'Confirmed; the desk sees step states and payment status only', c2b)

        def c3():
            cap('Patient search by name')
            box = page.get_by_label('Patient name, patient ID, phone or reference')
            choose_view('All')
            type_in(box, 'Marwan')
            pause(0.6)
            waitvis(page.locator('table tbody tr'))
            n = page.locator('table tbody tr').count()
            must(n >= 1, 'no rows for Marwan')
            hold(1.2)
            with cut():
                clear = page.get_by_role('button', name='Clear filters')
                if clear.count():
                    click(clear.first)
            return f'{n} rows for "Marwan"'
        chk('C3', 'Reception', 'Patient search', 'Search by patient name lists the patient’s bookings', c3)

        def c5():
            cap('Register a walk-in (no MedMind profile)')
            nav('Front desk', '/reception')   # final phase: check-in (C4) moved to the preparation scene, so C5 starts from Requests
            click(page.get_by_role('button', name=re.compile('Register walk-in')))
            f = page.get_by_test_id('walkin-form'); f.wait_for()
            click(f.get_by_label('No MedMind profile'))
            type_in(f.get_by_label('Patient name'), 'Walk-in Demo Visitor')
            sel = f.locator('select').nth(1)
            opts = sel.locator('option').all_inner_texts()
            must(len(opts) >= 2, 'no free walk-in time on the desk day')
            glide(sel); sel.select_option(index=1); beat()
            click(f.get_by_role('button', name='Book walk-in'))
            pause(0.6)
            must(page.locator('table tbody tr', has_text='Walk-in Demo Visitor').count() >= 1, 'walk-in not on the board')
            hold(1.4)
            return f'walk-in booked at {opts[1]}'
        chk('C5', 'Reception', 'Walk-in registration', 'Walk-in without a profile is booked and appears on the board', c5)

        def c6():
            cap(f'Escalation {S.get("esc", "")} from the patient’s assistant chat: assign, review, resolve with a note')
            nav('AI escalations', '/reception/escalations')
            r = row(S.get('esc', 'Marwan'), 8000)
            must(r.count() == 1, f'escalation {S.get("esc")} not listed')
            hold(0.9)
            if r.get_by_role('button', name='Assign to me').count():
                click(r.get_by_role('button', name='Assign to me'))
            click(r.get_by_role('button', name='View'))
            dlg = page.get_by_role('dialog'); hold(1.3)
            click(dlg.get_by_role('button', name='Resolve'))
            type_in(page.get_by_role('dialog').locator('textarea'), 'We called the patient and helped with the booking.')
            click(page.get_by_role('button', name='Resolve request'))
            pause(0.5)
            note = page.locator('.notice.success').first
            must(note.count() == 1 and 'resolved' in note.inner_text(), 'no resolution feedback')
            hold(1.0)
            rt = page.get_by_role('tab', name=re.compile('^Resolved'))
            if rt.count() == 0:
                rt = page.get_by_role('button', name=re.compile('^Resolved'))
            click(rt)
            st = page.locator('table tbody tr').filter(has_text=S.get('esc', 'Marwan')).first.inner_text()
            must('Resolved' in st, f'not resolved: {st[:100]}')
            hold(1.4)
            return 'Open → Assigned → Resolved (with a note)'
        chk('C6', 'Reception', 'Handle the assistant escalation', 'Escalation assigned and resolved with a note', c6)

        def c7():
            cap('Permission check: the front desk cannot open the doctor workspace')
            page.goto(BASE + '/doctor'); settle(); pause(0.5)
            ok = page.get_by_text('This workspace isn’t available to your account').count() == 1
            hold(1.3)
            must(ok, 'reception reached the doctor workspace')
            with cut():
                page.goto(BASE + '/reception'); settle()
            return 'refused: "This workspace isn’t available to your account"'
        chk('C7', 'Reception', 'Reception cannot open doctor workspace', 'Access is refused', c7)

        # ================================================================== P · VISIT PREPARATION & ARRIVAL
        sign_out()
        scene('prepare', 'Visit preparation & arrival', 'Prepare for your visit · simulated payment · readiness · check-in')

        def readiness():
            c = page.get_by_test_id('prep-readiness')
            return c.get_attribute('data-state') if c.count() else None

        def p1():
            sign_in('marwan@demo.med', 'patient')
            cap(f'Patient: {S.get("ref", "")} is now confirmed — the patient is asked to prepare for the visit')
            cap('Notification centre: the front desk’s confirmation arrived (in-app only)')
            click(page.locator('[data-testid="notification-bell"]:visible').first)
            panel = page.get_by_test_id('notification-centre'); panel.wait_for()
            conf = panel.get_by_test_id('nc-item').filter(has_text='Your visit is confirmed')
            must(conf.count() >= 1, 'no "Your visit is confirmed" notification after the desk confirmed')
            glide(conf.first); hold(1.8)
            page.keyboard.press('Escape'); pause(0.5)
            dash = waitvis(page.get_by_test_id('dash-prepare'))
            must(dash.count() >= 1, 'no "prepare for your visit" card on the patient home')
            glide(dash.first); hold(1.3)
            nav('Appointments', '/patient/appointments')
            card = waitvis(page.locator('.appt-card', has_text=S['time']).filter(has_text='Salma'))
            must(card.count() >= 1, 'confirmed in-person visit not under Upcoming')
            click(card.first.get_by_test_id('appt-prepare'), after=False)
            page.wait_for_url(f'**/patient/prepare/{S["ref"]}'); settle(); pause(0.5)
            cap(f'{S["ref"]} · in-person: the fee is paid at the facility; read the clinic’s instructions')
            st0 = readiness()
            must(page.get_by_test_id('prep-pay').count() == 0, 'online payment offered for a pay-at-facility visit')
            hold(1.4)
            click(page.get_by_test_id('prep-ack-box'))
            click(page.get_by_test_id('prep-ack'))
            must(readiness() == 'ready', f'readiness {readiness()} after acknowledging')
            hold(1.6)
            shot('P1_in_person_ready')
            return f'{S["ref"]}: confirmation notification shown; {st0} → ready; pay at the facility (nothing paid in the app)'
        chk('P1', 'Preparation', 'Confirmation notice and in-person visit preparation (pay at the facility)', '"Your visit is confirmed" notification; mandatory instructions acknowledged → Ready; nothing is paid in the app', p1)

        def p2():
            cap(f'{S.get("oref", "")} · online consultation: joining waits for the required advance payment')
            nav('Video visits', '/patient/teleconsult')
            link = page.locator(f'a[href="/patient/teleconsult/room/{S["oref"]}"]')
            if link.count():
                click(link.first, after=False)
            else:
                page.goto(BASE + f'/patient/teleconsult/room/{S["oref"]}')
            page.wait_for_url(f'**/room/{S["oref"]}'); settle(); pause(0.5)
            must(page.get_by_test_id('tc-join-blocked').count() == 1 and page.locator('button.tc-join').is_disabled(), 'join not blocked before the required payment')
            hold(1.5)
            shot('P2_join_blocked')
            click(page.get_by_test_id('tc-join-prepare'), after=False)
            page.wait_for_url(f'**/patient/prepare/{S["oref"]}'); settle(); pause(0.5)
            cap('Confirm contact details and the short visit form')
            type_in(page.get_by_test_id('prep-phone'), '01012345678')
            click(page.get_by_test_id('prep-confirm-info'))
            sel = page.get_by_test_id('prep-form-companion'); glide(sel); sel.select_option('no'); beat()
            click(page.get_by_test_id('prep-form-save'))
            st1 = readiness()
            cap('Simulated advance payment — no card details; the first attempt is declined')
            click(page.get_by_test_id('prep-pay'))
            sim = page.get_by_test_id('prep-sim'); sim.wait_for(); hold(1.5)
            must('simulation' in sim.inner_text().lower() and sim.locator('input').count() == 0, 'payment sheet not labelled as a simulation, or asks for input')
            shot('P2_simulation_sheet')
            click(page.get_by_test_id('sim-pay-fail'))
            must(page.get_by_test_id('prep-item-payment').get_attribute('data-state') == 'failed' and readiness() == 'attention', f'declined attempt not shown ({readiness()})')
            hold(1.5)
            cap('Retry: the simulated payment succeeds and the visit is ready')
            click(page.get_by_test_id('prep-pay')); page.get_by_test_id('prep-sim').wait_for(); pause(0.5)
            click(page.get_by_test_id('sim-pay-success'))
            paid = page.get_by_test_id('prep-paid')
            must(paid.count() == 1 and readiness() == 'ready', f'payment not recorded ({readiness()})')
            glide(paid); hold(1.8)
            shot('P2_online_ready')
            return f'{S["oref"]}: join blocked → details + form ({st1}) → declined (attention) → retry succeeded → ready · {paid.inner_text().split()[-1]}'
        chk('P2', 'Preparation', 'Online consultation: required advance payment (simulated)', 'Join blocked until paid; declined attempt → attention; retry → Ready; no card fields', p2)

        def b14():
            cap('Waiting room: join is open; recording consent not yet given → declined → given')
            with cut():
                page.goto(BASE + f'/patient/teleconsult/room/{S["oref"]}'); settle()
            before = page.get_by_test_id('tc-before'); before.wait_for(); pause(0.5)
            must(page.get_by_test_id('tc-join-blocked').count() == 0 and not page.locator('button.tc-join').is_disabled(), 'join still blocked after the payment')
            states = []
            def chip():
                c = page.locator('.tc-cons').first
                return c.get_attribute('data-state') if c.count() else None
            states.append(chip()); hold(1.1)
            must(page.get_by_test_id('tc-decline').count() == 1, 'decline button missing while consent is pending')
            click(page.get_by_test_id('tc-decline')); hold(1.2)
            states.append(chip())
            click(before.locator('input[type=checkbox]')); hold(1.2)
            states.append(chip())
            must(states == ['pending', 'declined', 'given'], f'consent states {states}')
            cap('Join, open the demo controls and keep them open at human pace (D-1 retest, no waiting workaround)')
            click(page.locator('button.tc-join'))
            call = page.get_by_test_id('tc-call'); call.wait_for(); pause(0.6)
            click(call.locator('.tc-sim summary'))
            hold(3.4)   # the call timer ticks and the doctor's first message arrives while the controls are open
            must(call.locator('details.tc-sim').evaluate('d => d.open'), 'demo controls closed by themselves (D-1)')
            click(call.get_by_role('radio', name='Connection lost')); hold(1.4)
            must(call.locator('.tc-lost').count() == 1, 'lost-connection state missing')
            click(call.get_by_role('button', name='Reconnect')); pause(0.8)
            must(call.locator('details.tc-sim').evaluate('d => d.open'), 'demo controls closed after reconnecting')
            shot('B14_controls_open_after_reconnect')
            click(page.locator('button[title="Leave the call"]'))
            after = page.get_by_test_id('tc-after'); after.wait_for(); hold(1.3)
            must(after.get_attribute('data-ended') == 'left' and 'does not end the visit' in after.inner_text(), 'leaving was treated as completion')
            return f'consent {states}; controls stayed open for 3.4 s and through lost/reconnect; left without completing'
        chk('B14', 'Patient', 'Video visit: consent states and demo controls at human pace (D-1 retest)', 'Consent pending → declined → given; controls stay open; leaving never completes the visit', b14)

        sign_out()
        def c4():
            sign_in('rec1@demo.med', 'reception')
            cap(f'Front desk: the patient arrives for {S.get("ref", "")} on {DESK_LABEL} and is checked in')
            page.locator('input[aria-label="Day"]').fill(DESK.isoformat()); pause(0.6)
            r = row(S['ref'])
            if r.count() == 0:
                r = page.locator('table tbody tr').filter(has_text=S['time']).filter(has_text='Marwan').first
            must(r.count() == 1, 'confirmed visit not on the desk board')
            click(r.get_by_role('button', name='Check in'))
            badge = r.locator('.badge').first.inner_text()
            must(badge == 'Checked In', f'badge "{badge}"')
            hold(1.6)
            shot('C4_checked_in')
            return f'board badge: {badge}'
        chk('C4', 'Reception', 'Check-in', 'Confirmed in-person visit on the desk day becomes Checked In', c4)

        # ================================================================== D · DOCTOR
        sign_out()
        scene('doctor', 'Doctor', 'Worklist · chart · note · AI documentation review · video clinic')

        def d1():
            sign_in('salma@demo.med', 'doctor')
            cap(f'Doctor: the checked-in patient ({S.get("ref", "")}) leads the worklist')
            hold(1.5)
            focus = page.get_by_test_id('doc-focus').inner_text()
            must('Checked in' in focus, 'focus panel does not lead with the checked-in patient')
            r = page.locator('table tbody tr').filter(has_text=S['time']).first
            must(r.count() == 1 and 'Checked In' in r.inner_text(), 'checked-in visit not on the worklist')
            must('Complete' not in r.inner_text(), 'doctor offered in-person completion')
            return f'focus: {focus.splitlines()[0][:60]}; no in-person "Complete" for the doctor'
        chk('D1', 'Doctor', 'Doctor worklist', 'Checked-in patient is first; doctor cannot complete an in-person visit', d1)

        def d2():
            cap('Schedule (day view of the clinic day)')
            nav('Schedule', '/doctor/schedule')
            hold(1.2)
            day = page.get_by_role('tab', name='Day')
            if day.count():
                click(day)
                sd = page.get_by_label('Start date')
                if sd.count():
                    sd.fill(DESK.isoformat()); pause(0.6)
                hold(1.2)
            must(page.locator('[data-testid="error-boundary"]').count() == 0, 'schedule crashed')
            return 'schedule renders (week and day view)'
        chk('D2', 'Doctor', 'Doctor schedule', 'Schedule renders including the walk-in', d2)

        def d3():
            cap('Open the chart from the visit and write a note')
            nav('Today', '/doctor')
            r = page.locator('table tbody tr').filter(has_text=S['time']).first
            click(r.get_by_role('link', name='Write note'), after=False)
            page.wait_for_url('**/doctor/patients/**'); settle(); pause(0.6)
            hold(1.0)
            click(page.get_by_role('button', name='Write a note for this visit'))
            type_in(page.get_by_label('Chief complaint (subjective)'), 'Itchy rash on the forearm for one week (demo)')
            type_in(page.get_by_label('Assessment', exact=True), 'Likely contact dermatitis (demo note)')
            click(page.get_by_role('button', name='Save note'))
            r = page.locator('table tbody tr').filter(has_text='Itchy rash').first
            must(r.count() == 1, 'saved note not listed')
            hold(1.2)
            cap('Release the note to the patient (locks it)')
            click(r.get_by_role('button', name='Release to patient…'))
            click(page.get_by_test_id('note-release-confirm'))
            r = page.locator('table tbody tr').filter(has_text='Itchy rash').first
            must(r.get_by_role('button', name='Edit note').count() == 0, 'released note still editable')
            hold(1.4)
            shot('D3_note_released')
            return 'note saved for the encounter, released, locked'
        chk('D3', 'Doctor', 'Clinical note for the visit', 'Note saved in visit context; released; no longer editable', d3)

        def d4():
            cap('AI documentation review: attest each section, approve, then release separately')
            nav('AI report review', '/doctor/ai-reports')
            hold(0.8)
            lk = page.locator('a[href="/doctor/ai-reports/REP-AI-802"]')
            if lk.count():
                click(lk, after=False)
            else:
                page.goto(BASE + '/doctor/ai-reports/REP-AI-802')
            page.wait_for_url('**/ai-reports/REP-AI-802'); settle(); pause(0.6)
            hold(1.2)
            click(page.get_by_test_id('open-approve'))
            dlg = page.locator('[role="dialog"]')
            must(dlg.locator('[data-testid="approve-submit"]').is_disabled(), 'approve enabled without attestation')
            boxes = dlg.locator('input[type="checkbox"]')
            for i in range(boxes.count()):
                click(boxes.nth(i), after=False); pause(0.25)
            hold(0.8)
            click(dlg.locator('[data-testid="approve-submit"]'))
            must(page.get_by_test_id('ai-not-released').count() == 1, 'approved draft not marked unreleased')
            hold(1.2)
            click(page.get_by_test_id('ai-release'))
            click(page.get_by_test_id('ai-release-confirm'))
            must(page.get_by_test_id('ai-released').count() == 1, 'release not shown')
            hold(1.4)
            return f'{boxes.count()} attestations → approved (hidden) → released'
        chk('D4', 'Doctor', 'AI documentation review', 'Approval needs attestation; release is a separate step', d4)

        def d5():
            cap(f'Before the online visit {S.get("oref", "")}: the patient’s pre-visit answers — no payment details for clinicians')
            with cut():
                page.goto(BASE + f'/doctor/patients/P-1002?appt={S["oref"]}'); settle(); pause(0.5)
            dc = waitvis(page.get_by_test_id('doc-prep'))
            must(dc.count() == 1, 'no pre-visit information on the chart')
            txt = dc.first.inner_text()
            must('01012345678' in txt, 'pre-visit answers missing')
            must('EGP' not in txt and 'SIM' not in txt and 'paid' not in txt.lower(), 'payment information shown to the doctor')
            glide(dc.first); hold(1.5)
            cap('Video clinic (simulated): consent is read-only for the doctor; ending the call completes the online visit')
            nav('Video clinic', '/doctor/teleconsult')
            hold(0.8)
            lk = page.locator(f'a[href="/doctor/teleconsult/room/{S["oref"]}"]')
            if lk.count():
                click(lk, after=False)
            else:
                page.goto(BASE + f'/doctor/teleconsult/room/{S["oref"]}')
            page.wait_for_url(f'**/room/{S["oref"]}'); settle(); pause(0.6)
            must(page.get_by_test_id('tc-before').locator('input[type=checkbox]').count() == 0, 'doctor can tick consent')
            cs = page.get_by_test_id('tc-consent-status').inner_text()
            must('given' in cs.lower(), f'doctor does not see the patient’s consent: {cs[:60]}')
            hold(1.3)
            click(page.locator('button.tc-join'))
            page.get_by_test_id('tc-call').wait_for(); hold(1.5)
            click(page.locator('button[title="End Consultation"]'))
            page.get_by_test_id('tc-after').wait_for(); hold(1.5)
            return f'pre-visit answers shown without payment; consent read-only ("{cs[:50]}"); {S["oref"]} ended by the doctor'
        chk('D5', 'Doctor', 'Doctor: pre-visit information and video visit', 'Pre-visit answers without payment; consent read-only; the doctor ends the prepared online visit', d5)

        def d6():
            cap('Permission check: the doctor cannot open the platform console')
            page.goto(BASE + '/admin'); settle(); pause(0.5)
            ok = page.get_by_text('This workspace isn’t available to your account').count() == 1 or '/login' in page.url
            hold(1.2)
            must(ok, 'doctor reached /admin')
            with cut():
                page.goto(BASE + '/doctor'); settle()
            return 'refused'
        chk('D6', 'Doctor', 'Doctor cannot open admin console', 'Access refused', d6)

        # front desk completes the checked-in visit (desk-completed in-person lifecycle)
        sign_out()
        def d7():
            cap(f'Front desk completes the checked-in visit {S.get("ref", "")}')
            sign_in('rec1@demo.med', 'reception')
            page.locator('input[aria-label="Day"]').fill(DESK.isoformat()); pause(0.6)
            r = row(S['ref'])
            if r.count() == 0:
                r = page.locator('table tbody tr').filter(has_text=S['time']).filter(has_text='Marwan').first
            click(r.get_by_role('button', name='Complete'))
            badge = r.locator('.badge').first.inner_text()
            must(badge == 'Completed', f'badge "{badge}"')
            hold(1.4)
            return 'Checked In → Completed by the desk'
        chk('D7', 'Reception', 'Desk completes the in-person visit', 'Checked In → Completed', d7)

        # ================================================================== E · LABORATORY
        sign_out()
        scene('lab', 'Laboratory', 'Lab desk confirms & checks in · specimen · results · independent review · release')

        def e1():
            sign_in('labdesk@demo.med', 'reception')
            cap(f'Lab front desk: confirm the lab request {S.get("labref", "")} and check the patient in')
            nav('Appointments & requests', '/reception/requests')
            type_in(page.get_by_label('Patient name, patient ID, phone or reference'), S['labref'])
            pause(0.4)
            r = row(S['labref'])
            must(r.count() == 1, 'lab request not in the lab desk queue')
            click(r.get_by_role('button', name='Confirm request')); hold(1.0)
            cap('The patient has not read the lab’s instructions yet — preparation never blocks check-in or lab work')
            with cut():
                page.goto(BASE + f'/reception/requests?view=confirmed&q={S["labref"]}&open={S["labref"]}'); settle(); pause(0.5)
            dp = waitvis(page.get_by_test_id('desk-prep'))
            st = dp.first.get_attribute('data-state') if dp.count() else None
            must(st in ('required', 'partial', 'attention'), f'lab preparation state {st}')
            glide(dp.first); hold(1.5)
            page.keyboard.press('Escape'); pause(0.3)
            nav('Front desk', '/reception')
            page.locator('input[aria-label="Day"]').fill(DESK.isoformat()); pause(0.6)
            r = row(S['labref'])
            if r.count() == 0:
                r = page.locator('table tbody tr').filter(has_text=S['labtime']).filter(has_text='Marwan').first
            click(r.get_by_role('button', name='Check in'))
            must(r.locator('.badge').first.inner_text() == 'Checked In', 'lab visit not checked in')
            hold(1.3)
            return f'confirmed; preparation "{st}" (patient not prepared) — checked in anyway, as required'
        chk('E1', 'Laboratory', 'Lab desk confirms and checks in (preparation never blocks)', 'Lab request confirmed; unprepared patient still checked in', e1)

        sign_out()
        def e2():
            sign_in('lab2@demo.med', 'lab')
            cap('Lab staff: specimens → results pipeline; collect the specimen (barcode required)')
            hold(1.4)
            click(page.get_by_test_id('tile-arrived'), after=False)
            page.wait_for_url('**/lab/bookings?view=arrived**'); settle(); pause(0.5)
            r = row(S['labref'])
            must(r.count() == 1, 'checked-in lab visit not awaiting collection')
            click(r.get_by_role('button', name='Collect specimen'))
            f = page.get_by_test_id('collect-form')
            click(f.get_by_role('button', name='Record collection'))
            must(f.locator('.field-err').count() >= 1, 'collection accepted without barcode')
            hold(0.9)
            glide(f.locator('select')); f.locator('select').select_option(index=1); beat()
            type_in(f.locator('input'), 'ACC-2026-0001')
            click(f.get_by_role('button', name='Record collection'))
            hold(1.2)
            return 'barcode/type required; specimen recorded ACC-2026-0001'
        chk('E2', 'Laboratory', 'Specimen collection', 'Validation; specimen recorded without changing the appointment', e2)

        def e3():
            cap('Enter results and submit for independent review')
            nav('Lab bookings', '/lab/bookings')
            go_collected = page.locator('a[href*="view=collected"], button', has_text=re.compile('Collected|In progress', re.I))
            page.goto(BASE + '/lab/bookings?view=collected'); settle(); pause(0.4)
            r = row(S['labref'])
            click(r.get_by_role('link', name='Enter results'), after=False)
            page.wait_for_url('**/results'); settle(); pause(0.5)
            f = page.get_by_test_id('result-form')
            vals = f.locator('fieldset').first.locator('input')
            type_in(vals.nth(0), 'Hemoglobin'); type_in(vals.nth(1), '13.4')
            type_in(vals.nth(2), 'g/dL'); type_in(vals.nth(3), '13.0 - 17.5')
            hold(0.8)
            click(f.get_by_role('button', name='Save draft'), after=False)
            page.wait_for_url('**/lab/review/**'); settle(); pause(0.5)
            S['rid'] = page.url.split('/lab/review/')[1].split('?')[0]
            click(page.get_by_role('button', name='Submit for review'))
            click(page.get_by_role('dialog').get_by_role('button', name='Submit for review'))
            must(page.get_by_test_id('self-review').count() == 1, 'author not told they cannot review')
            must(page.get_by_role('button', name='Approve review').count() == 0, 'author offered approval')
            hold(1.6)
            shot('E3_submitted_author_cannot_approve')
            return f'{S["rid"]} Under Review; the author cannot approve (four-eyes)'
        chk('E3', 'Laboratory', 'Result entry and submission', 'Draft saved and submitted; the author cannot approve', e3)

        sign_out()
        def e4():
            sign_in('labreview@demo.med', 'lab')
            cap('Different staff member (diagnostic reviewer) approves, then releases to the patient')
            hold(1.0)
            nav('Report queue', '/lab/queue')
            r = row(S['rid'])
            if r.count():
                hold(0.8)
                click(r.get_by_role('link').first, after=False)
            else:
                page.goto(BASE + f'/lab/review/{S["rid"]}')
            page.wait_for_url(f'**/lab/review/{S["rid"]}**'); settle(); pause(0.5)
            click(page.get_by_role('button', name='Approve review'))
            click(page.get_by_role('dialog').get_by_role('button', name='Approve review'))
            hold(1.2)
            click(page.get_by_role('button', name='Release to patient…'))
            click(page.get_by_role('dialog').get_by_role('button', name='Release to patient'))
            pause(0.5)
            must('Released' in main_text(), 'not released')
            hold(1.5)
            shot('E4_released')
            return 'Reviewed by a different person → Released'
        chk('E4', 'Laboratory', 'Independent review and release', 'Second person approves and releases', e4)

        # ================================================================== F · PROVIDER ADMIN
        sign_out()
        scene('provider', 'Provider admin', 'Overview · management pages · branches · visit preparation settings')

        def f1():
            sign_in('padmin@demo.med', 'provider')
            cap('Provider overview: status counts add up to the period total')
            hold(1.6)
            total = page.get_by_test_id('prov-total').inner_text()
            for lab, url in [('Analytics', '/provider/analytics'), ('Appointments', '/provider/appointments'), ('Patients', '/provider/patients'), ('Doctors', '/provider/doctors')]:
                nav(lab, url); hold(1.0)
            return f'total line "{total[:60]}"; analytics, appointments, patients, doctors render'
        chk('F1', 'Provider admin', 'Provider admin pages', 'Overview and management pages render', f1)

        def f2():
            cap('Branches: an in-use branch cannot be deactivated; add a new branch')
            nav('Branches', '/provider/branches')
            first = page.get_by_test_id('branch-card').first
            click(first.get_by_role('button', name='Deactivate…'))
            click(page.get_by_role('dialog').get_by_role('button', name='Deactivate branch'))
            msg = page.get_by_test_id('prov-msg').inner_text()
            must('in use' in msg, f'in-use branch deactivated: {msg[:90]}')
            hold(1.3)
            click(page.get_by_role('button', name='Add branch').first)
            dlg = page.get_by_role('dialog')
            type_in(dlg.get_by_label('Branch name'), 'Heliopolis Demo Branch')
            type_in(dlg.get_by_label('Phone'), '+20 2 2600 0000')
            click(dlg.get_by_role('button', name='Add branch'))
            must(page.get_by_test_id('branch-card').filter(has_text='Heliopolis Demo Branch').count() == 1, 'new branch not listed')
            hold(1.5)
            shot('F2_branch_added')
            return f'refusal: "{msg[:70]}"; new branch listed'
        chk('F2', 'Provider admin', 'Branch management', 'In-use branch protected; new branch added', f2)

        def f4():
            cap('Visit preparation settings: payment policy and steps per visit type (used for future confirmations)')
            nav('Visit preparation', '/provider/preparation')
            form = page.get_by_test_id('prep-settings'); form.wait_for(); hold(1.4)
            pols = [p for p in ('at-facility', 'optional-advance', 'required-advance', 'price-pending', 'none') if page.get_by_test_id(f'prep-pay-{p}').count()]
            first = form.get_attribute('data-visit')
            must('required-advance' not in pols or first == 'Online', 'required advance offered for a non-online visit type')
            online = page.get_by_role('radio', name='Online consultations')
            if online.count():
                click(online); pause(0.5)
                must(page.get_by_test_id('prep-pay-required-advance').is_checked(), 'online consultations do not require the advance payment')
                hold(1.4)
            shot('F4_preparation_settings')
            return f'{first}: policies {pols}; Online: required advance payment selected'
        chk('F4', 'Provider admin', 'Visit preparation settings', 'Per-visit-type payment policy and steps; required advance only for online consultations', f4)

        def f3():
            cap('Boundary: provider admins see report metadata only, never clinical content')
            page.goto(BASE + '/provider/patients/P-1002/reports/REP-AI-801'); settle(); pause(0.5)
            body = main_text()
            hold(1.4)
            must('Metadata only' in body, 'clinical content shown to the provider admin')
            page.goto(BASE + '/admin'); settle(); pause(0.4)
            refused = page.get_by_text('This workspace isn’t available to your account').count() == 1
            hold(0.9)
            must(refused, 'provider admin reached /admin')
            return 'metadata only; /admin refused'
        chk('F3', 'Provider admin', 'Provider admin boundaries', 'Metadata only for reports; platform console refused', f3)

        # ================================================================== G · PLATFORM ADMIN
        sign_out()
        scene('admin', 'Platform admin', 'Providers · users · roles · analytics · audit log')

        def g1():
            cap('Separate platform operator sign-in')
            click(page.get_by_role('link', name='Platform operator sign-in'), after=False)
            page.wait_for_url('**/login?portal=admin'); settle(); pause(0.6)
            hold(0.9)
            # Final phase: the form starts empty (D-2/D-3); the platform demo card fills it, as for every other role.
            click(page.get_by_test_id('platform-demo-account').locator('.demo-acc'))
            click(page.get_by_role('button', name='Sign in', exact=True), after=False)
            page.wait_for_url('**/admin', timeout=10000); settle(); pause(0.5)
            hold(1.5)
            for lab, url in [('Providers', '/admin/providers'), ('Users', '/admin/users'), ('Roles & permissions', '/admin/roles'), ('Analytics', '/admin/analytics'), ('Audit log', '/admin/audit')]:
                nav(lab, url); hold(0.9)
            return 'overview, providers, users, roles, analytics, audit log render'
        chk('G1', 'Platform admin', 'Platform admin pages', 'All console pages render', g1)

        def g2():
            cap('Suspend a user: a reason is required; then reactivate')
            nav('Users', '/admin/users')
            r = row('hana@demo.med')
            click(r.get_by_role('button', name='Suspend…'))
            dlg = page.get_by_role('dialog')
            click(dlg.get_by_role('button', name='Suspend account', exact=True))
            must('Enter a reason' in dlg.locator('.field-err').inner_text(), 'suspension without a reason accepted')
            hold(0.9)
            type_in(dlg.get_by_label('Reason'), 'Credential review (demo)')
            click(dlg.get_by_role('button', name='Suspend account', exact=True))
            r = row('hana@demo.med')
            must(r.get_by_test_id('user-status').inner_text() == 'Suspended', 'not suspended')
            hold(1.4)
            click(r.get_by_role('button', name='Reactivate'))
            click(page.get_by_role('dialog').get_by_role('button', name='Reactivate'))
            must(row('hana@demo.med').get_by_test_id('user-status').inner_text() == 'Active', 'not reactivated')
            hold(1.0)
            return 'reason required → Suspended (reason shown) → Active'
        chk('G2', 'Platform admin', 'User suspension and reactivation', 'Reason required; status changes and is reversible', g2)

        def g3():
            cap('Boundary: the platform admin cannot open patient charts')
            page.goto(BASE + '/doctor/patients/P-1002'); settle(); pause(0.5)
            txt = page.locator('body').inner_text()
            refused = 'isn’t available' in txt or 'can’t open' in txt or '/login' in page.url
            hold(1.3)
            must(refused and 'Hemoglobin' not in txt, 'platform admin opened a chart')
            with cut():
                page.goto(BASE + '/admin/audit'); settle(); pause(0.4)
            cap('Audit log: access decisions are recorded')
            hold(1.4)
            return 'chart route refused; audit log shown'
        chk('G3', 'Platform admin', 'Platform admin cannot read medical records', 'Chart route refused', g3)

        # ================================================================== H · CROSS-ROLE VERIFICATION
        sign_out()
        scene('verify', 'Cross-role verification', 'What the patient sees after the staff actions')

        def h1():
            sign_in('marwan@demo.med', 'patient')
            cap(f'Patient: {S.get("ref", "")} is now Completed, with its full history')
            nav('Appointments', '/patient/appointments')
            click(page.get_by_role('tab', name=re.compile('^Past')))
            card = waitvis(page.locator('.appt-card', has_text=S['time']).filter(has_text='Salma'))
            must(card.count() >= 1, 'completed visit not under Past')
            card2 = page.locator('.appt-card[data-status="Completed"]', has_text=S['otime']).filter(has_text='Salma')
            must(card2.count() >= 1, 'completed online consultation not under Past')
            hold(1.4)
            return f'{S["ref"]} (in-person) {card.first.get_attribute("data-status")}; {S["oref"]} (online) {card2.first.get_attribute("data-status")}'
        chk('H1', 'Cross-role', 'Patient sees both completed visits', 'In-person (desk-completed) and online (doctor-ended) visits are Completed for the patient', h1)

        def h2():
            cap('Patient: released lab result shows the value exactly as entered')
            nav('Reports', '/patient/reports')
            lk = waitvis(page.locator(f'a[href="/patient/reports/{S["rid"]}"]:visible'), 8000)
            must(lk.count() >= 1, 'released lab report not listed')
            click(lk, after=False)
            page.wait_for_url(f'**/patient/reports/{S["rid"]}'); settle(); pause(0.5)
            must('13.4' in page.locator('body').inner_text(), 'value not shown as entered')
            hold(1.6)
            shot('H2_patient_sees_released_result')
            return f'{S["rid"]} visible with 13.4 g/dL'
        chk('H2', 'Cross-role', 'Patient sees the released lab result', 'Released result visible to the right patient', h2)

        def h3():
            cap('Patient: the doctor’s released note is in the record')
            nav('Medical record', '/patient/record')
            click(page.get_by_role('tab', name='Clinical Notes', exact=True))
            must('Itchy rash' in main_text() or 'contact dermatitis' in main_text().lower(), 'released note not visible')
            hold(1.3)
            return 'released note visible'
        chk('H3', 'Cross-role', 'Patient sees the released doctor note', 'Note visible after release', h3)

        def h4():
            cap(f'Patient: the front-desk request {S.get("esc", "")} shows Resolved')
            nav('AI assistant', '/patient/assistant')
            r = waitvis(page.locator('[data-testid="my-esc-row"]', has_text=S.get('esc', 'ESC'))).first
            must(r.count() == 1 and 'Resolved' in r.inner_text(), 'escalation not Resolved for the patient')
            r.scroll_into_view_if_needed(); hold(1.5)
            return 'Resolved'
        chk('H4', 'Cross-role', 'Patient sees the resolved escalation', 'Status updates for the patient', h4)

        rec.stop()

        # ================================================================== I · PHONE + ARABIC (second window)
        mctx = browser.new_context(viewport={'width': 375, 'height': 667}, device_scale_factor=1.25, is_mobile=True, has_touch=True, locale='ar-EG')
        mctx.add_init_script(CURSOR_JS)
        mp = mctx.new_page()
        mrec = Recorder(mctx, mp, 'phone')
        mrec.start()
        scene('phone', 'Phone · Arabic', 'Same product on a 375 px phone, right-to-left')
        def i1():
            mp.goto(BASE + '/'); mp.wait_for_load_state('networkidle'); mp.wait_for_timeout(int(700 * PACE))
            mp.locator('.hx-lang').first.tap(); mp.wait_for_timeout(int(700 * PACE))
            must(mp.evaluate('document.documentElement.dir') == 'rtl', 'phone homepage not RTL')
            cap('Arabic homepage on a phone')
            hold(1.5, mp)
            for _ in range(8):
                mp.mouse.wheel(0, 180); mp.wait_for_timeout(int(90 * PACE))
            hold(0.8, mp)
            mp.goto(BASE + '/login'); mp.wait_for_load_state('networkidle'); mp.wait_for_timeout(int(500 * PACE))
            dis = mp.locator('details.disclosure summary')
            if dis.count():
                dis.first.tap(); mp.wait_for_timeout(int(400 * PACE))
            mp.locator('.demo-acc', has_text='marwan@demo.med').first.tap(); mp.wait_for_timeout(int(400 * PACE))
            mp.locator('form button[type=submit]').first.tap()
            mp.wait_for_url('**/patient', timeout=15000); mp.wait_for_load_state('networkidle'); mp.wait_for_timeout(int(600 * PACE))
            cap('Patient home in Arabic with the central Ask tab')
            hold(1.4, mp)
            tabs = mp.locator('.tabbar a, .tabbar button')
            must(tabs.count() == 5, f'{tabs.count()} tabs')
            tabs.nth(2).tap(); mp.wait_for_url('**/patient/assistant'); mp.wait_for_timeout(int(700 * PACE))
            cap('Assistant on the phone: composer above the tab bar')
            inp = mp.locator('.asst-input')
            inp.tap(); inp.press_sequentially('متى موعدي القادم؟', delay=int(60 * PACE)); mp.keyboard.press('Enter')
            mp.wait_for_function("() => document.querySelectorAll('[data-testid=msg-ai]').length > 1", timeout=12000)
            mp.wait_for_timeout(int(500 * PACE)); inp.blur()
            hold(1.8, mp)
            ov = mp.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth')
            must(ov <= 1, f'horizontal overflow {ov}px')
            shot('I1_phone_ar_assistant', mp)
            return f'RTL homepage, Arabic patient home, 5-tab bar, Arabic assistant reply, overflow {ov}px'
        chk('I1', 'Phone / Arabic', 'Phone layout in Arabic', 'RTL, central Ask tab, assistant usable, no horizontal overflow', i1)
        mrec.stop()
        mctx.close()

        # ------------------------------------------------------------------ save logs
        ev('end')
        json.dump({'base': BASE, 'started': T0, 'desk_day': DESK.isoformat(), 'values': S, 'events': EV}, open(os.path.join(OUT, 'events.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        json.dump(sorted(FRAME_INDEX), open(os.path.join(OUT, 'frames.json'), 'w'))
        json.dump(RESULTS, open(os.path.join(OUT, 'results.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        # Editing plan for make_video.py: 10 scenes; budgets + 10 title cards + intro + summary stay under 5 minutes.
        json.dump({
            'budget': {'public': 26, 'patient': 46, 'reception': 26, 'prepare': 44, 'doctor': 33, 'lab': 32, 'provider': 21, 'admin': 17, 'verify': 11, 'phone': 9},
            'version': 'session-stability patch (frozen 2026-12-25 20:13 UTC)',
            'intro_title': 'MedMind — product walkthrough',
            'intro_sub': 'Frozen frontend after the session-stability patch, on localhost · six roles and the public website',
            'intro_small': 'Sample data only · assistant, video visits, payments and notifications are simulated · no backend connected',
            'summary_lines': ['Request → desk confirms → patient prepares → check-in → doctor note → desk completes → patient sees it',
                              'Online visit: advance payment declined → retried (simulation) → ready → consent → doctor ends it',
                              'Lab: desk check-in (preparation never blocks) → specimen → four-eyes review → release',
                              'Wrong password refused · demo controls stay open (D-1) · role boundaries refused',
                              'English and Arabic (RTL), desktop and a 375-px phone',
                              'Two tabs: signing out in one signs out the other (session patch; tested, not shown)'],
            'details': 'artifacts/final-acceptance-testing/session-patch/FINAL_ACCEPTANCE_TEST_REPORT.md',
            'fail_notes': {}
        }, open(os.path.join(OUT, 'video_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        p_ = sum(r['status'] == 'PASS' for r in RESULTS)
        print(f'\n=== {p_} passed, {len(RESULTS) - p_} failed of {len(RESULTS)} · {len(FRAME_INDEX)} frames · {round(time.time() - T0)} s', flush=True)

        if not REHEARSE:
            # Leave the website open for the user to inspect (MM_INSPECT, e.g. the live dev server; default MM_BASE).
            page.goto(os.environ.get('MM_INSPECT', BASE).rstrip('/') + '/'); settle()
            print('Browser left open for inspection. Close the window to end this process.', flush=True)
            try:
                while not page.is_closed():
                    page.wait_for_timeout(2000)
            except Exception:
                pass
        browser.close()


if __name__ == '__main__':
    try:
        main()
    except Exception:
        traceback.print_exc()
        json.dump(RESULTS, open(os.path.join(OUT, 'results.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        json.dump({'events': EV}, open(os.path.join(OUT, 'events.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        json.dump(sorted(FRAME_INDEX), open(os.path.join(OUT, 'frames.json'), 'w'))
        sys.exit(1)
