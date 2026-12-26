import json, sys
from playwright.sync_api import sync_playwright
BASE = sys.argv[1]
KEY = 'medmind-demo-v5'
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page()
    pg.goto(BASE + '/login'); pg.wait_for_load_state('networkidle'); pg.wait_for_timeout(400)
    # same identity override as the 2B-Final B2 fixture (role kept, email/staffId/org replaced)
    pg.evaluate("""k => { const s = JSON.parse(localStorage.getItem(k) || '{}');
      s.user = { id:'U-2', name:'Other doctor', email:'other-doc@demo.med', role:'doctor', roleKey:'doctor', staffId:'d4', orgId:'pr8', providerId:'pr8' };
      s.token = 'probe'; localStorage.setItem(k, JSON.stringify(s)); }""", KEY)
    for path in ['/doctor/ai-reports/REP-AI-801', '/doctor/patients/P-1002']:
        pg.goto(BASE + path); pg.wait_for_load_state('networkidle'); pg.wait_for_timeout(600)
        st = pg.evaluate("k => JSON.parse(localStorage.getItem(k) || '{}').user", KEY)
        print(path, '->', pg.url.replace(BASE, ''), '| main:', pg.locator('main').count(), '| stored user:', st and st.get('email'))
        print('   h1:', (pg.locator('h1').first.inner_text() if pg.locator('h1').count() else '-')[:80])
    b.close()
