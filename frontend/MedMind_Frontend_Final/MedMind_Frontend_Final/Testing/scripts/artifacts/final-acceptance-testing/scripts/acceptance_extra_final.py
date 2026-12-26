"""MedMind — supplementary acceptance checks (not in the 5-minute video). FINAL-PHASE COPY.

Copy of acceptance_extra.py (kept unchanged as the Phase 4 evidence). The only change: the platform sign-in
form no longer starts pre-filled with the operator account (D-2/D-3 fix), so X7, X8 and the platform-admin part
of X12-X15 first click the operator demo account card, which fills the same values the old form had.

Same rules as walkthrough.py: user-interface only (demo account cards, typed URLs as a user would
type them, clicks, typing). No localStorage writes, no application-module calls, no passwords in
this file. Runs headless with fresh browser contexts (fresh sample data per context).

Usage: python -I extra.py <out_dir>      MM_BASE default http://localhost:5175
"""
import datetime, json, os, re, sys, time
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

OUT = os.path.abspath(sys.argv[1]); os.makedirs(OUT, exist_ok=True)
BASE = os.environ.get('MM_BASE', 'http://localhost:5175').rstrip('/')
RES = []
DENY = 'This workspace isn’t available to your account'

def must(c, m):
    if not c:
        raise AssertionError(m)

def chk(cid, area, name, expected, fn):
    try:
        a = fn()
        RES.append(dict(id=cid, area=area, name=name, expected=expected, actual=str(a or 'as expected'), status='PASS')); print('PASS', cid, name, flush=True)
    except Exception as e:
        RES.append(dict(id=cid, area=area, name=name, expected=expected, actual=str(e).split('\n')[0][:400], status='FAIL')); print('FAIL', cid, name, str(e).split('\n')[0][:200], flush=True)

