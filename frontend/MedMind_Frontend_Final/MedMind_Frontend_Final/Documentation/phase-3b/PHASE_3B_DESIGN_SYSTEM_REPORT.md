# Phase 3B — Design System Report

"Living Light, evolved" is an **extension layer** on top of the existing Living Light system.
- `global.css` (core brand and semantic tokens, all class names) is untouched.
- `src/styles/evolved.css` loads after it and adds three things: contextual atmosphere, the assistant's ember and motion tokens, and new compositions.
- `src/styles/fonts.css` self-hosts the type.

```
CORE BRAND (global.css, unchanged)      limestone · forest · terracotta · type scale · radii · elevation
SEMANTIC FEEDBACK (unchanged)           success · warning · error · info — never re-tinted by atmosphere
ATMOSPHERE (new, evolved.css)           dawn · day · night · moon — booking and visit surfaces only
PRESENCE + MOTION (new)                 ember · --dur-scene · --ease-select · --elev-lift
```

## 1. Typography — self-hosted (decision 8)

| Family | Use | Files (woff2) | Licence |
|---|---|---|---|
| Alexandria (variable 400–600) | Display and headings, EN and AR | latin, latin-ext, arabic | SIL OFL 1.1 (`OFL-alexandria.txt`) |
| IBM Plex Sans (variable) | Body, English | latin, latin-ext | SIL OFL 1.1 (`OFL-ibmplexsans.txt`) |
| IBM Plex Mono 400/500 | Times, references, codes | latin and latin-ext × 2 weights | SIL OFL 1.1 (`OFL-ibmplexmono.txt`) |
| Noto Sans Arabic (variable) | Body, Arabic | arabic | SIL OFL 1.1 (`OFL-notosansarabic.txt`) |

- All 10 rules use `font-display: swap` and a `unicode-range`, so an English page never downloads the Arabic subsets and vice versa.
- The built font payload is 389 kB in total across all subsets. The largest file is Noto Sans Arabic at 166 kB, loaded only for Arabic text.
- No request goes to Google Fonts or any other third party. A unit test enforces this.

## 2. Atmosphere tokens (contextual day parts)

| Family | Tokens | Role |
|---|---|---|
| Dawn (morning) | `--dawn-50 … --dawn-300`, `--dawn-sun #F0A25E`, `--dawn-ink #7A3A17` | Warm sunrise: amber light over forest |
| Day (afternoon) | `--day-50 … --day-300`, `--day-sun #F3C969`, `--day-ink #1F4F63` | Bright daylight: clear blue-white |
| Night (evening) | `--night-50 … --night-950`, `--moon #E7EAF2` | Moonlit navy (decision 1: appointment surfaces only) |

**Scoped variables.** `[data-daypart="morning|afternoon|evening"]` sets four variables:
- `--dp-sel`: the selected-slot fill;
- `--dp-halo`: the selection halo;
- `--dp-ink`: the accent ink;
- `--dp-chip`: the day-part chip background.

**Never tinted by atmosphere:** body text, statuses, the unavailable state, focus rings and the Continue bar.

**Light layers.** `.dp-layers.head` and `.dp-layers.page` hold one `<i>` per part and cross-fade with `opacity` over `--dur-scene`. This avoids gradient interpolation jank and stays an opacity-only change.
- **Morning:** `linear-gradient(#21463A → #34432F)` with an amber radial glow rising from the lower start.
- **Afternoon:** `linear-gradient(#2C6A82 → #22566B)` with a high sun glow. Secondary text uses `--day-100` (5.1:1) instead of the default on-dark secondary (3.6:1).
- **Evening:** `night-800 → night-900` with a faint moon glow.
- **Doctor focus panel variant:** the sunrise sits at the top end, away from the timeline labels.

**Where atmosphere is used:**
- the booking time picker (header and slot area);
- the patient next-visit card and appointment cards (icon only);
- homepage visit previews;
- the video-visit "next" card, waiting-room preview, call stage and after-summary;
- the doctor's focus panel.

It is never used for page backgrounds, navigation or global theming.

