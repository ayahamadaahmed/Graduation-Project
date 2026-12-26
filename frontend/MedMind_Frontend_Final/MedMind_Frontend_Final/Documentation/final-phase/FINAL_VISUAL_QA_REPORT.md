# MedMind final frontend phase · Visual and accessibility QA

**Date:** 25 December 2026 · **Version checked:** the final frozen snapshot, served on its own port (see `FRONTEND_FREEZE_REPORT.md`) · **Browser:** Chromium (Playwright). No other browser was tested.

## 1. Result

| Run | Scope | Result |
|---|---|---|
| Responsive QA, final snapshot (`evidence/visual_qa.py`) | 24 screens × 7 widths (1440 · 1280 · 1024 · 768 · 390 · 375 · 360) × English and Arabic, plus accessibility extras | **558 passed, 0 failed**, with no page or console errors |
| Earlier run on the live dev server (same checks) | Same | 556 passed, 2 failed. The failures were the missing keyboard focus outline on checkboxes (EN and AR). That gap was pre-existing; it was fixed (A11Y-1) and re-checked: 558/0 |
| Screenshot review | New and changed screens at 1440 and 390 px, EN and AR | Found AR-1: Arabic in tags, codes and dates was drawn in a monospaced system fallback font. Fixed and verified with before/after crops |
| Arabic interface-string sweep | All portal routes in Arabic | 332 untranslated strings in the baseline → 113 documented exceptions |

## 2. What the responsive run checks

**Setup.** The run creates its own data through the real interface:
- the demo patient books an online visit in the wizard;
- the front desk confirms it;

so the new preparation screens have real content. Apart from clearing storage once at the start, nothing is written to storage.

**Screens.**

| Role | Screens |
|---|---|
| Patient | dashboard, appointments, **prepare for your visit**, booking, **consultation room**, notifications, assistant |
| Front desk | requests, request details with the **preparation summary** |
| Doctor | dashboard, chart, AI report, analytics |
| Lab | dashboard, bookings |
| Provider admin | dashboard, **visit preparation settings**, doctors, appointments, analytics |
| Platform admin | dashboard, users, providers, analytics |

**Per screen, width and language:**
- no page-level horizontal overflow, and no element pushed outside the viewport (outside scroll containers): 336 checks;
- on 768 px and narrower, every action button scrolled into view is clickable and **not covered** by the tab bar or other fixed chrome: 192 checks;
- document direction is `rtl` in Arabic and `ltr` in English (12 checks).

**Accessibility extras on the prepare page (EN and AR, 390 px):**
- **Payment simulation dialog:** focus moves into the dialog, Escape closes it, and focus returns to the trigger.
- **Visible keyboard focus:** each of the first 14 Tab stops shows an outline or focus ring.
- **WCAG 1.4.12 text spacing:** no overflow with line height 1.5, paragraph spacing 2×, letter spacing 0.12em and word spacing 0.16em.
- **200 % zoom equivalent** (640 × 450): no overflow, and actions stay reachable.
- **`prefers-reduced-motion`:** no infinite animations on the home page.
- **Errors:** none on the page or in the console during the run.

## 3. Arabic and localisation

- **Sweep.** Every Arabic route was crawled for interface strings that contain English words, excluding sample data.
  - Baseline: 332 strings.
  - Final: 113. Each one is a documented exception: the brand ("Med", "Mind"); sample clinical text, units and reference ranges; file names and MIME types; codes (tenant ids, report ids, `DEC-14`); sample durations; audit-log sample entries and actor names; developer references on the read-only permission matrix.
  - Files: `evidence/arabic/arabic-sweep-baseline.txt` and `arabic-sweep-final.txt`.
- **AR-1, Arabic letterforms in tags, codes and dates (pre-existing).**
  - Found by a probe (`evidence/mono_arabic_probe.py`): in the baseline, Arabic text in 5 element types used the mono font stack, which had no Arabic face, so it fell back to a monospaced system Arabic font. This phase's translations put more Arabic into tags.
  - Fix: the self-hosted Noto Sans Arabic was added to `--font-mono` right after IBM Plex Mono, and letter-spacing was removed from Arabic tags.
  - English text is unchanged. The Arabic face loads only for Arabic characters.
  - Before/after crops: `evidence/arabic/mono-arabic-before-*.png` and `mono-arabic-after-*.png`.
- **Mixed direction.** Codes, references, times and file names inside Arabic sentences are isolated (`<bdi>`, `dir="ltr"`), for example the reference in "نموذج العرض · DEC-14" and reference ranges in analyte cards.

## 4. Screenshot review

Screenshots for every screen at 1440 px and 390 px in both languages are in `evidence/visual-qa/shots/` (100 files). The new screens were reviewed one by one:

| Screen | Review notes |
|---|---|
| Prepare for your visit (EN 1440) | The step timeline follows the existing card, tag and button language. Each step shows required or optional and its state. The payment block is labelled "(simulation)", and the prototype disclosure sits at the bottom. No new colours or type styles were added |
| Prepare for your visit (AR 390) | RTL timeline. The summary card, readiness chip and progress meter mirror correctly, and the bottom tab bar never covers actions. Arabic tags now use the Arabic face (AR-1) |
| Payment simulation sheet | No input fields at all, just two clearly labelled buttons. Focus is trapped and restored |
| Provider preparation settings | Radio groups per visit type and a select per step. Disallowed policies (required advance for in-person, any payable lab price) are not offered |
| Front-desk request details | The preparation summary shows counts and a payment summary only |
| Consultation room | The join gate explains why joining is blocked and links to the prepare page. The consent chip shows given, declined or not yet answered |

The "Living Light, evolved" identity (evening navy for appointments, the ember, tags, cards, type scale) was kept. The new screens reuse existing tokens and components; `styles/prepare.css` adds layout only.

## 5. Not verified

- Firefox, Safari/WebKit and real iOS or Android devices.
- A real screen reader (NVDA, JAWS or VoiceOver). Roles, names and focus order were checked in the DOM only.
- Windows High Contrast / forced-colours mode.
- Real zoom on a device: 200 % was emulated with a 640 × 450 viewport.
