# 04 · Motion and Interaction Spec

Phase 3A · MedMind · 25 December 2026

Live, replayable demos of everything in this document are in `artifacts/phase-3a-design-concepts/concepts/12-motion.html`. The splash has its own player in `05-splash.html`, and the day-part scene change is in `07-booking-themes.html`. Each page honours the gallery's "Reduce motion" switch and the OS `prefers-reduced-motion` setting.

---

## 1. Principles

1. **Motion explains a change.** It shows where something came from, where it went, or that it was received. It is never ambient decoration.
2. **One vocabulary.** The same twelve behaviours are used in every portal, on web and phone.
3. **Short by default.** Most movement takes 160–320 ms. Only two scene-level moments are longer: the splash and the day-part change.
4. **Never animate meaning.** Clinical values, KPIs, counts, errors, alerts and re-sorted lists change in place, instantly (§5).
5. **Reduced motion is a designed state, not a switch-off.** Everything still communicates, using opacity at 120 ms or less, or no transition at all (§6).

---

## 2. Tokens

### 2.1 Durations

| Token | Value | Used for | Reduced motion |
|---|---|---|---|
| `--d-fast` | 100 ms | Hover, press | Same (colour only) |
| `--d-quick` | 160 ms | Colour, small fades | ≤ 120 ms |
| `--d-base` | 240 ms | Navigation glide, sheet exit, card lift | Instant |
| `--d-slow` | 320 ms | Sheet enter, selection, toast | Instant |
| `--d-deliberate` | 480 ms | Chart first draw, check stroke | Shown complete |
| `--d-scene` **NEW** | 720 ms | Splash and day-part change only | 120 ms opacity |

The first five come from the handoff (`F7`, `tokens.json`). `--d-scene` is the only new duration, and it needs approval.

### 2.2 Easing

| Token | Curve | Used for |
|---|---|---|
| `--ease` | `cubic-bezier(.2,0,0,1)` | Default |
| `--ease-enter` | `cubic-bezier(.05,.7,.1,1)` | Things arriving |
| `--ease-exit` | `cubic-bezier(.3,0,1,1)` | Things leaving |
| `--ease-select` **NEW** | `cubic-bezier(.34,1.24,.64,1)` | Slot and chip selection fill; overshoot ≤ 3% |

### 2.3 Elevation

`--e-lift` **NEW** is the hover elevation for clickable cards only, with a −1 to −2 px rise. Under reduced motion only the shadow changes, with no rise.

---

## 3. The twelve behaviours

| # | Behaviour | Spec | Where | Reduced motion |
|---|---|---|---|---|
| 1 | **Navigation glide** | The segment indicator slides between tabs. 240 ms, `--ease` | Segmented tabs (Upcoming / Requests / Past), day / week toggles | Indicator jumps |
| 2 | **Selection spring** | The selected slot fills with a small scale (0.96 → 1). 320 ms, `--ease-select` | Time slots, chips, day strip | Colour change only |
| 3 | **Sheet enter / exit** | Slides up from the bottom while the scrim fades. 320 ms in, 240 ms out. Focus is trapped and restored | Phone actions, escalation confirm, Me sheet | Fade ≤ 120 ms |
| 4 | **Toast** | Rises 8 px and fades in (320 ms), holds 4 s, fades out (240 ms). Never covers the primary action. Announced through `aria-live="polite"` | "Request sent", "Booking requested" | Fade only |
| 5 | **Skeleton → content** | The skeleton appears only if loading takes longer than 300 ms. Shimmer 1.4 s. Content cross-fades in | Lists, cards, report pages | Static skeleton, no shimmer |
| 6 | **Success check** | Circle 320 ms, then the check stroke 480 ms | Booking requested, release done | Shown complete |
| 7 | **Day-part scene** | The panel's light layers cross-fade between dawn, day and night. 720 ms, `--d-scene` | Booking time picker, next-visit card | 120 ms opacity |
| 8 | **Card lift** | `--e-lift` plus a 1–2 px rise. 240 ms | Clickable cards (homepage, records) | Shadow only |
| 9 | **Chart draws once** | Bars and lines draw on the first view only. 480 ms | Analytics (provider, platform) — **never clinical charts** | Shown complete |
| 10 | **Splash** | Ember, then horizon, then light and wordmark, then hand-off (§4) | First launch, returning launch | Still wordmark, 120 ms fade |
| 11 | **Ember thinking** | 1.6 s breathe, **only while waiting** for an assistant reply | Assistant | Static ember with "Thinking…" text |
| 12 | **Focus ring** | Never animated. 2 px forest on light, terracotta on dark, with a 2 px offset | Everything focusable | Same |