## 3. Presence and motion

| Token / class | Value | Use |
|---|---|---|
| `--ember` / `.ember` | terracotta radial; sizes `s` 22, base 32, `l` 56, `xl` 88 | The assistant's mark: chat header, typing indicator, Ask tab orb, Ask card, homepage, splash, auth panel |
| `.ember.think` | `emberBreathe` 1.6 s | Only while a reply is being prepared |
| `--dur-scene` | 720 ms | Day-part scene changes and the splash only |
| `--ease-select` | `cubic-bezier(.34, 1.24, .64, 1)` | Selection settle, ≤ 3 % overshoot |
| `--elev-lift` | hairline + 2-step shadow | The homepage search and lifted cards (`.lift`) |
| `--topbar-h` | 56 px | Web top bar |

**Reduced motion (Motion F7: "nothing travels")**
- Embers stop breathing; homepage floats and journey transitions stop.
- The sun or moon jumps to its place instead of sliding.
- The day-part light may only cross-fade, in 120 ms or less.
- The splash becomes a still frame with an opacity fade.

Browser tests B2 and Q2 verify this with computed styles.

## 4. New components and patterns

| Component | File | Notes |
|---|---|---|
| `Ember` | `components/common/Ember.jsx` | `aria-hidden`; size and think props |
| `DaySky` | `components/common/DaySky.jsx` | Sun or moon on a 06:00–21:00 arc; `aria-hidden` (time and part are always text); mirrors in RTL |
| `Splash` | `components/common/Splash.jsx` | Phone-only overlay; first / returning / still modes |
| `NotificationBell` + centre | `components/navigation/NotificationCentre.jsx` | Popover (web) / sheet (phone); filters; empty state; no-delivery footer |
| Top bar / app bar | `layouts/PortalLayout.jsx` | Context line, date, Ask shortcut (patient), bell, avatar (patient phone) |
| Sidebar groups | `utils/nav.js` `groups` + `.sb-group` | Visual headings, `aria-hidden` (links stay text-only for existing tests) |
| Ask tab | `.tabbar a.ask-tab .orb` | Centre of the patient tab bar, labelled "AI assistant" |
| Assistant workspace | `.asst-*` | 3 / 2 / 1 columns; history sheet |
| Homepage | `.hx-*` | Lit stage, journey, day-part row, providers band, safety grid |
| Consultation | `.tc-*` | Next card, before grid, call stage and panel, after summary |
| Ask card | `.ask-card`, `.ask-q` | Patient home |
| Auth scene | `.auth-scene` | Decorative ember, light and horizon in the brand panel |

## 5. Breakpoints used

| Width | Behaviour |
|---|---|
| ≥ 1440 | Assistant with 3 columns; homepage hero in two columns |
| 1180–1439 | Assistant with 2 columns (history in a sheet); call side panel beside the stage |
| 1024–1179 | Sidebar rail; call panel below the stage |
| 768–1023 | Single-column homepage hero and journey; phone app bar starts at ≤ 1023 |
| ≤ 767 | Tab bar with centre Ask; splash eligible; full-screen call dialog; homepage search stacked |
| ≤ 380 | Compact homepage header buttons |

The Q3 sweep checked all 12 key screens at 1440, 1280, 1024, 768, 390 and 360 px in EN and AR: no horizontal overflow, correct `dir`.

## 6. Accessibility notes

- **Contrast:** measured on rendered pixels; see `PHASE_3B_VISUAL_QA_REPORT.md` §3. Every active text pair is ≥ 4.5:1 after the measured-QA fixes, the lowest at 4.56:1.
- **Decorative elements** (ember, sky, light layers, auth scene, splash scene) are `aria-hidden`. The meaning is always also in text (time, day part, status).
- **Notification centre:** labelled dialog; Escape closes it and focus returns to the bell (test Q1).
- **Call controls:** have `aria-label` and `aria-pressed`. The phone call is a `role="dialog"` with `aria-modal`.
- **Language control:** stays named on small phones (visually hidden label, not `display: none`).
