"""Edit the recorded v2 walkthrough into a presentation-paced 1920x1080 MP4 (H.264 via PyAV / libx264).

Input : <run_dir>/events.json, frames.json, results.json, video_meta.json, frames/<tag>/*.jpg (walkthrough_final_v2.py)
        <edit_config.json>  which steps appear and how fast transitions play (kept with the evidence)
        <extra_results.json> supplementary checks (only counted on the summary card)
Output: <mp4>, <work_dir>/edit_plan.json (per-chapter timing), <work_dir>/chapters.json (chapter timestamps)

Editing rules (every frame of a chapter comes from the recording; only the title cards, the summary card and the
caption labels are drawn):
  * removed: 'cut' intervals (sign-out transitions, page resets), staff sign-ins marked as transitions (a chapter
    card names the role instead), and the checked steps listed in edit_config "skip" (still executed and verified in
    the acceptance run, reported in the acceptance report, just not shown);
  * pauses on results ('hold') play at edit_config "hold_speed" (default 1.0 = normal speed);
  * the interactions inside a shown step play at edit_config "step_speed" (1.0 = natural speed);
  * only the movement between steps (navigation, loading) is sped up, by edit_config "trans_speed";
  * idle waits are shortened: where the screen does not change for longer than edit_config "idle_max_s" (no new
    screencast frame; Chrome sends frames only when the picture changes), the static remainder is removed. The
    picture is identical on both sides, so the cut is seamless. Result pauses ('hold') are never shortened;
  * a caption stays until the next caption or the end of its step, at most "cap_max_s" seconds;
  * a removed sign-in also removes up to "signin_tail_s" seconds after it (never past the next caption or result
    pause), because the screencast can still show the sign-in page for a moment after the sign-in has finished;
  * "caption_fix" corrects the wording of a recorded caption (old text -> new text); every correction is listed
    in edit_config.json and in the acceptance report.

Usage: python -I make_video_v2.py <run_dir> <work_dir> <mp4> <edit_config.json> <extra_results.json> [--plan]
  --plan  prints the timing plan only (no rendering)
"""
import bisect, json, os, sys
from PIL import Image, ImageDraw, ImageFont

RUN, WORK, MP4, CFG_P, EXTRA = [os.path.abspath(a) for a in sys.argv[1:6]]
PLAN_ONLY = '--plan' in sys.argv
os.makedirs(WORK, exist_ok=True)
CFG = json.load(open(CFG_P, encoding='utf-8'))
SKIP = set(CFG.get('skip', []))
STEP_SPEED = float(CFG.get('step_speed', 1.0))
TRANS_SPEED = float(CFG.get('trans_speed', 1.6))
PER_SCENE = CFG.get('per_scene', {})          # optional {scene: {step_speed, trans_speed}}
CAP_MAX = float(CFG.get('cap_max_s', 7.0))
HOLD_SPEED = float(CFG.get('hold_speed', 1.0))
IDLE_MAX = float(CFG.get('idle_max_s', 0))
SIGNIN_TAIL = float(CFG.get('signin_tail_s', 0))
CAP_FIX = CFG.get('caption_fix', {})     # 0 = keep idle waits as recorded
FPS, W, H = 25, 1920, 1080
CARD_S, INTRO_S, OUTRO_S = float(CFG.get('card_s', 2.8)), float(CFG.get('intro_s', 5.0)), float(CFG.get('outro_s', 11.0))
FOREST, CREAM, EMBER = (23, 61, 52), (246, 241, 232), (201, 93, 45)

events = json.load(open(os.path.join(RUN, 'events.json'), encoding='utf-8'))['events']
frames = json.load(open(os.path.join(RUN, 'frames.json')))
results = json.load(open(os.path.join(RUN, 'results.json'), encoding='utf-8'))
META = json.load(open(os.path.join(RUN, 'video_meta.json'), encoding='utf-8'))
extra = json.load(open(EXTRA, encoding='utf-8'))

by_tag = {}
for ts, tag, rel in frames:
    by_tag.setdefault(tag, ([], []))
    by_tag[tag][0].append(ts); by_tag[tag][1].append(rel)

