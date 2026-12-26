"""Reproduce the cross-tab session defect in a real browser (two tabs of one browser profile).

Read-only inspection: the probe READS localStorage to show what the app wrote; it never writes storage and never
calls application code. Every action goes through the visible interface. The demo password is read from the
sample data at run time and never printed.

  S1  logout resurrection: tabs 1+2 signed in -> tab 1 signs out -> tab 2 changes its language (an unrelated,
      persisted action) -> is the signed-out session written back? does tab 1 open /patient signed in after reload?
  S2  newer session overwritten: tabs 1+2 guests -> tab 2 signs in (remember me on) -> tab 1 changes its language
      on the sign-in page -> is tab 2's session erased? does tab 2 lose its session on reload?
  S3  stale records: tabs 1+2 signed in -> tab 1 sends an assistant message -> tab 2 changes its language ->
      is tab 1's conversation still stored?

Usage: python -I repro_cross_tab.py <base_url> <out.json>
"""
import json, os, re, sys
from playwright.sync_api import sync_playwright
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
BASE, OUT = sys.argv[1].rstrip('/'), sys.argv[2]
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..', '..', 'frontend', 'medmind-frontend-v4', 'medmind-frontend', 'src'))
PW = re.search(r"password:\s*'([^']+)'", open(os.path.join(SRC, 'data', 'mockAdmin.js'), encoding='utf-8').read()).group(1)
KEY = 'medmind-demo-v5'
R = {}

def settle(pg, ms=400):
    try: pg.wait_for_load_state('networkidle', timeout=5000)
    except Exception: pass
    pg.wait_for_timeout(ms)

def stored_user(pg):
    return pg.evaluate("k => { const s = JSON.parse(localStorage.getItem(k) || 'null'); return s && s.user ? s.user.email : null }", KEY)

def stored_conv_count(pg):
    return pg.evaluate("k => { const s = JSON.parse(localStorage.getItem(k) || 'null'); const c = (s && s.conversations) || {}; return Object.values(c).reduce((n, list) => n + (Array.isArray(list) ? list.length : 0), 0) }", KEY)

def login(pg, email='marwan@demo.med', remember=True):
    pg.goto(BASE + '/login'); settle(pg)
    pg.fill('input[type=email]', email)
    pg.fill('input[autocomplete="current-password"]', PW)
    rm = pg.get_by_label('Remember me on this browser')
    if rm.count() and rm.is_checked() != remember: rm.click()
    pg.click('button[type=submit]'); pg.wait_for_url('**/patient', timeout=10000); settle(pg)

def who(pg):
    loc = pg.locator('.sb-user')
    return loc.first.inner_text().replace('\n', ' / ') if loc.count() and loc.first.is_visible() else None

def menu_lang(pg):
    pg.locator('.sb-user').first.click(); pg.wait_for_timeout(200)
    pg.get_by_role('menu').get_by_role('button', name=re.compile('العربية|English')).click(); settle(pg)

def sign_out(pg):
    pg.locator('.sb-user').first.click(); pg.wait_for_timeout(200)
    pg.get_by_role('menu').get_by_role('button', name=re.compile('Sign out|تسجيل الخروج')).click(); pg.wait_for_url('**/login', timeout=8000); settle(pg)

with sync_playwright() as p:
    br = p.chromium.launch()
    # ---------------- S1
    ctx = br.new_context(viewport={'width': 1280, 'height': 800}); t1 = ctx.new_page()
    login(t1)
    t2 = ctx.new_page(); t2.goto(BASE + '/patient'); settle(t2)
    s1 = {'tab2_signed_in_at_start': who(t2)}
    sign_out(t1)
    s1['stored_after_tab1_signout'] = stored_user(t1)
    s1['tab2_after_tab1_signout_(no_reload)'] = {'url': t2.url.replace(BASE, ''), 'who': who(t2)}
    if who(t2):
        menu_lang(t2)
        s1['tab2_action'] = 'changed language from the account menu'
    s1['stored_after_tab2_action'] = stored_user(t1)
    t1.goto(BASE + '/patient'); settle(t1)
    s1['tab1_opens_/patient_after_reload'] = {'url': t1.url.replace(BASE, ''), 'who': who(t1)}
    s1['DEFECT'] = s1['stored_after_tab2_action'] is not None or '/login' not in t1.url
    R['S1_logout_resurrection'] = s1; ctx.close()
    # ---------------- S2
    ctx = br.new_context(viewport={'width': 1280, 'height': 800}); t1 = ctx.new_page(); t1.goto(BASE + '/login'); settle(t1)
    t2 = ctx.new_page(); login(t2)
    s2 = {'stored_after_tab2_signin': stored_user(t2)}
    t1.get_by_role('button', name='العربية').first.click(); settle(t1)
    s2['tab1_action'] = 'guest tab switched the sign-in page to Arabic'
    s2['stored_after_tab1_action'] = stored_user(t2)
    t2.reload(); settle(t2)
    s2['tab2_after_reload'] = {'url': t2.url.replace(BASE, ''), 'who': who(t2)}
    s2['DEFECT'] = s2['stored_after_tab1_action'] is None or '/login' in t2.url
    R['S2_newer_session_overwritten'] = s2; ctx.close()
    # ---------------- S3
    ctx = br.new_context(viewport={'width': 1280, 'height': 800}); t1 = ctx.new_page(); login(t1)
    t2 = ctx.new_page(); t2.goto(BASE + '/patient'); settle(t2)
    before = stored_conv_count(t1)
    t1.goto(BASE + '/patient/assistant'); settle(t1)
    box = t1.locator('input[aria-label="Message the demo assistant"]')
    n0 = t1.get_by_test_id('msg-ai').count()
    box.fill('When is my next appointment?'); box.press('Enter')
    t1.wait_for_function("n => document.querySelectorAll('[data-testid=msg-ai]').length > n", arg=n0, timeout=12000); t1.wait_for_timeout(600)
    s3 = {'stored_conversation_messages_before': before, 'after_tab1_message': stored_conv_count(t1)}
    menu_lang(t2)
    s3['after_tab2_unrelated_action'] = stored_conv_count(t1)
    s3['DEFECT'] = s3['after_tab2_unrelated_action'] < s3['after_tab1_message']
    R['S3_stale_records_overwritten'] = s3; ctx.close()
    br.close()
json.dump(R, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(json.dumps(R, ensure_ascii=False, indent=1))
