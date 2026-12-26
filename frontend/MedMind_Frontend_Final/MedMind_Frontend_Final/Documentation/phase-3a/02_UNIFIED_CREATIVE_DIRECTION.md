# 02 · Unified Creative Direction

Phase 3A · MedMind · 25 December 2026

**Working name: "Living Light, evolved."**

> Design evolution, not design replacement. Preserve the identity. Elevate the execution.
> One product. One identity. Two platform-appropriate experiences: web and mobile.

This direction does not replace Living Light. It takes the handoff's strongest idea, **one lit focus per screen**, and applies it consistently to every surface. That includes the surfaces the handoff never drew: the homepage, the splash, the assistant and teleconsultation. It adds a single contextual idea, **time of day**, in a single place: appointment times.

All visuals referred to here are in the concept gallery: `artifacts/phase-3a-design-concepts/index.html`.

---

## 1. The core idea: the light falls on the next step

Every screen answers one question: *what is the one thing to do now?* That thing sits in the lit focus panel. Everything else is quiet.

| Surface | What is lit |
|---|---|
| Homepage | The first task: find care, in the hero A search |
| Patient home | The next visit, coloured by its time of day |
| Booking | The selected time; the scene follows morning, afternoon or evening |
| Assistant | The current answer, with its single action |
| Consultation | Before: the join card · during: the other person · after: the summary |
| Doctor | The next patient on a timeline with a now-line |
| Front desk | The request that needs a decision |
| Lab | The result awaiting a second reviewer |
| Provider admin | The overview chart (as `A-01-web`) |
| Platform admin | Nothing lit by default; neutral, dense and calm (as `PA-01`) |

This is a rule, not a style. If two things compete for the light, the screen is redesigned until one wins.

---

## 2. Principles

1. **The handoff frame wins.** Where a frame exists (P-07, P-20, P-31, D-01, F-01, L-07, A-01-web, PA-01), its composition is kept. Concepts only add a layer, such as the day-part theme on P-20, or fill unframed surfaces.
2. **Same parts, different proportions.** One component set serves all six roles. Patient screens are warmer (78/18/4), professional screens denser (62/35/3), and platform admin neutral (90/9/1).
3. **Calm data.** Values are shown exactly as issued, in mono, with range bars and no interpretation. Clinical values, KPIs, errors and re-sorts never animate.
4. **Honest previews.** Anything simulated carries a visible tag (Demo, Sample data or Preview). The assistant never diagnoses or invents values, and never implies it is a real clinical AI. Teleconsultation shows "real audio and video are not part of this prototype".
5. **Status is words.** Status is always an icon, a word and a tint. Colour is never the only signal.
6. **Motion explains, it does not decorate.** Movement shows where something came from or went. Reduced motion means opacity only, at 120 ms or less.
7. **Arabic is a first language.** Every concept has an Arabic mode. The layout mirrors, times and values stay Western digits in `dir="ltr"` islands, and day-part gradients mirror with the layout.

---

## 3. Visual language

### 3.1 Colour (unchanged core)

The colour core is limestone, forest and terracotta, plus the semantic status colours from `tokens.json`. The tokens are unchanged; see `concepts/02-design-system.html`.

### 3.2 Day-part families (new, needs approval)

These are used **only** for appointment times: the booking time picker, the next-visit card and the consultation visit card.

| Family | Use | Key tokens |
|---|---|---|
| Dawn | Morning slots (before 12:00) | `--dawn-50 #FFF7EE` … `--dawn-300 #EFB387`, `--dawn-sun #F0A25E`, `--dawn-ink #7A3A17` |
| Day | Afternoon slots (12:00–16:59) | `--day-50 #F3F8FA` … `--day-300 #9FC5D6`, `--day-sun #F3C969`, `--day-ink #1F4F63` |
| Night | Evening slots (17:00 onwards) | `--night-50 #EBEEF6` … `--night-950 #0A1222`, `--moon #E7EAF2` |

- Morning and afternoon stay inside the **forest** share: only the light inside the panel changes colour.
- Evening is the one real departure: the panel itself turns navy. That adds a new hue, which is why it is listed as a decision.
- The fallback, if evening navy is rejected, is a forest panel with a cool moonlight glow. The day-part logic stays the same.

### 3.3 The ember (new, needs approval)

The assistant's presence mark is a small warm terracotta sphere on forest, in three sizes (22, 32 and 56 px).

- It is never a face, a robot or a brain.
- It "breathes" (`.think`) only while waiting for a reply.
- It also opens the splash, as the spark that becomes the horizon.

### 3.4 Typography

Typography is unchanged: Alexandria for display, IBM Plex Sans for body, Noto Sans Arabic for Arabic, and IBM Plex Mono for data. The full scale is shown in concept 02.

### 3.5 Shape and depth

- The radii and the border-first depth are unchanged.
- One new elevation, `--e-lift`, is used only for hover on clickable cards.

### 3.6 Imagery

- No stock photography and no illustration of people.
- Imagery means real, labelled crops of the MedMind interface (homepage previews) and abstract light (focus panels, day-parts).

---

## 4. Platform-appropriate experiences

### 4.1 Web (1440 → 1024)

