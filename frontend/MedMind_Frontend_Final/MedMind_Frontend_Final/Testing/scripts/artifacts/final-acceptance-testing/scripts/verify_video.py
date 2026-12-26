"""Open and fully decode an MP4 with PyAV; report codec, resolution, frame rate, duration and decoded frame count;
write contact sheets (one thumbnail every N seconds) so the whole timeline can be inspected.

Usage: python -I verify_video.py <mp4> <out_dir> [step_s=3] [--frames t1,t2,...]   (--frames: full-size PNGs)
"""
import json, os, sys
import av
from PIL import Image, ImageDraw, ImageFont

MP4, OUT = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
STEP = float(sys.argv[3]) if len(sys.argv) > 3 and not sys.argv[3].startswith('--') else 3.0
FULL = []
if '--frames' in sys.argv:
    FULL = [float(x) for x in sys.argv[sys.argv.index('--frames') + 1].split(',') if x]
os.makedirs(OUT, exist_ok=True)

c = av.open(MP4)
vs = c.streams.video[0]
info = dict(file=MP4, size_bytes=os.path.getsize(MP4), codec=vs.codec_context.name, width=vs.codec_context.width,
            height=vs.codec_context.height, pix_fmt=vs.codec_context.pix_fmt, fps=float(vs.average_rate),
            container_duration_s=round(c.duration / 1e6, 2) if c.duration else None)
thumbs, n, last_t, next_t, want = [], 0, 0.0, 0.0, sorted(FULL)
for fr in c.decode(vs):
    t = float(fr.pts * vs.time_base)
    n += 1; last_t = t
    if t + 1e-6 >= next_t:
        thumbs.append((t, fr.to_image().resize((384, 216)))); next_t += STEP
    while want and t + 1e-6 >= want[0]:
        fr.to_image().save(os.path.join(OUT, f'frame_{want[0]:07.2f}s.png')); want.pop(0)
c.close()
info.update(decoded_frames=n, last_frame_pts_s=round(last_t, 2), decoded_duration_s=round(n / info['fps'], 2))
json.dump(info, open(os.path.join(OUT, 'video_info.json'), 'w'), indent=1)
print(json.dumps(info, indent=1))

try:
    f = ImageFont.truetype('C:/Windows/Fonts/segoeuib.ttf', 20)
except Exception:
    f = ImageFont.load_default()
COLS, ROWS = 5, 6
per = COLS * ROWS
for k in range(0, len(thumbs), per):
    sheet = Image.new('RGB', (COLS * 392 + 8, ROWS * 238 + 8), (30, 30, 30))
    d = ImageDraw.Draw(sheet)
    for j, (t, im) in enumerate(thumbs[k:k + per]):
        x, y = 8 + (j % COLS) * 392, 8 + (j // COLS) * 238
        sheet.paste(im, (x, y))
        d.text((x + 4, y + 218), f'{int(t // 60)}:{t % 60:05.2f}', font=f, fill=(255, 220, 120))
    sheet.save(os.path.join(OUT, f'contact_{k // per + 1:02d}.jpg'), quality=85)
print('contact sheets:', (len(thumbs) + per - 1) // per)
