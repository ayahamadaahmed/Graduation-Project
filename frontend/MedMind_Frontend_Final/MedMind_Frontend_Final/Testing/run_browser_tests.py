"""Run the MedMind browser test suites against a running MedMind dev server, from this delivery package.

The test scripts in scripts/ are kept exactly as they were run during development (apart from the documented
password-free copy of the original visual-QA smoke test). They locate the frontend source relative to their own
folder, using the layout of the original development workspace. This launcher therefore builds a temporary
workspace mirror:

    <temp>/docs/...                      <- Testing/scripts/docs/...
    <temp>/artifacts/...                 <- Testing/scripts/artifacts/...
    <temp>/frontend/medmind-frontend-v4/medmind-frontend/src
                                         <- a copy of the delivered medmind-frontend/src

runs the selected suites there, writes every log and report to --out, compares each result with the result
documented for the frozen version, and deletes the mirror at the end.

Prerequisites (see Testing/README.md):
  * Python 3.10 or newer, with Playwright:  pip install playwright   then   python -m playwright install chromium
  * the delivered frontend running with the Vite DEV server (npm run dev). Several older suites import
    /src/... modules through the dev server, so `npm run preview` is not enough for them.

Usage:
  python run_browser_tests.py --out <results_dir> [--base http://localhost:5175] [--suites all]
                              [--frontend ../medmind-frontend]
  --suites  comma-separated names, or "all" (default). Names: phase2a, phase2b1, phase2b2, phase2bfinal, phase3b,
            phase4, original, e2e_final, visual_qa, extra, repro, arabic
            ("all" = every name except arabic, which is a report generator, not a pass/fail suite)
  python run_browser_tests.py --make-mirror <new_dir> [--frontend ../medmind-frontend]
            only builds a persistent workspace mirror in <new_dir> (for the headed walkthrough and the video
            tools, which are run by hand; see Testing/README.md) and exits
Exit code: 0 when every selected suite produced exactly its documented result, 1 otherwise.
"""
import argparse, datetime, json, os, re, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
PEI = 'docs/product-experience-implementation'
AT = 'artifacts/final-acceptance-testing'

# name -> (script path inside the mirror, documented result on the frozen version, note)
SUITES = {
    'phase2a':      (f'{PEI}/phase-2a/evidence/phase2a_e2e.py', (16, 0), ''),
    'phase2b1':     (f'{PEI}/phase-2b1/evidence/phase2b1_e2e.py', (20, 0), ''),
    'phase2b2':     (f'{PEI}/phase-2b2/evidence/phase2b2_e2e.py', (21, 1),
                     'check 7/21 fails by design: it forges a doctor identity in browser storage, which the session '
                     'rules refuse; the same rule passes through a real sign-in in e2e_final scenario K'),
    'phase2bfinal': (f'{PEI}/phase-2b-final/evidence/phase2bfinal_e2e.py', (30, 1),
                     'check B2 fails by design (same reason as phase2b2 7/21); covered by e2e_final scenario K'),
    'phase3b':      (f'{PEI}/phase-3b/evidence/phase3b_e2e.py', (20, 0), ''),
    'phase4':       (f'{PEI}/phase-4/evidence/phase4_e2e.py', (17, 0), ''),
    'original':     ('artifacts/visual-qa/tools/e2e.py', (20, 0), 'original visual-QA smoke test (delivery copy)'),
    'e2e_final':    (f'{PEI}/final-phase/evidence/e2e_final.py', (121, 0), 'final-phase scenarios A-L'),
    'visual_qa':    (f'{PEI}/final-phase/evidence/visual_qa.py', (558, 0), 'EN/AR, 7 widths 360-1440 px'),
    'extra':        (f'{AT}/scripts/acceptance_extra_final.py', (17, 0), 'supplementary acceptance checks X1-X17'),
    'repro':        (f'{PEI}/final-phase/session-patch/evidence/repro_cross_tab.py', None,
                     'cross-tab reproduction S1-S3; passes when no scenario reports DEFECT'),
    'arabic':       (f'{PEI}/final-phase/evidence/arabic_sweep.py', None,
                     'Arabic sweep report (113 documented exceptions at the freeze); informational'),
}
DEFAULT = [n for n in SUITES if n != 'arabic']

# e2e_final: three readiness-label checks expect "required"/"partial" for visits booked on the desk day. The app shows
# "attention" when an open visit with unfinished required steps is due within one day (readiness.js, `soon`), which is
# the case whenever the desk day is today or tomorrow, i.e. on every day except Friday (desk day = Sunday). The
# documented 121/121 was recorded on a Friday. See Testing/README.md section 3.2.
DATE_SENSITIVE_E2E = {
    '[A] A starts "required" (mandatory instructions)',
    '[B] details and form done; required payment still open (partial)',
    '[C] lab: mandatory instructions first',
}


def explain_e2e_final(text):
    fails = [ln[5:].split('  {')[0].strip() for ln in text.splitlines() if ln.startswith('FAIL ')]
    if fails and set(fails) <= DATE_SENSITIVE_E2E and all('"attention"' in ln for ln in text.splitlines()
                                                          if ln.startswith('FAIL ')):
        return (f'{len(fails)} date-sensitive readiness check(s) report "attention": the visit is due within one day, '
                'which the app flags by design; on a Friday these pass (README section 3.2)')
    return ''