- **Patients**: a light sidebar. The lit focus sits at top-left (top-right in Arabic), with a secondary column beside it.
- **Professionals**: a forest sidebar with grouped sections. Between 1024 and 1279 px it collapses to an icon rail with tooltips; at 1023 px and below the tab bar takes over. These are the current `PortalLayout` breakpoints.
- **Platform admin**: a neutral sidebar and dense tables.
- **Header, all roles**: page title or breadcrumbs, search where useful, one notification centre and one account menu.
- **Overlays**: modals for confirmation (escalation, approve, release) and side sheets for editing (role change).

### 4.2 Mobile (390, responsive web today, native-ready)

- **Patients**: a bottom tab bar of Home, Find care, **Ask** (the ember, centre; needs approval), Visits and Records. "Me" opens from the avatar.
- **Staff**: up to four tabs plus "Me".
- **Overlays**: bottom sheets instead of modals, with a grab handle and a scrim.
- **Focus panels**: full width with 20 px insets. The confirm bar floats above the tab bar.
- **Native-ready**: phone frames show a status bar and home indicator, so the same designs serve a future native app. **No native app is assumed.** On the web, the "splash" is an inline HTML loader (§5.2).

---

## 5. Signature experiences

### 5.1 Homepage (concept 03)

A task-first page, built from the product's own components instead of marketing cards. There are three hero treatments, switchable in the gallery:

- **A · Lit stage (recommended)**: "Your appointments and medical results, in one place", with a find-care search (what and where) and popular chips. Beside it, a lit stage shows labelled product previews (the next-visit card and the phone app).
- **B · Day arc**: the booking day-parts (dawn, day, night) as the hero.
- **C · Search first**: a search-led hero for people who arrive knowing what they need.

"Clearer care, step by step." is the tagline. It closes the page and is used on the splash and the web sign-in.

Below the hero:

- a playable six-step journey (find care → choose → time → confirm → visit → results);
- day-part cards;
- labelled previews of the assistant and video visits;
- how access works (activation, D-04);
- providers;
- safety;
- a closing CTA.

### 5.2 Splash and opening (concept 05)

The sequence is built on `S-01`:

1. **Ember**: 0.2–0.6 s.
2. **Horizon**: the ember stretches into the hairline, 0.7–1.25 s.
3. **Light rises**: "Med", then "Mind" is lit, 1.15–1.9 s; tagline 1.8–2.2 s.
4. **Hold**: until 2.5 s.
5. **Hand-off**: 0.6 s. The panel contracts into the destination's focus band (Welcome or Home).

There are three variants:

- **Returning users**: a short 1.1 s version straight to Home.
- **Slow network**: the hairline segment travels while loading. It never claims a status such as "Connecting…".
- **Reduced motion**: a still wordmark, then a 120 ms fade.

**Web**: an inline loader in `index.html` (wordmark plus hairline), shown only if boot takes longer than 300 ms. This is the audit 08 §3 concept, unchanged.

### 5.3 AI assistant (concept 06)

- **Web**: a four-column workspace (rail · history · conversation · context).
- **Phone**: a conversation with context chips, and sheets for actions.
- **Eleven states** are designed: new, active, booking action, report, attachment, history, escalation confirm, escalation status, loading, error and emergency.
- **Limits**: one line replaces the two stacked banners: "Demo assistant — answers come from MedMind sample data. It doesn't diagnose. In an emergency, contact local emergency services."
- **Emergency**: a guidance card. It makes no triage claim and has no hard-coded number (D-09 / DEC-13).
- Report answers repeat the issued values only and point to the clinician.

### 5.4 Booking themes (concept 07)

Choosing a time changes the panel's light: dawn, day or night, with a 720 ms scene change. Everything else stays as P-20. The confirm bar floats and never covers slots, and the step tabs scroll instead of clipping.

### 5.5 Online consultation (concept 08)

- **Stages**: before (device check, join card), during (call, with notes for the doctor) and after (summary; the doctor completes the note).
- **States**: the connection is good, reconnecting or lost. The camera or microphone can be blocked.
- **Labelling**: there is no real media, and a preview banner is always visible.
- **Scope**: subject to D-02.

### 5.6 Dashboards and key screens (concepts 09–10)

- **Each role gets its own hierarchy**:
  - patient: next visit, then new in your records;
  - doctor: a timeline;
  - front desk: one decision queue;
  - lab: the four-eyes queue;
  - provider: the overview;
  - platform admin: providers and audit.
- **Key screens**:
  - lab review: lifecycle rail, range bars, and separate Approve and Release;
  - patient report: disclaimer, and "ask" only explains wording;
  - admin users: role change in a side sheet;
  - provider staff list;
  - the 20-row permission matrix.

### 5.7 Navigation (concept 11)

- Three sidebar tones, by role family, plus the rail.
- One header pattern, a notification centre and an account menu.
- Page-header patterns for lists, details and steps.
- Six role tab bars and the Me sheet.
- Notification and conversation history on phones.

### 5.8 Motion (concept 12)

There is one motion vocabulary: glide, spring select, sheet, toast, skeleton, check, day-part scene, lift, chart reveal, splash, ember and focus ring. It is specified in `04_MOTION_AND_INTERACTION_SPEC.md`.

---

## 6. What this direction deliberately does not do

- It introduces no new brand colours except the evening navy (and that one is optional).
- It adds no illustration style, mascot, 3D or glassmorphism.
- It does not reorganise roles, routes or permissions.
- It does not present simulated AI, video or data as real.
- It makes no change to framed screen layouts beyond the documented layer.
