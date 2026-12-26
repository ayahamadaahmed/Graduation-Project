"""Arabic interface sweep: lists visible text and accessible names that still contain English words in Arabic mode.

Signs in through the real form for each role, switches to Arabic with the on-screen language control, visits the
role's routes and collects text nodes / aria-labels / placeholders / titles with Latin words. Known sample data
(provider, doctor, patient, test names; references; e-mails) is reported separately as "sample data" so the
interface list stays readable. Developer QA tool; read-only on the application.
Usage: python -I arabic_sweep.py OUTFILE
"""
import os, re, sys, json
from playwright.sync_api import sync_playwright

BASE = os.environ.get('MM_BASE', 'http://localhost:5175')
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, '..', '..', '..', '..', 'frontend', 'medmind-frontend-v4', 'medmind-frontend', 'src')
DEMO_PW = re.search(r"password:\s*'([^']+)'", open(os.path.join(SRC, 'data', 'mockAdmin.js'), encoding='utf-8').read()).group(1)
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'arabic-sweep.txt')

# Sample-data vocabulary (English source data by design): names of providers, doctors, patients, tests, branches.
SAMPLE = set()
for f in ['mockProviders.js', 'mockPatients.js', 'mockAppointments.js', 'mockReports.js', 'mockAdmin.js']:
    txt = open(os.path.join(SRC, 'data', f), encoding='utf-8').read()
    for m in re.finditer(r"(?:name|title|serviceName|branch|location|address|district|specialty|governorate|test|label)\s*:\s*'([^']+)'", txt):
        SAMPLE.add(m.group(1))
    for m in re.finditer(r"'([A-Z][A-Za-z&/ .()-]{3,})'", txt):
        SAMPLE.add(m.group(1))
# Stored enum values are interface words (each has an Arabic label), so they are NOT treated as sample data.
ENUM_UI = {'Pending', 'Confirmed', 'Checked In', 'Completed', 'Cancelled', 'No Show', 'Active', 'Suspended', 'Invited',
           'Inactive', 'Revoked', 'Released', 'Amended', 'Reviewed', 'Under Review', 'Pending Review', 'Uploaded by Patient',
           'Draft', 'Processing', 'Approved', 'Rejected', 'In-person', 'Online', 'Patient', 'Doctor', 'Receptionist',
           'Laboratory Staff', 'Provider Admin', 'Platform Admin', 'Pending verification'}
ENUM_UI |= set(re.findall(r"\{ id: '([^']+)', label: '[^']+', labelAr:", open(os.path.join(SRC, 'data', 'mockProviders.js'), encoding='utf-8').read()))
SAMPLE -= ENUM_UI
ALWAYS_OK = re.compile(r"^(MedMind|EHR|SOAP|AI|CBC|PDF|JPG|JPEG|PNG|EGP|ID|OK|GAP-\d+.*|DEC-\d+.*|FR-\d+.*|D-\d+.*|V1|URL|SMS|HbA1c|TSH|ECG|MRI|CT|LDL|HDL)$")
REF = re.compile(r"\b(APT|ESC|R|N|P|U|SIM|SIMPAY|ENC|#ENC|LAB|BC|SPC)-[\w-]+\b")
EMAIL = re.compile(r"\S+@\S+")

ROLES = [
    ('public', None, ['/', '/login', '/register', '/login?portal=admin']),
    ('patient', 'marwan@demo.med', ['/patient', '/patient/find-care', '/patient/providers/pr1', '/patient/book', '/patient/appointments',
                                    '/patient/appointments?tab=past', '/patient/record', '/patient/reports', '/patient/assistant',
                                    '/patient/messages', '/patient/teleconsult', '/patient/reports/R-1', '/patient/reports/R-4']),
    ('doctor', 'salma@demo.med', ['/doctor', '/doctor/schedule', '/doctor/patients', '/doctor/patients/P-1002', '/doctor/teleconsult',
                                  '/doctor/ai-reports', '/doctor/ai-reports/REP-AI-801', '/doctor/ai-reports/REP-AI-802', '/doctor/analytics',
                                  '/doctor/patients/P-1002/reports/R-4', '/doctor/patients/P-1002/reports/R-1']),
    ('reception', 'rec1@demo.med', ['/reception', '/reception/requests', '/reception/requests?view=all&past=1', '/reception/escalations']),
    ('lab', 'lab2@demo.med', ['/lab', '/lab/bookings', '/lab/queue', '/lab/review/LR-101']),
    ('provider', 'padmin@demo.med', ['/provider', '/provider/appointments', '/provider/patients', '/provider/doctors', '/provider/branches',
                                     '/provider/preparation', '/provider/reports', '/provider/analytics', '/provider/patients/P-1002',
                                     '/provider/patients/P-1002/reports/R-1']),
    ('labadmin', 'labadmin@demo.med', ['/provider', '/provider/preparation', '/provider/branches']),
    ('admin', 'admin@demo.med', ['/admin', '/admin/providers', '/admin/providers/new', '/admin/providers/pr1', '/admin/users', '/admin/roles',
                                 '/admin/analytics', '/admin/audit']),
]