# ---------------------------------------------------------------- chapters = scenes of the event log
scenes = [dict(key=e['key'], title=e['title'], sub=e['sub'], t0=e['t']) for e in events if e['kind'] == 'scene']
for i, sc in enumerate(scenes):
    nxt = scenes[i + 1]['t0'] if i + 1 < len(scenes) else None
    stops = [e['t'] for e in events if e['kind'] in ('rec_stop', 'end') and e['t'] > sc['t0']]
    sc['t1'] = min([x for x in [nxt] + stops if x])
    sc['tag'] = 'phone' if sc['key'] == 'phone' else 'desk'


def pairs(a_kind, b_kind, a, b, pred=lambda e: True):
    out, start = [], None
    for e in events:
        if e['kind'] == a_kind and pred(e):
            start = e['t']
        elif e['kind'] == b_kind and start is not None:
            out.append((max(start, a), min(e['t'], b))); start = None
    return [(x, y) for x, y in out if y > x]


def steps_in(a, b):
    out, open_ = [], {}
    for e in events:
        if e['kind'] == 'step_start':
            open_[e['id']] = e['t']
        elif e['kind'] == 'step_end' and e['id'] in open_:
            x, y = max(open_.pop(e['id']), a), min(e['t'], b)
            if y > x:
                out.append((x, y, e['id']))
    return out


def subtract(segs, holes):
    res = []
    for a, b in segs:
        cur = [(a, b)]
        for ha, hb in holes:
            nxt = []
            for x, y in cur:
                if hb <= x or ha >= y:
                    nxt.append((x, y))
                else:
                    if ha > x: nxt.append((x, ha))
                    if hb < y: nxt.append((hb, y))
            cur = nxt
        res += cur
    return [(a, b) for a, b in res if b - a > 0.02]


def intersect(segs, wins):
    out = []
    for a, b in segs:
        for x, y in wins:
            lo, hi = max(a, x), min(b, y)
            if hi > lo:
                out.append((lo, hi))
    return out


def idle_holes(tag, a, b):
    if not IDLE_MAX:
        return []
    tss = [t for t in by_tag[tag][0] if a <= t <= b]
    return [(x + IDLE_MAX, y) for x, y in zip(tss, tss[1:]) if y - x > IDLE_MAX]


timeline, plan = [], []
timeline.append(('card', dict(kind='intro'), INTRO_S))
for n, sc in enumerate(scenes, 1):
    a, b = sc['t0'], sc['t1']
    ss = float(PER_SCENE.get(sc['key'], {}).get('step_speed', STEP_SPEED))
    ts_ = float(PER_SCENE.get(sc['key'], {}).get('trans_speed', TRANS_SPEED))
    cuts = pairs('cut_start', 'cut_end', a, b)
    signins = pairs('signin_start', 'signin_end', a, b, pred=lambda e: not e.get('show'))
    if SIGNIN_TAIL:
        marks = sorted(e['t'] for e in events if e['kind'] in ('cap', 'hold_start', 'step_end') and a <= e['t'] <= b)
        signins = [(x, min([y + SIGNIN_TAIL] + [m for m in marks if m > y])) for x, y in signins]
    st = steps_in(a, b)
    skipped = [(x, y) for x, y, i in st if i in SKIP]
    shown = [(x, y) for x, y, i in st if i not in SKIP]
    removed = cuts + signins + skipped
    keep = subtract([(a, b)], removed)
    holds = intersect(keep, pairs('hold_start', 'hold_end', a, b))
    rest = subtract(keep, holds)
    idle = subtract(intersect(rest, idle_holes(sc['tag'], a, b)), [])
    rest = subtract(rest, idle)
    in_steps = intersect(rest, shown)
    between = subtract(rest, shown)
    segs = sorted([(x, y, HOLD_SPEED) for x, y in holds] + [(x, y, ss) for x, y in in_steps] + [(x, y, ts_) for x, y in between])
    out_d = sum((y - x) / s for x, y, s in segs)
    # edit_config "subs" can reword a chapter's subtitle so it names only what the video shows
    timeline.append(('card', dict(kind='chapter', title=sc['title'], sub=CFG.get('subs', {}).get(sc['key'], sc['sub']), num=f'{n} / {len(scenes)}'), CARD_S))
    timeline.append(('scene', dict(sc=sc, segs=segs, removed=subtract(removed, []), steps=st), out_d))
    plan.append(dict(chapter=sc['title'], key=sc['key'], live_s=round(b - a, 1), removed_s=round(sum(y - x for x, y in subtract(removed, [])), 1),
                     idle_removed_s=round(sum(y - x for x, y in idle), 1),
                     hold_s=round(sum(y - x for x, y in holds), 1), step_s=round(sum(y - x for x, y in in_steps), 1),
                     between_s=round(sum(y - x for x, y in between), 1), step_speed=ss, trans_speed=ts_,
                     shown_steps=[i for _, _, i in st if i not in SKIP], skipped_steps=[i for _, _, i in st if i in SKIP],
                     video_s=round(out_d + CARD_S, 1)))
