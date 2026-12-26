"""Diagnostic only (not part of the delivery): run an unmodified test script with every new browser context's clock
starting at a given time (Playwright clock.install + resume, so time keeps flowing). Used to show that a result
difference comes from the calendar day the test runs on, not from the code under test.
Usage: python -I clock_shift_run.py <script.py> <iso_time> <script args...>"""
import runpy, sys
from playwright.sync_api._generated import Browser

SCRIPT, T = sys.argv[1], sys.argv[2]
_orig = Browser.new_context


def _new_context(self, *a, **k):
    ctx = _orig(self, *a, **k)
    ctx.clock.install(time=T)
    ctx.clock.resume()
    return ctx


Browser.new_context = _new_context
sys.argv = [SCRIPT] + sys.argv[3:]
runpy.run_path(SCRIPT, run_name='__main__')