COLLECT = r"""() => {
  const out = [];
  const vis = el => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el); return cs.visibility !== 'hidden' && cs.display !== 'none' && (r.width > 0 || r.height > 0) };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n; while ((n = w.nextNode())) {
    const t = n.textContent.replace(/\s+/g, ' ').trim(); if (!t) continue;
    const p = n.parentElement; if (!p || ['SCRIPT', 'STYLE', 'NOSCRIPT'].includes(p.tagName)) continue;
    if (p.closest('[aria-hidden="true"], option') && !p.closest('select')) continue;
    if (!vis(p)) continue;
    out.push(t);
  }
  document.querySelectorAll('[aria-label],[placeholder],[title]').forEach(el => {
    ['aria-label', 'placeholder', 'title'].forEach(a => { const v = el.getAttribute(a); if (v) out.push('@' + a + ': ' + v) })
  });
  document.querySelectorAll('select option').forEach(o => out.push('@option: ' + o.textContent.trim()));
  return out;
}"""

def strip_known(t):
    s = t
    for k in sorted(SAMPLE, key=len, reverse=True):
        if len(k) > 3 and k in s: s = s.replace(k, ' ')
    s = REF.sub(' ', s); s = EMAIL.sub(' ', s)
    return s

def english_words(t):
    s = strip_known(re.sub(r'^@[\w-]+: ', '', t))
    return [w for w in re.findall(r"[A-Za-z][A-Za-z'’]{2,}", s) if not ALWAYS_OK.match(w)]

def login(pg, email, admin=False):
    pg.goto(BASE + ('/login?portal=admin' if admin else '/login')); pg.wait_for_load_state('networkidle')
    pg.fill('input[type=email]', email); pg.fill('input[autocomplete="current-password"]', DEMO_PW)
    pg.click('button[type=submit]'); pg.wait_for_timeout(500)

findings = {}; sample_hits = {}
with sync_playwright() as p:
    br = p.chromium.launch()
    for role, email, routes in ROLES:
        c = br.new_context(viewport={'width': 1440, 'height': 900}); pg = c.new_page()
        pg.goto(BASE + '/login'); pg.wait_for_load_state('networkidle')
        # Arabic through the on-screen control on the sign-in page
        pg.locator('button.linkbtn[lang="ar"]').first.click(); pg.wait_for_timeout(200)
        if email: login(pg, email, admin=(role == 'admin'))
        for r in routes:
            pg.goto(BASE + r); pg.wait_for_load_state('networkidle'); pg.wait_for_timeout(500)
            if pg.evaluate("() => document.documentElement.dir") != 'rtl':
                findings.setdefault(f'(page not RTL) {r}', set()).add(f'{role}:{r}')
            for t in pg.evaluate(COLLECT):
                if english_words(t):
                    findings.setdefault(t[:140], set()).add(f'{role}:{r}')
                elif re.search(r'[A-Za-z]{3,}', t):
                    sample_hits.setdefault(t[:140], set()).add(f'{role}:{r}')
        c.close()
    br.close()

lines = [f"{k}   <- {','.join(sorted(v))}" for k, v in sorted(findings.items(), key=lambda kv: (sorted(kv[1])[0], kv[0]))]
with open(OUT, 'w', encoding='utf-8') as f:
    f.write(f"# Arabic sweep · {len(lines)} interface strings with English words (sample data excluded)\n")
    f.write('\n'.join(lines) + '\n')
    f.write(f"\n# Sample-data strings (English by design): {len(sample_hits)}\n")
    f.write('\n'.join(f"{k}   <- {','.join(sorted(v))}" for k, v in sorted(sample_hits.items())[:400]) + '\n')
print(f'interface strings with English: {len(lines)}; sample-data strings: {len(sample_hits)} -> {OUT}')