timeline.append(('card', dict(kind='summary'), OUTRO_S))
total = sum(d for _, _, d in timeline)

chapters, t = [], INTRO_S
for p in plan:
    chapters.append(dict(chapter=p['chapter'], start_s=round(t, 1), start=f'{int(t // 60)}:{int(t % 60):02d}', duration_s=p['video_s']))
    t += p['video_s']
chapters.append(dict(chapter='Summary', start_s=round(t, 1), start=f'{int(t // 60)}:{int(t % 60):02d}', duration_s=OUTRO_S))
json.dump(dict(config=CFG, chapters=plan, total_s=round(total, 1)), open(os.path.join(WORK, 'edit_plan.json'), 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
json.dump(dict(intro_s=INTRO_S, chapters=chapters, total_s=round(total, 1)), open(os.path.join(WORK, 'chapters.json'), 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
for p in plan:
    print(f"{p['key']:10s} live {p['live_s']:6.1f}  removed {p['removed_s']:6.1f}  idle {p['idle_removed_s']:5.1f}  holds {p['hold_s']:5.1f}  steps {p['step_s']:6.1f}  between {p['between_s']:5.1f}  -> video {p['video_s']:6.1f}  skip {p['skipped_steps']}")
print(f'TOTAL {total:.1f} s = {int(total // 60)}:{int(total % 60):02d}')
for c in chapters:
    print(f"  {c['start']}  {c['chapter']}")
if PLAN_ONLY:
    sys.exit(0)

# ---------------------------------------------------------------- drawing
F = 'C:/Windows/Fonts/'
def font(names, size):
    for n_ in names:
        try:
            return ImageFont.truetype(F + n_, size)
        except Exception:
            pass
    return ImageFont.load_default()
f_title = font(['seguisb.ttf', 'segoeuib.ttf'], 72)
f_sub = font(['segoeui.ttf'], 34)
f_small = font(['segoeui.ttf'], 26)
f_cap = font(['seguisb.ttf', 'segoeuib.ttf'], 30)
f_chip = font(['segoeuib.ttf'], 22)
f_sum = font(['segoeui.ttf'], 31)
f_sumb = font(['seguisb.ttf', 'segoeuib.ttf'], 31)
f_sym = font(['seguisym.ttf'], 31)


def backdrop(sun=True):
    im = Image.new('RGB', (W, H), FOREST)
    d = ImageDraw.Draw(im)
    if sun:
        d.ellipse([W - 470, 150, W - 230, 390], fill=(222, 120, 72))
        d.ellipse([W - 440, 180, W - 260, 360], fill=(240, 160, 110))
    d.text((150, 110), 'Med', font=f_sub, fill=CREAM)
    d.text((150 + d.textlength('Med', font=f_sub), 110), 'Mind', font=f_sub, fill=(240, 160, 110))
    return im, d


def card_img(p):
    im, d = backdrop(sun=p['kind'] != 'summary')   # the summary text runs across the full width
    if p['kind'] == 'intro':
        d.text((150, 380), META.get('intro_title', 'MedMind'), font=f_title, fill=CREAM)
        d.text((150, 490), META.get('intro_sub', ''), font=f_sub, fill=(214, 230, 222))
        d.text((150, H - 190), META.get('intro_small', ''), font=f_small, fill=(190, 212, 202))
        d.text((150, H - 145), 'Version: ' + META.get('version', ''), font=f_small, fill=(190, 212, 202))
    elif p['kind'] == 'chapter':
        d.text((150, 330), p['num'], font=f_small, fill=(240, 160, 110))
        d.text((150, 380), p['title'], font=f_title, fill=CREAM)
        d.text((150, 490), p['sub'], font=f_sub, fill=(214, 230, 222))
    else:
        ok_ = sum(r['status'] == 'PASS' for r in results)
        okx = sum(r['status'] == 'PASS' for r in extra)
        d.text((150, 170), f'{ok_} of {len(results)} acceptance checks passed in this run', font=f_title, fill=CREAM)
        y = 300
        for ln in META.get('summary_lines', []):
            d.text((150, y), '✓', font=f_sym, fill=(240, 160, 110)); d.text((200, y), ln, font=f_sum, fill=CREAM); y += 50
        for r in [r for r in results if r['status'] != 'PASS']:
            d.text((150, y + 8), '✗', font=f_sym, fill=(255, 190, 160)); d.text((200, y + 8), f"Failed: {r['id']} {r['name']}", font=f_sumb, fill=(255, 190, 160)); y += 48
        d.text((150, y + 14), '✓' if okx == len(extra) else '✗', font=f_sym, fill=(240, 160, 110) if okx == len(extra) else (255, 190, 160))
        d.text((200, y + 14), f'Supplementary checks (not shown): {okx} of {len(extra)} passed', font=f_sumb, fill=CREAM)
        d.text((150, H - 170), 'Simulated: assistant replies, video call, payments, notification delivery · all data is sample data · no backend', font=f_small, fill=(205, 222, 214))
        d.text((150, H - 125), 'Details: ' + META.get('details', ''), font=f_small, fill=(205, 222, 214))
    return im


ROLE_OF = {'marwan@demo.med': 'Patient', 'rec1@demo.med': 'Front desk', 'salma@demo.med': 'Doctor', 'labdesk@demo.med': 'Lab front desk',
           'lab2@demo.med': 'Lab staff', 'labreview@demo.med': 'Lab reviewer', 'padmin@demo.med': 'Provider admin', 'admin@demo.med': 'Platform admin'}
SCENE_ROLE = {'public': 'Public', 'patient': 'Patient', 'reception': 'Front desk', 'prepare': 'Patient', 'doctor': 'Doctor', 'lab': 'Laboratory',
              'provider': 'Provider admin', 'admin': 'Platform admin', 'verify': 'Patient', 'phone': 'Phone · Arabic'}


def role_at(sc, t):
    role = SCENE_ROLE.get(sc['key'], '')
    for e in events:
        if e['t'] > t:
            break
        if e['kind'] == 'signin_start' and e['t'] >= sc['t0'] and sc['key'] not in ('phone', 'admin'):
            role = ROLE_OF.get(e.get('email'), role)
    return role


def wrap(d, text, fnt, maxw):
    words, lines, cur = text.split(' '), [], ''
    for w_ in words:
        trial = (cur + ' ' + w_).strip()
        if d.textlength(trial, font=fnt) <= maxw or not cur:
            cur = trial
        else:
            lines.append(cur); cur = w_
    lines.append(cur)
    return lines


def caption(im, text, role):
    im = im.copy()
    d = ImageDraw.Draw(im, 'RGBA')
    chip = role.upper()
    cw = d.textlength(chip, font=f_chip) + 28
    lines = wrap(d, text, f_cap, 1500 - cw)
    tw = max(d.textlength(l, font=f_cap) for l in lines)
    hgt = 30 + 40 * len(lines)
    x, y = 36, H - 40 - hgt
    d.rounded_rectangle([x, y, x + cw + tw + 64, y + hgt], 20, fill=(16, 38, 33, 232))
    d.rounded_rectangle([x + 16, y + 18, x + 16 + cw, y + 54], 12, fill=(222, 120, 72, 255))
    d.text((x + 30, y + 22), chip, font=f_chip, fill=(255, 255, 255))
    for k, l in enumerate(lines):
        d.text((x + 34 + cw, y + 15 + 40 * k), l, font=f_cap, fill=(250, 247, 240))
    return im


_cache = {}
def src_img(tag, ts):
    tss, rels = by_tag[tag]
    rel = rels[max(0, bisect.bisect_right(tss, ts) - 1)]
    if rel in _cache:
        return _cache[rel]
    im = Image.open(os.path.join(RUN, 'frames', rel)).convert('RGB')
    if tag == 'desk':
        im = im.resize((W, H), Image.LANCZOS)
    else:  # phone screen centred on the forest backdrop
        ph = 960 / im.height
        pim = im.resize((int(im.width * ph), 960), Image.LANCZOS)
        bg = Image.new('RGB', (W, H), FOREST)
        bd = ImageDraw.Draw(bg)
        x0 = (W - pim.width) // 2 + 260
        bd.rounded_rectangle([x0 - 18, 42, x0 + pim.width + 18, 60 + 960 + 18], 46, fill=(12, 30, 26))
        bg.paste(pim, (x0, 60))
        bd.text((150, 380), 'Phone · Arabic', font=f_title, fill=CREAM)
        bd.text((150, 490), '375 px · right-to-left · central Ask tab', font=f_sub, fill=(214, 230, 222))
        im = bg
    _cache.clear(); _cache[rel] = im
    return im


# ---------------------------------------------------------------- render + encode (PyAV, libx264)
import av
container = av.open(MP4, mode='w', options={'movflags': 'faststart'})
stream = container.add_stream('libx264', rate=FPS)
stream.width, stream.height, stream.pix_fmt = W, H, 'yuv420p'
stream.options = {'crf': '19', 'preset': 'medium'}
count = 0


def emit(img):
    global count
    for pkt in stream.encode(av.VideoFrame.from_image(img)):
        container.mux(pkt)
    count += 1


caps_all = [e for e in events if e['kind'] == 'cap']
prev = None
for kind, p, dur in timeline:
    nf = int(round(dur * FPS))
    if kind == 'card':
        img = card_img(p)
        for i in range(nf):
            emit(Image.blend(prev, img, (i + 1) / 9) if (prev is not None and i < 8) else img)
        prev = img
        continue
    sc, segs = p['sc'], p['segs']
    seg_out, acc = [], 0.0
    for x, y, s in segs:
        seg_out.append((acc, acc + (y - x) / s, x, s)); acc += (y - x) / s

    def src_at(o):
        for oa, ob, x, s in seg_out:
            if o < ob:
                return x + (o - oa) * s
        oa, ob, x, s = seg_out[-1]
        return x + (ob - oa) * s

    def out_at(t_):
        for oa, ob, x, s in seg_out:
            if t_ <= x + (ob - oa) * s:
                return oa + max(0.0, t_ - x) / s
        return seg_out[-1][1]

    # captions inside removed parts (steps not shown, sign-ins, cuts) are dropped; a caption ends with its step
    kept_caps = [c for c in caps_all if sc['t0'] <= c['t'] < sc['t1'] and not any(x <= c['t'] < y for x, y in p['removed'])]

    def cap_end(t_):
        for x, y, _ in p['steps']:
            if x <= t_ <= y:
                return out_at(y)
        return 1e9
    cap_out = [(out_at(c['t']), CAP_FIX.get(c['text'], c['text']), role_at(sc, c['t']), cap_end(c['t'])) for c in kept_caps]
    last_src, blend = None, 0
    for i in range(nf):
        o = i / FPS
        t_ = src_at(o)
        img = src_img(sc['tag'], t_)
        if last_src is not None and t_ - last_src > 0.6:   # a removed part: short cross-fade instead of a hard jump
            blend = 6
        last_src = t_
        txt = None
        for j, (co, ct, cr, ce) in enumerate(cap_out):
            nxt = cap_out[j + 1][0] if j + 1 < len(cap_out) else 1e9
            if co <= o < min(co + CAP_MAX, nxt, ce):
                txt = (ct, cr)
        fr = caption(img, *txt) if txt else img
        if i < 8 and prev is not None:
            fr = Image.blend(prev, fr, (i + 1) / 9)
        elif blend and prev is not None:
            fr = Image.blend(prev, fr, (7 - blend) / 7); blend -= 1
        emit(fr)
        prev = fr
    print('chapter', sc['key'], 'frames so far', count, flush=True)

for pkt in stream.encode():
    container.mux(pkt)
container.close()
print('frames written', count, '=', round(count / FPS, 1), 's ->', MP4)