---

## 4. Splash sequence

This is the playable prototype in `05-splash.html`. All times are measured from launch.

| Phase | First launch | Returning user |
|---|---|---|
| Ember appears | 200–600 ms | 0–250 ms |
| Ember stretches into the horizon hairline | 700–1250 ms | 150–520 ms |
| Light rises behind the panel | 1000–1700 ms | 250–800 ms |
| "Med" fades up | 1150–1550 ms | 300–650 ms |
| "Mind" is lit (terracotta) | 1350–1900 ms | 450–900 ms |
| Tagline | 1800–2200 ms | — |
| Hold | until 2500 ms | until 1100 ms |
| Hand-off: the panel contracts into the destination's focus band | 2500–3100 ms → Welcome (`S-02`) | 1100–1700 ms → Home (next-visit card) |

### Rules

- **Slow network**: the hold extends and the terracotta segment travels along the hairline. There is no percentage and no status text.
- **Content**: brand only. The splash never claims progress ("Connecting to your records…"), in line with audit 08 §3.
- **Skippable** (spec for Phase 3B; not wired in the prototype): any tap during the hold jumps to the hand-off.
- **Reduced motion**: the wordmark is shown at once, still, then a 120 ms cross-fade to the destination.
- **Web**: the same visual becomes an inline HTML and CSS loader inside `#root` in `index.html`, with no JavaScript. It appears only if boot takes longer than 300 ms (an `animation-delay`), so fast loads never flash.
- **Native**: the full sequence is designed for a native or installable app. **No native app exists or is assumed.**

> **Approval needed.** Audit 08 §3 recommended "no logo animation sequences". This prototype goes further, on purpose, because the brief asked for a playable splash. If the team keeps the audit rule, use the reduced-motion variant as the default on every platform. It is already designed.

---

## 5. Never animate

| What | Rule |
|---|---|
| Clinical values | Results and range bars appear in place. No count-up and no bar growth |
| KPIs and counts | Numbers change instantly. No odometer effect |
| Errors and alerts | No shake and no pulse. The emergency card appears at once |
| Re-sorting lists | Queues and tables reorder without movement, so nothing is misread |
| Status changes | The badge swaps instantly. A toast or live region announces the change |
| Page-level transitions | No route slide or fade. Only the content inside changes |

---

## 6. Reduced motion

The trigger is `prefers-reduced-motion: reduce`, or the in-app switch (the gallery uses `html.rm`).

- Every transform, slide, scale and rise is removed.
- Remaining fades last 120 ms or less, with linear opacity.
- Looping animations stop: shimmer, ember breathe and the travelling hairline.
- Auto-advance stops (homepage journey carousel). Content only changes on user input.
- Information stays intact: success still shows a check, loading still shows a skeleton, and selection still shows colour and weight.

---

## 7. Interaction states

| State | Visual |
|---|---|
| Hover | Colour shift at 100 ms. Clickable cards also lift (§3, #8) |
| Pressed | Darker fill, 100 ms. No scale on buttons |
| Focus | 2 px ring, offset 2 px, never animated |
| Selected | Terracotta (on dark) or forest (on light) fill and bold label, plus `aria-pressed` or `aria-selected` |
| Disabled | Limestone-200 fill and limestone-500 text, plus `disabled`. A reason is shown nearby where possible |
| Loading (action) | The button keeps its width. The label changes to "Sending…" and repeat submits are blocked |
| Error (field) | Red border, a message below that says what to do, and focus moves to the first error on submit |
| Empty | An icon tile, a one-line explanation and one action. No illustration |

### Touch and keyboard

- **Touch targets**: at least 44 × 44 px on phones (tab bar items, slots and chips meet this in the concepts).
- **Keyboard**: every control is reachable. Sheets and modals trap focus and return it to the trigger on close. Escape closes.
- **Live regions**: toasts, escalation status and booking status changes use `aria-live="polite"`. The emergency card uses `role="alert"`. The assistant concept already does this; the other pages set the rule for Phase 3B.