with sync_playwright() as p:
    br = p.chromium.launch(headless=True)

    def fresh(w=1280, h=720, mobile=False):
        c = br.new_context(viewport={'width': w, 'height': h}, device_scale_factor=1, is_mobile=mobile, has_touch=mobile)
        return c, c.new_page()

    def settle(pg, ms=4000):
        try: pg.wait_for_load_state('networkidle', timeout=ms)
        except Exception: pass

    def go(pg, path):
        pg.goto(BASE + path); settle(pg); pg.wait_for_timeout(300)

    def login(pg, email, home, lang=None):
        go(pg, '/login')
        if lang == 'ar':
            b = pg.get_by_role('button', name='العربية')
            if b.count(): b.first.click(); pg.wait_for_timeout(300)
        d = pg.locator('details.disclosure')
        if d.count() and not d.first.evaluate('e => e.open'):
            d.first.locator('summary').click(); pg.wait_for_timeout(200)
        pg.locator('.demo-acc', has_text=email).first.click()
        pg.locator('form button[type=submit]').first.click()
        pg.wait_for_url(f'**/{home}', timeout=15000); settle(pg)
        # Let the app save the new session before typing another URL: navigating within a few ms of sign-in can
        # reload the previous (default) session — an automation-speed race noted in the report, not a user path.
        pg.wait_for_timeout(900)
        must(pg.get_by_text(DENY).count() == 0, f'sign-in as {email} did not open the {home} workspace')
        chip = pg.locator('.sb-user:visible')
        if chip.count() and home != 'patient':
            must(not chip.first.inner_text().strip().endswith('Patient'), f'still the default patient session after signing in as {email}')

    def overflow(pg):
        return pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth')

    def crashed(pg):
        return pg.locator('[data-testid="error-boundary"]').count() > 0

    # ---------------------------------------------------------------- authentication
    def x1():
        c, pg = fresh(); go(pg, '/login')
        pg.locator('form input[type=email]').first.fill('marwan@demo.med')
        pg.locator('form input[type=password]').first.fill('not-the-password')
        pg.get_by_role('button', name='Sign in', exact=True).click(); pg.wait_for_timeout(1200)
        txt = pg.locator('body').inner_text()
        must('/login' in pg.url, f'signed in with a wrong password and reached {pg.url.replace(BASE, "")} — the demo sign-in only checks that a known e-mail has a password of 6+ characters')
        err = pg.locator('.notice.err, [role=alert]').all_inner_texts()
        must(err, 'no error message')
        c.close(); return f'refused with: {err[0][:90]}'
    chk('X1', 'Authentication', 'Wrong password is refused', 'Error shown; stays on sign-in', x1)

    def x2():
        c, pg = fresh(); out = {}
        for path in ['/patient', '/doctor', '/reception', '/lab', '/provider', '/admin', '/patient/reports/R-1']:
            go(pg, path); out[path] = pg.url.replace(BASE, '')
            if '/login' not in pg.url:
                who = pg.locator('.sb-user').first.inner_text().replace('\n', ' / ') if pg.locator('.sb-user').count() else ''
                deny = pg.get_by_text(DENY).count() > 0
                raise AssertionError(f'a new visitor who never signed in opened {path}' + (f' as "{who}"' if who else '')
                                     + (' (403 page says "signed in as Patient")' if deny else '')
                                     + ' — the seed state starts signed in as the demo patient (DemoContext.jsx: user: DEMO_ACCOUNTS[0])')
        c.close(); return out
    chk('X2', 'Permissions', 'Guests are sent to sign-in for every portal', 'All protected routes redirect to /login', x2)

    def x3():
        c, pg = fresh(); login(pg, 'marwan@demo.med', 'patient'); out = {}
        for path in ['/doctor', '/reception', '/lab', '/provider', '/admin']:
            go(pg, path); out[path] = 'refused' if pg.get_by_text(DENY).count() else pg.url
            must(out[path] == 'refused', f'patient reached {path}')
        c.close(); return out
    chk('X3', 'Permissions', 'Patient cannot open staff portals', 'Every staff portal refused', x3)

    def x4():
        c, pg = fresh(); out = {}
        login(pg, 'lab2@demo.med', 'lab')
        go(pg, '/lab/bookings?view=pending')
        out['lab staff confirm buttons'] = pg.get_by_role('button', name=re.compile('Confirm')).count()
        must(out['lab staff confirm buttons'] == 0, 'lab staff can confirm bookings')
        for rid in ['R-3', 'REP-AI-801']:
            go(pg, f'/lab/review/{rid}')
            out[rid] = 'refused' if 'Report not available' in pg.locator('main').inner_text() else 'OPENED'
            must(out[rid] == 'refused', f'lab staff opened {rid}')
        for path in ['/doctor', '/reception', '/provider', '/admin']:
            go(pg, path); must(pg.get_by_text(DENY).count() == 1, f'lab staff reached {path}')
        c.close(); return out
    chk('X4', 'Permissions', 'Lab staff scope', 'No booking confirmation; other labs’ and AI reports refused; other portals refused', x4)

    def x5():
        c, pg = fresh(); out = {}
        login(pg, 'rec1@demo.med', 'reception')
        go(pg, '/doctor/patients/P-1002'); out['reception→chart'] = 'refused' if pg.get_by_text(DENY).count() else 'OPENED'
        must(out['reception→chart'] == 'refused', 'reception opened a chart')
        # The fresh sample data has no pending requests, so open Details from the appointments list (view: All)
        go(pg, '/reception/requests')
        if pg.get_by_role('button', name='Details', exact=True).count() == 0:
            go(pg, '/reception')
            for role in ('tab', 'radio', 'button'):
                v = pg.get_by_role(role, name=re.compile(r'^All(\s|$|\()'))
                if v.count(): v.first.click(); pg.wait_for_timeout(400); break
            else:
                sel = pg.locator('select').filter(has=pg.locator('option[value="all"]'))
                if sel.count(): sel.first.select_option('all'); pg.wait_for_timeout(400)
        out['details opened from'] = pg.url.replace(BASE, '')
        pg.get_by_role('button', name='Details', exact=True).first.click(timeout=8000); pg.wait_for_timeout(300)
        d = pg.get_by_test_id('desk-details').inner_text()
        out['desk details clinical helper'] = 'clinician only' in d
        must('clinician only' in d, 'desk details lack the clinical-privacy helper')
        c.close(); return out
    chk('X5', 'Permissions', 'Front desk sees no clinical record', 'Chart route refused; request details are administrative only', x5)

    def x6():
        c, pg = fresh(); out = {}
        login(pg, 'padmin@demo.med', 'provider')
        for path in ['/doctor/patients/P-1002', '/admin', '/reception']:
            go(pg, path); out[path] = 'refused' if pg.get_by_text(DENY).count() else 'OPENED'
            must(out[path] == 'refused', f'provider admin reached {path}')
        c.close(); return out
    chk('X6', 'Permissions', 'Provider admin cannot open charts or other portals', 'Refused', x6)

    def x7():
        c, pg = fresh(); out = {}
        go(pg, '/login'); pg.get_by_role('link', name='Platform operator sign-in').click()
        pg.wait_for_url('**/login?portal=admin'); settle(pg); pg.wait_for_timeout(500)
        # Final phase: the platform form now starts empty (D-2/D-3), so pick the operator demo card first, as a user would.
        pg.locator('[data-testid="platform-demo-account"] .demo-acc').first.click(); pg.wait_for_timeout(300)
        pg.get_by_role('button', name='Sign in', exact=True).click(); pg.wait_for_url('**/admin', timeout=10000); settle(pg); pg.wait_for_timeout(900)
        must('Platform' in pg.locator('.sb-user').first.inner_text(), 'not signed in as the platform admin')
        for path in ['/doctor/patients/P-1002', '/patient/reports/R-1', '/lab/review/LR-101', '/provider']:
            go(pg, path)
            body = pg.locator('body').inner_text()
            out[path] = 'refused' if (DENY in body or 'isn’t available' in body or '/login' in pg.url) else 'OPENED'
            must(out[path] == 'refused', f'platform admin reached {path}')
        c.close(); return out
    chk('X7', 'Permissions', 'Platform admin cannot open medical records', 'Charts, reports and results refused', x7)

    def x8():
        c, pg = fresh(); out = {}
        go(pg, '/login')
        pg.locator('details.disclosure summary').first.click() if not pg.locator('details.disclosure').first.evaluate('e => e.open') else None
        pg.locator('.demo-acc', has_text='marwan@demo.med').first.click()
        pg.get_by_role('link', name='Platform operator sign-in').click(); settle(pg)
        # Final phase: the platform form now starts empty (D-2/D-3), so pick the operator demo card first, as a user would.
        pg.locator('[data-testid="platform-demo-account"] .demo-acc').first.click(); pg.wait_for_timeout(300)
        em = pg.locator('input[type=email]').first
        em.fill('marwan@demo.med')
        pw = pg.locator('input[type=password]').first
        # the platform form starts pre-filled for the operator; a patient e-mail with that form must be refused
        pg.get_by_role('button', name='Sign in', exact=True).click(); pg.wait_for_timeout(900)
        body = pg.locator('body').inner_text()
        must('/admin' not in pg.url.replace('portal=admin', ''), 'patient account opened the platform console')
        c.close(); return 'refused: ' + ('can’t open the platform console' if 'platform console' in body else body[:80])
    chk('X8', 'Permissions', 'Non-operator accounts cannot use the platform console sign-in', 'Refused', x8)

    # ---------------------------------------------------------------- patient lifecycle not shown in the video
    def x9():
        c, pg = fresh(); out = {}
        login(pg, 'marwan@demo.med', 'patient')
        go(pg, '/patient/appointments')
        card = pg.locator('.appt-card[data-status="Confirmed"]').filter(has=pg.get_by_role('button', name='Reschedule…')).first
        must(card.count() == 1, 'no confirmed visit to reschedule')
        old = re.search(r'\b(\d{2}:\d{2})\b', card.inner_text()).group(1)
        card.get_by_role('button', name='Reschedule…').click()
        dlg = pg.get_by_role('dialog'); dlg.locator('.tp').wait_for()
        other = dlg.locator('.tp-slots button:not([disabled])').filter(has_not_text=old).first
        nt = other.inner_text().strip(); other.click()
        dlg.get_by_role('button', name='Request this time').click(); pg.wait_for_timeout(600)
        body = pg.locator('main').inner_text()
        must('New time requested' in body and 'tab=requests' in pg.url, 'no reschedule feedback')
        out['reschedule'] = f'{old} → {nt}, back to Pending (Requests)'
        w = pg.locator('.appt-card', has_text=nt).get_by_role('button', name='Withdraw…').first
        w.click(); dlg = pg.get_by_role('dialog')
        dlg.get_by_role('button', name='Withdraw request').click()
        must(dlg.locator('.field-err').count() >= 1, 'withdraw without reason accepted')
        dlg.locator('select').select_option(index=1); dlg.get_by_role('button', name='Withdraw request').click(); pg.wait_for_timeout(500)
        must('Request withdrawn' in pg.locator('main').inner_text(), 'no withdraw feedback')
        pg.get_by_role('tab', name=re.compile('^Cancelled')).click(); pg.wait_for_timeout(300)
        must(pg.locator('.appt-card', has_text=nt).count() >= 1, 'not under Cancelled')
        out['withdraw'] = 'reason required; listed under Cancelled'
        c.close(); return out
    chk('X9', 'Patient', 'Reschedule and withdraw (completed)', 'Reschedule returns to Pending; withdrawal needs a reason and moves to Cancelled', x9)

    def x10():
        c, pg = fresh(); go(pg, '/')
        links = pg.locator('footer.app-footer a')
        hrefs = sorted({links.nth(i).get_attribute('href') for i in range(links.count()) if links.nth(i).get_attribute('href')})
        out = {}
        for h in hrefs:
            if h.startswith('http') or h.startswith('mailto:') or h.startswith('tel:'):
                out[h] = 'external / contact link (not followed)'; continue
            if h.startswith('#'):
                out[h] = 'anchor'; continue
            go(pg, h)
            out[h] = 'error boundary' if crashed(pg) else pg.url.replace(BASE, '')
            must(not crashed(pg), f'{h} crashed')
            go(pg, '/')
        c.close(); return out
    chk('X10', 'Public', 'Footer and contact links', 'Every internal footer link opens a page (or sign-in for protected pages)', x10)

    def x11():
        c, pg = fresh(); go(pg, '/')
        for _ in range(40):
            pg.keyboard.press('Tab')
            if pg.evaluate("document.activeElement && document.activeElement.placeholder === 'Specialty, doctor, test or lab'"):
                break
        must(pg.evaluate("document.activeElement.placeholder") == 'Specialty, doctor, test or lab', 'search not reachable by keyboard')
        pg.keyboard.type('Pediatrics'); pg.keyboard.press('Enter'); pg.wait_for_timeout(500)
        must(pg.get_by_test_id('home-results').count() == 1, 'Enter did not search')
        ring = pg.evaluate("getComputedStyle(document.activeElement).outlineStyle + ' ' + getComputedStyle(document.activeElement).boxShadow")
        c.close(); return 'search reachable by Tab, Enter submits'
    chk('X11', 'Accessibility', 'Keyboard search on the homepage', 'Search field reachable with Tab; Enter searches', x11)

    # ---------------------------------------------------------------- Arabic + mobile layouts on every portal
    SCREENS = [('marwan@demo.med', 'patient', ['/patient', '/patient/book?doctor=d1', '/patient/appointments', '/patient/assistant', '/patient/teleconsult', '/patient/reports']),
               ('rec1@demo.med', 'reception', ['/reception', '/reception/requests', '/reception/escalations']),
               ('salma@demo.med', 'doctor', ['/doctor', '/doctor/schedule', '/doctor/ai-reports']),
               ('lab2@demo.med', 'lab', ['/lab', '/lab/bookings', '/lab/queue']),
               ('padmin@demo.med', 'provider', ['/provider', '/provider/analytics', '/provider/branches'])]
    def layouts(lang, w, h, mobile):
        out, bad = {}, []
        for email, home, paths in SCREENS:
            c, pg = fresh(w, h, mobile); login(pg, email, home, lang)
            for path in paths:
                go(pg, path)
                o = overflow(pg); d = pg.evaluate('document.documentElement.dir')
                ok = (o <= 1) and (d == ('rtl' if lang == 'ar' else 'ltr')) and not crashed(pg)
                out[path] = f'dir={d} overflow={o}'
                if not ok: bad.append(f'{path} {out[path]}')
                pg.screenshot(path=os.path.join(OUT, f'{lang}_{w}_{path.strip("/").replace("/", "_").replace("?", "_").replace("=", "-")}.png'))
            c.close()
        # platform admin
        c, pg = fresh(w, h, mobile); go(pg, '/login')
        if lang == 'ar':
            b = pg.get_by_role('button', name='العربية')
            if b.count(): b.first.click(); pg.wait_for_timeout(200)
        pg.get_by_role('link', name=re.compile('Platform operator sign-in|دخول مشغلي المنصة')).click(); settle(pg)
        # Final phase: the platform form now starts empty (D-2/D-3), so pick the operator demo card first, as a user would.
        pg.locator('[data-testid="platform-demo-account"] .demo-acc').first.click(); pg.wait_for_timeout(300)
        pg.locator('form button[type=submit]').first.click(); pg.wait_for_url('**/admin', timeout=10000); settle(pg)
        for path in ['/admin', '/admin/users', '/admin/audit']:
            go(pg, path); o = overflow(pg); d = pg.evaluate('document.documentElement.dir')
            out[path] = f'dir={d} overflow={o}'
            if o > 1 or d != ('rtl' if lang == 'ar' else 'ltr') or crashed(pg): bad.append(f'{path} {out[path]}')
            pg.screenshot(path=os.path.join(OUT, f'{lang}_{w}_{path.strip("/").replace("/", "_")}.png'))
        c.close()
        must(not bad, '; '.join(bad))
        return f'{len(out)} screens OK'
    chk('X12', 'Arabic / responsive', 'Arabic desktop (1280 px): all portals', 'RTL, no horizontal overflow, no crash', lambda: layouts('ar', 1280, 720, False))
    chk('X13', 'Arabic / responsive', 'Arabic phone (375 px): all portals', 'RTL, no horizontal overflow, no crash', lambda: layouts('ar', 375, 667, True))
    chk('X14', 'Arabic / responsive', 'English phone (375 px): all portals', 'LTR, no horizontal overflow, no crash', lambda: layouts('en', 375, 667, True))
    chk('X15', 'Arabic / responsive', 'English tablet (768 px): all portals', 'LTR, no horizontal overflow, no crash', lambda: layouts('en', 768, 1024, True))

    def x16():
        c, pg = fresh(375, 667, True); login(pg, 'marwan@demo.med', 'patient')
        go(pg, '/patient/book?doctor=d1')
        pg.get_by_role('button', name=re.compile('Continue to next step', re.I)).click()
        tp = pg.locator('.tp'); tp.wait_for()
        tp.locator('.tp-slots button:not([disabled])').first.click(); pg.wait_for_timeout(300)
        bar = pg.locator('.tp-bar').bounding_box(); tab = pg.locator('.tabbar').bounding_box()
        btn = pg.locator('.tp-bar').get_by_role('button').bounding_box()
        must(bar and tab and bar['y'] + bar['height'] <= tab['y'] + 1, f'booking bar {bar} overlaps tab bar {tab}')
        must(btn['y'] + btn['height'] <= 667, 'Continue button below the viewport')
        hit = pg.evaluate(f"(() => {{ const e = document.elementFromPoint({btn['x'] + btn['width'] / 2}, {btn['y'] + btn['height'] / 2}); return !!e.closest('.tp-bar'); }})()")
        must(hit, 'Continue button covered by another element')
        pg.screenshot(path=os.path.join(OUT, 'en_375_booking_sticky_bar.png'))
        c.close(); return f'bar bottom {round(bar["y"] + bar["height"])} ≤ tab bar top {round(tab["y"])}; Continue clickable'
    chk('X16', 'Arabic / responsive', 'Phone booking bar sits above the tab bar (live viewport)', 'Continue visible and clickable, not covered', x16)

    # ---------------------------------------------------------------- session stability patch (added 2026-12-25)
    def x17():
        # Two tabs of one browser profile (one context): sign in once with "Remember me", open a second tab,
        # sign out in the first, then make an ordinary saved change (the language) in the second tab.
        c = br.new_context(viewport={'width': 1280, 'height': 800}); t1 = c.new_page(); t2 = c.new_page()
        go(t1, '/login')
        d = t1.locator('details.disclosure')
        if d.count() and not d.first.evaluate('e => e.open'):
            d.first.locator('summary').click(); t1.wait_for_timeout(200)
        t1.locator('.demo-acc', has_text='marwan@demo.med').first.click()
        rm = t1.get_by_label('Remember me on this browser')
        if rm.count() and not rm.is_checked(): rm.click()
        t1.locator('form button[type=submit]').first.click(); t1.wait_for_url('**/patient', timeout=15000); settle(t1)
        go(t2, '/patient')
        must('/patient' in t2.url and t2.locator('.sb-user:visible').count(), f'second tab not signed in: {t2.url.replace(BASE, "")}')
        t1.locator('.sb-user').first.click(); t1.wait_for_timeout(150)
        t1.get_by_role('menu').get_by_role('button', name='Sign out').click(); t1.wait_for_url('**/login', timeout=8000)
        t2.wait_for_url('**/login*', timeout=6000)          # the open tab follows by itself (no reload)
        t2.screenshot(path=os.path.join(OUT, 'two_tabs_tab2_after_sign_out_in_tab1.png'))
        t2.get_by_role('button', name='العربية').first.click(); t2.wait_for_timeout(500)
        t2.get_by_role('button', name='English').first.click(); t2.wait_for_timeout(500)
        go(t1, '/patient'); go(t2, '/patient/appointments')
        must('/login' in t1.url and '/login' in t2.url, f'session came back: tab1 {t1.url.replace(BASE, "")}, tab2 {t2.url.replace(BASE, "")}')
        c.close(); return 'tab 2 moved to sign-in when tab 1 signed out; after a saved change in tab 2 both tabs still go to sign-in'
    chk('X17', 'Session', 'Two tabs: signing out in one signs out the other; a later change cannot restore the session',
        'Tab 2 goes to sign-in by itself; protected pages stay closed in both tabs', x17)

    br.close()

json.dump(RES, open(os.path.join(OUT, 'extra_results.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(f"=== {sum(r['status'] == 'PASS' for r in RES)} passed, {sum(r['status'] != 'PASS' for r in RES)} failed of {len(RES)}")