def build_mirror(mirror, src):
    shutil.copytree(os.path.join(HERE, 'scripts'), mirror, dirs_exist_ok=True)
    shutil.copytree(src, os.path.join(mirror, 'frontend', 'medmind-frontend-v4', 'medmind-frontend', 'src'))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out')
    ap.add_argument('--base', default='http://localhost:5175')
    ap.add_argument('--suites', default='all')
    ap.add_argument('--frontend', default=os.path.join(HERE, '..', 'medmind-frontend'))
    ap.add_argument('--make-mirror', metavar='NEW_DIR')
    a = ap.parse_args()

    src = os.path.join(os.path.abspath(a.frontend), 'src')
    if not os.path.isfile(os.path.join(src, 'data', 'mockAdmin.js')):
        sys.exit(f'frontend source not found: {src}')
    if a.make_mirror:
        target = os.path.abspath(a.make_mirror)
        if os.path.exists(target):
            sys.exit(f'{target} already exists; choose a new folder')
        os.makedirs(target)
        build_mirror(target, src)
        print(f'workspace mirror created: {target}')
        return 0
    if not a.out:
        ap.error('--out is required (or use --make-mirror)')
    names = DEFAULT if a.suites == 'all' else [s.strip() for s in a.suites.split(',') if s.strip()]
    unknown = [n for n in names if n not in SUITES]
    if unknown:
        sys.exit(f'unknown suite(s): {", ".join(unknown)}; choose from {", ".join(SUITES)}')
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    base = a.base.rstrip('/')

    mirror = tempfile.mkdtemp(prefix='medmind-tests-')
    try:
        build_mirror(mirror, src)
        # -X utf8: logs are written as UTF-8 on every platform (PYTHONIOENCODING is ignored under -I)
        py = [sys.executable] + (['-I'] if sys.flags.isolated else []) + ['-X', 'utf8']
        env = dict(os.environ, MM_BASE=base, PYTHONIOENCODING='utf-8')
        rows, all_ok = [], True
        print(f'MedMind browser tests against {base}; results -> {out}', flush=True)
        for n in names:
            rel, expected, note = SUITES[n]
            script = os.path.join(mirror, *rel.split('/'))
            sd = os.path.join(out, n)
            os.makedirs(sd, exist_ok=True)
            if n == 'repro':
                args = [script, base, os.path.join(sd, 'repro.json')]
            elif n == 'arabic':
                args = [script, os.path.join(sd, 'arabic-sweep.txt')]
            elif n == 'original':
                args = [script]
            else:
                args = [script, sd]
            t0 = time.time()
            print(f'### {n} ...', end=' ', flush=True)
            with open(os.path.join(sd, 'run.log'), 'w', encoding='utf-8') as log:
                rc = subprocess.call(py + args, cwd=os.path.dirname(script), env=env, stdout=log,
                                     stderr=subprocess.STDOUT)
            secs = round(time.time() - t0)
            text = open(os.path.join(sd, 'run.log'), encoding='utf-8', errors='replace').read()
            if n == 'original':  # the original smoke test writes next to itself (../e2e) inside the mirror
                rep = os.path.join(mirror, 'artifacts', 'visual-qa', 'e2e')
                if os.path.isdir(rep):
                    for f in os.listdir(rep):
                        shutil.copy2(os.path.join(rep, f), sd)
            summary = ([ln for ln in text.splitlines() if ln.startswith('=== ')] or [''])[-1]
            m = re.search(r'=== (\d+) passed, (\d+) failed', summary)
            got = (int(m.group(1)), int(m.group(2))) if m else None
            if n == 'repro':
                try:
                    r = json.load(open(os.path.join(sd, 'repro.json'), encoding='utf-8'))
                    defects = [k for k, v in r.items() if isinstance(v, dict) and v.get('DEFECT')]
                    ok = rc == 0 and not defects
                    summary = 'no defect reproduced' if ok else f'DEFECT in {", ".join(defects) or "run"}'
                except Exception as e:
                    ok, summary = False, f'no result ({type(e).__name__})'
            elif n == 'arabic':
                ok = rc == 0
                summary = (re.findall(r'interface strings with English: .*', text) or [f'exit code {rc}'])[-1]
            else:
                ok = got == expected
            explained = explain_e2e_final(text) if (n == 'e2e_final' and not ok) else ''
            all_ok &= ok
            verdict = 'as documented' if ok else 'DIFFERS FROM DOCUMENTED RESULT'
            if explained:
                verdict += f' (explained: {explained})'
            print(f'{summary or "no summary line (see run.log)"} [{secs} s] -> {verdict}', flush=True)
            rows.append({'suite': n, 'script': rel, 'summary': summary, 'passed_failed': got,
                         'documented': expected, 'matches_documented': ok, 'explained': explained, 'seconds': secs,
                         'exit_code': rc, 'note': note})
        res = {'base': base, 'finished': datetime.datetime.now().isoformat(timespec='seconds'),
               'python': sys.version.split()[0], 'all_as_documented': all_ok, 'suites': rows}
        json.dump(res, open(os.path.join(out, 'summary.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        with open(os.path.join(out, 'summary.log'), 'w', encoding='utf-8') as f:
            for r in rows:
                f.write(f"### {r['suite']}\n{r['summary']}\n"
                        f"documented: {r['documented']} -> {'as documented' if r['matches_documented'] else 'DIFFERS'}"
                        + (f"  ({r['note']})" if r['note'] else '')
                        + (f"\nexplained: {r['explained']}" if r['explained'] else '') + '\n')
            f.write(f"=== ALL AS DOCUMENTED: {all_ok}\n")
        print(f'=== all selected suites as documented: {all_ok}', flush=True)
        return 0 if all_ok else 1
    finally:
        shutil.rmtree(mirror, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
