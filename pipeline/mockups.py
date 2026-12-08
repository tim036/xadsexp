#!/usr/bin/env python3
"""Render downloadable post mockups for text-only ads.

Text ads have no media of their own; on X they show the copy plus a link card whose
image comes from the landing page. The repository's card image URLs expire, so this
script rebuilds what the ad looked like: account, copy and the link card, as a PNG.

  python3 -I pipeline/mockups.py [--cards <card-images.json>] [--force]

--cards  JSON {landingKey: {data: dataURL, w, h, src}} grabbed from live posts on x.com
         (landingKey is 'explee.com', 'explee.org', 'hire.explee.com/multik', ...);
         saved to creatives/cards/ and remembered in data/cards.json.
Writes creatives/mock/<id>.png (1080 px wide) and creatives/<id>.jpg (preview), sets
img/full/mock in data/registry.json, then rebuilds data.json and downloads/.
Needs: playwright with chromium, PIL.
"""
import argparse, asyncio, base64, html, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import merge  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--repo', default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ap.add_argument('--cards')
ap.add_argument('--force', action='store_true')
A = ap.parse_args()
R = A.repo

cards = merge.load(os.path.join(R, 'data/cards.json'), {})
if A.cards:
    os.makedirs(os.path.join(R, 'creatives/cards'), exist_ok=True)
    for key, v in json.load(open(A.cards)).items():
        slug = re.sub(r'[^\w]+', '-', key).strip('-')
        rel = f'creatives/cards/{slug}.jpg'
        open(os.path.join(R, rel), 'wb').write(base64.b64decode(v['data'].split(',', 1)[1]))
        cards[key] = {'file': rel, 'w': v.get('w'), 'h': v.get('h'), 'src': v.get('src')}
    merge.save(os.path.join(R, 'data/cards.json'), cards)

TITLES = {'explee.com': 'Explee — Your 24/7 Outreach Agent'}


def card_for(lp):
    if not lp:
        return None, None
    for key in sorted(cards, key=len, reverse=True):
        if lp == key or lp.startswith(key + '/') or (key == 'explee.com' and lp.startswith('explee.com')):
            return key, cards[key]
    return None, None


reg = merge.load(os.path.join(R, 'data/registry.json'), None)
data = json.load(open(os.path.join(R, 'data.json')))
by = {}
for a in data['ads']:
    by.setdefault(a['cr'], []).append(a)
todo = []
for c in reg['creatives']:
    ads = sorted(by.get(c['id'], []), key=lambda a: -a['imp'])
    if not ads or c.get('redacted'):
        continue
    if sum(a['fmt'] == 'TEXT' for a in ads) * 2 <= len(ads):
        continue
    if c.get('img') and not c.get('mock') and not A.force:
        continue
    if c.get('mock') and not A.force:
        continue
    top = ads[0]
    if not top['text']:
        continue
    todo.append((c, top))

CSS = """*{box-sizing:border-box}body{margin:0;background:#fff;font:17px/1.45 Inter,'Noto Color Emoji',sans-serif;color:#0f1419}
.p{width:540px;padding:20px 22px 18px}.h{display:flex;gap:10px;align-items:center;margin-bottom:10px}
.av{width:42px;height:42px;border-radius:50%;background:#00463c;color:#e6f5c8;display:grid;place-items:center;font-weight:700;font-size:18px}
.n{font-weight:700;font-size:16px;line-height:1.2}.u{color:#536471;font-size:15px}.ad{margin-left:auto;color:#536471;font-size:13px}
.t{white-space:pre-wrap;word-wrap:break-word;margin:0 0 12px}.lk{color:#1d9bf0}
.c{border:1px solid #cfd9de;border-radius:16px;overflow:hidden}.c img{display:block;width:100%}
.cd{padding:8px 12px;color:#536471;font-size:14px;border-top:1px solid #cfd9de}.cd b{display:block;color:#0f1419;font-weight:500}"""


def page(c, top):
    key, card = card_for(top['lp'])
    text = html.escape(top['text'])
    text = re.sub(r'((?:[\w-]+\.)+(?:com|org|io|ai)(?:/\S*)?…?)', r'<span class="lk">\1</span>', text)
    cimg = ''
    if card:
        b64 = base64.b64encode(open(os.path.join(R, card['file']), 'rb').read()).decode()
        title = TITLES.get(key, '')
        cimg = f'<div class="c"><img src="data:image/jpeg;base64,{b64}"><div class="cd">{html.escape(key.split("/")[0])}{f"<b>{html.escape(title)}</b>" if title else ""}</div></div>'
    name = html.escape(top['advName'])
    return f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{CSS}</style></head><body><div class="p" id="p"><div class="h"><div class="av">{html.escape(top["advName"][:1].upper())}</div><div><div class="n">{name}</div><div class="u">@{html.escape(top["adv"])}</div></div><div class="ad">Ad</div></div><p class="t">{text}</p>{cimg}</div></body></html>', key


async def render():
    from playwright.async_api import async_playwright
    from PIL import Image
    os.makedirs(os.path.join(R, 'creatives/mock'), exist_ok=True)
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={'width': 540, 'height': 800}, device_scale_factor=2)
        for c, top in todo:
            doc, key = page(c, top)
            await pg.set_content(doc)
            await pg.wait_for_timeout(150)
            full = f"creatives/mock/{c['id']}.png"
            el = await pg.query_selector('#p')
            await el.screenshot(path=os.path.join(R, full))
            im = Image.open(os.path.join(R, full)).convert('RGB')
            W, H = im.size
            # square-ish preview for the grid: top of the post, card included when it fits
            prev = im.crop((0, 0, W, min(H, W)))
            prev.thumbnail((560, 560))
            prev.save(os.path.join(R, f"creatives/{c['id']}.jpg"), quality=85)
            c.update({'img': f"creatives/{c['id']}.jpg", 'full': full, 'w': W, 'h': H, 'mock': True, 'card': key})
        await b.close()


asyncio.run(render())
merge.save(os.path.join(R, 'data/registry.json'), reg)
merge.build_site(R, reg, merge.load(os.path.join(R, 'data/ads.json'), {}), merge.load(os.path.join(R, 'data/history.json'), {}),
                 merge.load(os.path.join(R, 'data/pulls.json'), []))
print('mockups rendered:', len(todo), [c['id'] for c, _ in todo])
