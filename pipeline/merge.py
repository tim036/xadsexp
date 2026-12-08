#!/usr/bin/env python3
"""Merge a fresh X Ads Repository bundle into the portal's data store.

Usage:
    python3 -I pipeline/merge.py <bundle.json> [--repo .]

What it does
  * keeps every ad ever seen (data/ads.json), updated with the latest record
  * appends a snapshot of impressions / reach / status per ad (data/history.json)
  * assigns creative IDs that stay stable between pulls (data/registry.json):
      image/video ads are matched by perceptual hash (dHash, Hamming <= 12),
      text-only ads by normalised copy, deleted ads to one "deleted" creative
  * writes new creative images to creatives/<id>.jpg (existing files are kept)
  * rebuilds data.json, the single file the site reads

Bundle formats
  v2 (pipeline/collect_in_browser.js): {version:2, asOf, ads:[...], media:{key:{hash,fmt,video,card,data}}, adMedia:{adId:key}}
  v1 (first pull, Dec 2026):           {asOf, ads:[...], creatives:[{id,hash,fmt,video,card,data}], adCreative:{adId:id}}
"""
import argparse, base64, csv, io, json, os, re, sys, zipfile
from urllib.parse import urlparse

HAMMING_MAX = 12

CN = {"AT": "Austria", "BE": "Belgium", "BG": "Bulgaria", "HR": "Croatia", "CY": "Cyprus", "CZ": "Czechia", "DK": "Denmark",
      "EE": "Estonia", "FI": "Finland", "FR": "France", "DE": "Germany", "GR": "Greece", "HU": "Hungary", "IE": "Ireland",
      "IT": "Italy", "LV": "Latvia", "LT": "Lithuania", "LU": "Luxembourg", "MT": "Malta", "NL": "Netherlands", "PL": "Poland",
      "PT": "Portugal", "RO": "Romania", "SK": "Slovakia", "SI": "Slovenia", "ES": "Spain", "SE": "Sweden", "BR": "Brazil",
      "NO": "Norway", "IS": "Iceland", "LI": "Liechtenstein", "CH": "Switzerland", "GB": "United Kingdom", "US": "United States"}

URL_RE = re.compile(r'https?://t\.co/\S+')


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(path, obj, compact=False):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w') as f:
        if compact:
            json.dump(obj, f, ensure_ascii=False, separators=(',', ':'))
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1)


def ham(a, b):
    return sum(1 for x, y in zip(a, b) if x != y) + abs(len(a) - len(b))


def text_key(post):
    t = URL_RE.sub('', (post or {}).get('text') or '')
    return re.sub(r'\s+', ' ', t).strip().lower()


# ---------- copy parsing ----------
def clean_text(post):
    t = post.get('text') or ''
    for u in post.get('urls', []):
        t = t.replace(u['url'], u.get('display') or '')
    t = URL_RE.sub('', t)
    t = re.sub(r'\s*pic\.twitter\.com/\S+', '', t)
    return t.strip()


def is_link(line):
    return bool(re.match(r'^(https?://)?[\w-]+(\.[\w-]+)+(/\S*)?…?$', line))


def landing(post):
    for u in post.get('urls', []):
        e = u.get('expanded') or ''
        if e:
            p = urlparse(e)
            path = re.sub(r'/x/tw-[\w-]+/?$', '', p.path).rstrip('/')
            path = re.sub(r'/tw-[\w-]+/?$', '', path)
            return (p.netloc.replace('www.', '') + path) or None
    return post.get('cardDomain')


def link_info(post):
    """(full url, variant, ad group code) of the ad's link."""
    from urllib.parse import parse_qs
    for u in post.get('urls', []):
        e = u.get('expanded') or ''
        if not e:
            continue
        p = urlparse(e)
        q = parse_qs(p.query)
        variant = '(base)'
        if q.get('funnel'):
            variant = 'funnel=' + q['funnel'][0]
        elif q.get('utm_campaign'):
            variant = re.sub(r'_(ag|s)\d+.*$', '', q['utm_campaign'][0])
        m = re.search(r'\b(?:tw|xp)-(ag\d+)', e) or re.search(r'_(ag\d+)', e)
        return e, variant, (m.group(1) if m else None)
    return None, None, None


def tgt_list(ts):
    out = set()
    for t in ts or []:
        ty, disp, ex = t.get('type'), t.get('display') or '', t.get('excluded')
        if ty == 'Location':
            out.add('Location list' + (' (excluded)' if ex else ''))
        elif ty == 'Custom audience':
            out.add('Excludes a custom audience' if ex else 'Uses a custom audience')
        else:
            out.add((f"{ty}: {disp}" if disp else ty) + (' (excluded)' if ex else ''))
    return sorted(out)


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('bundle', nargs='?', help='bundle JSON from collect_in_browser.js (omit with --rebuild)')
    ap.add_argument('--repo', default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument('--redact', default='', help='comma-separated creative ids to hide (photos of well-known people)')
    ap.add_argument('--rebuild', action='store_true', help='only rebuild data.json from the store')
    ap.add_argument('--images', help='JSON {creativeId: {data: dataURL, src}} of images recovered from posts on x.com')
    ap.add_argument('--originals', help='JSON {creativeId: {data: dataURL, w, h, src, type}} of full-resolution originals')
    ap.add_argument('--suspended', default='', help='comma-separated @handles that X has suspended (checked on x.com)')
    a = ap.parse_args()
    R = a.repo
    if a.images or a.suspended or a.originals:
        reg = load(os.path.join(R, 'data/registry.json'), None)
        if a.originals:
            orig = json.load(open(a.originals))
            os.makedirs(os.path.join(R, 'creatives/full'), exist_ok=True)
            for c in reg['creatives']:
                o = orig.get(c['id'])
                if o and not c.get('redacted'):
                    ext = 'png' if 'png' in (o.get('type') or '') else 'jpg'
                    rel = f"creatives/full/{c['id']}.{ext}"
                    with open(os.path.join(R, rel), 'wb') as f:
                        f.write(base64.b64decode(o['data'].split(',', 1)[1]))
                    c.update({'full': rel, 'w': o.get('w'), 'h': o.get('h'), 'src': o.get('src')})
            save(os.path.join(R, 'data/registry.json'), reg)
        acc = load(os.path.join(R, 'data/accounts.json'), {'suspended': []})
        if a.suspended:
            acc['suspended'] = sorted(set(acc['suspended']) | {x.strip().lstrip('@') for x in a.suspended.split(',') if x.strip()})
            acc['checked'] = load(os.path.join(R, 'data/pulls.json'), [{}])[-1].get('date')
            save(os.path.join(R, 'data/accounts.json'), acc)
        if a.images:
            imgs = json.load(open(a.images))
            for c in reg['creatives']:
                if c['id'] in imgs and not c.get('redacted'):
                    raw = base64.b64decode(imgs[c['id']]['data'].split(',', 1)[1])
                    rel = f"creatives/{c['id']}.jpg"
                    with open(os.path.join(R, rel), 'wb') as f:
                        f.write(raw)
                    c['img'] = rel
                    c['recoveredFrom'] = imgs[c['id']].get('src')
            save(os.path.join(R, 'data/registry.json'), reg)
        if not a.bundle:
            a.rebuild = True
    if a.rebuild or a.redact:
        reg = load(os.path.join(R, 'data/registry.json'), None)
        if reg and a.redact:
            ids = {x.strip() for x in a.redact.split(',') if x.strip()}
            for c in reg['creatives']:
                if c['id'] in ids:
                    c['redacted'] = True
        if reg and (a.rebuild or not a.bundle):
            build_site(R, reg, load(os.path.join(R, 'data/ads.json'), {}), load(os.path.join(R, 'data/history.json'), {}), load(os.path.join(R, 'data/pulls.json'), []))
            return
        if reg:
            save(os.path.join(R, 'data/registry.json'), reg)
    if not a.bundle:
        sys.exit('bundle path required')
    bundle = json.load(open(a.bundle))
    as_of = bundle['asOf']

    # normalise v1 -> v2
    if bundle.get('version') != 2:
        media, ad_media, preferred = {}, {}, {}
        for c in bundle['creatives']:
            if c.get('hash'):
                media[c['id']] = {k: c.get(k) for k in ('hash', 'fmt', 'video', 'card', 'data')}
        for ad_id, cid in bundle['adCreative'].items():
            if cid in media:
                ad_media[ad_id] = cid
            preferred[ad_id] = cid
        bundle = {'version': 2, 'asOf': as_of, 'ads': bundle['ads'], 'media': media, 'adMedia': ad_media, 'preferred': preferred}

    reg = load(os.path.join(R, 'data/registry.json'), {'next': 1, 'creatives': []})
    ads_store = load(os.path.join(R, 'data/ads.json'), {})
    history = load(os.path.join(R, 'data/history.json'), {})
    pulls = load(os.path.join(R, 'data/pulls.json'), [])
    taken = {c['id'] for c in reg['creatives']}

    def new_id(pref=None):
        if pref and pref not in taken:
            cid = pref
            n = int(re.sub(r'\D', '', pref) or 0)
            reg['next'] = max(reg['next'], n + 1)
        else:
            cid = f"c{reg['next']}"
            while cid in taken:
                reg['next'] += 1
                cid = f"c{reg['next']}"
            reg['next'] += 1
        taken.add(cid)
        return cid

    os.makedirs(os.path.join(R, 'creatives'), exist_ok=True)
    media_to_cid, new_creatives = {}, []
    by_hash = [c for c in reg['creatives'] if c.get('hash')]
    by_text = {c['tkey']: c for c in reg['creatives'] if 'tkey' in c}

    def creative_for(ad):
        ad_id = ad['adId']
        key = bundle['adMedia'].get(ad_id)
        pref = bundle.get('preferred', {}).get(ad_id)
        if key:
            if key in media_to_cid:
                return media_to_cid[key]
            m = bundle['media'][key]
            fmt = m.get('fmt') or ad.get('format') or 'IMAGE'
            match = next((c for c in by_hash if c['fmt'] == fmt and ham(c['hash'], m['hash']) <= HAMMING_MAX), None)
            if match:
                cid = match['id']
                if not match.get('img') and m.get('data') and not match.get('redacted'):
                    match['img'] = write_img(cid, m['data'])
            else:
                cid = new_id(pref)
                c = {'id': cid, 'hash': m['hash'], 'fmt': fmt, 'video': bool(m.get('video')), 'card': m.get('card'),
                     'img': write_img(cid, m['data']) if m.get('data') else None, 'redacted': False, 'firstSeen': as_of}
                reg['creatives'].append(c); by_hash.append(c); new_creatives.append(cid)
            media_to_cid[key] = cid
            return cid
        fmt = ad.get('format') or 'DELETED'
        tk = 'deleted:' if fmt == 'DELETED' or ad.get('status') == 'AD_DELETED' and not (ad.get('post') or {}).get('text') else text_key(ad.get('post'))
        if tk in by_text:
            return by_text[tk]['id']
        cid = new_id(pref)
        c = {'id': cid, 'tkey': tk, 'fmt': 'DELETED' if tk == 'deleted:' else fmt, 'video': False,
             'card': None, 'img': None, 'redacted': False, 'firstSeen': as_of}
        reg['creatives'].append(c); by_text[tk] = c; new_creatives.append(cid)
        return cid

    def write_img(cid, data_url):
        raw = base64.b64decode(data_url.split(',', 1)[1])
        rel = f'creatives/{cid}.jpg'
        with open(os.path.join(R, rel), 'wb') as f:
            f.write(raw)
        return rel

    new_ads = 0
    for ad in bundle['ads']:
        ad_id = ad['adId']
        cid = creative_for(ad)
        prev = ads_store.get(ad_id)
        if not prev:
            new_ads += 1
        rec = dict(ad)
        rec['_cr'] = cid
        rec['_firstSeen'] = prev.get('_firstSeen', as_of) if prev else as_of
        rec['_lastSeen'] = as_of
        ads_store[ad_id] = rec
        h = [x for x in history.get(ad_id, []) if x[0] != as_of]
        h.append([as_of, ad.get('impressions') or 0, ad.get('reach') or 0, ad.get('status')])
        history[ad_id] = h

    pulls = [p for p in pulls if p['date'] != as_of]
    pulls.append({'date': as_of, 'ads': len(bundle['ads']), 'newAds': new_ads, 'newCreatives': len(new_creatives)})
    pulls.sort(key=lambda p: p['date'])

    save(os.path.join(R, 'data/registry.json'), reg)
    save(os.path.join(R, 'data/ads.json'), ads_store, compact=True)
    save(os.path.join(R, 'data/history.json'), history, compact=True)
    save(os.path.join(R, 'data/pulls.json'), pulls)

    if a.redact:
        ids = {x.strip() for x in a.redact.split(',') if x.strip()}
        for c in reg['creatives']:
            if c['id'] in ids:
                c['redacted'] = True
    build_site(R, reg, ads_store, history, pulls)
    print(f'pull {as_of}: {len(bundle["ads"])} ads in bundle, {new_ads} new ads, {len(new_creatives)} new creatives {new_creatives}')
    print(f'store: {len(ads_store)} ads, {len(reg["creatives"])} creatives')
    if new_creatives:
        print('REVIEW new creative images before publishing (public figures -> set "redacted": true in data/registry.json and rerun build):')
        print('  ' + ' '.join(f'creatives/{c}.jpg' for c in new_creatives if os.path.exists(os.path.join(R, f'creatives/{c}.jpg'))))


def build_site(R, reg, ads_store, history, pulls):
    crs = {c['id']: c for c in reg['creatives']}
    out_ads = []
    for ad_id, a in ads_store.items():
        post = a.get('post') or {}
        text = clean_text(post)
        ls = [l.strip() for l in text.split('\n') if l.strip()]
        body = [l for l in ls if not is_link(l)]
        out_ads.append({
            'id': ad_id, 'adv': a['advertiserScreenName'], 'advName': a['advertiserName'],
            'payer': a.get('payerName') or '', 'brand': a.get('brandName') or '',
            'fmt': a.get('format') or 'DELETED', 'status': a['status'],
            'start': a.get('scheduledStart') or a.get('firstImpressionDate'), 'end': a.get('scheduledEnd'),
            'first': a.get('firstImpressionDate'), 'last': a.get('lastImpressionDate') or a.get('firstImpressionDate'),
            'imp': a.get('impressions') or 0, 'reach': a.get('reach') or 0, 'cr': a['_cr'],
            'text': text, 'hook': ls[0] if ls else '', 'cta': body[-1] if len(body) > 1 else '', 'lp': landing(post),
            'del': [[d['country'], d['impressions'], d['reach']] for d in (a.get('delivery') or [])],
            'tgt': tgt_list(a.get('targeting')),
            'fs': a['_firstSeen'], 'ls': a['_lastSeen'],
            'url': link_info(post)[0], 'lpv': link_info(post)[1], 'agc': link_info(post)[2],
            'h': [[x[0], x[1]] for x in history.get(ad_id, [])],
        })
    best = {}
    for x in out_ads:
        if x['cr'] not in best or x['imp'] > best[x['cr']]['imp']:
            best[x['cr']] = x
    used = {x['cr'] for x in out_ads}
    creatives = []
    for cid in used:
        c = crs[cid]
        b = best[cid]
        img = None if c.get('redacted') else c.get('img')
        if img and not os.path.exists(os.path.join(R, img)):
            img = None
        full = None if c.get('redacted') else c.get('full')
        if full and not os.path.exists(os.path.join(R, full)):
            full = None
        creatives.append({'id': cid, 'img': img, 'full': full, 'w': c.get('w') if full else None, 'h': c.get('h') if full else None, 'fmt': c['fmt'], 'video': c.get('video', False), 'card': c.get('card'),
                          'redacted': bool(c.get('redacted')), 'mock': bool(c.get('mock')), 'text': b['text'], 'hook': b['hook'], 'firstSeen': c.get('firstSeen')})
    # redacted images must not ship
    for c in reg['creatives']:
        for k in ('img', 'full'):
            if c.get('redacted') and c.get(k) and os.path.exists(os.path.join(R, c[k])):
                os.remove(os.path.join(R, c[k]))
                c[k] = None
    suspended = set(load(os.path.join(R, 'data/accounts.json'), {'suspended': []}).get('suspended', []))
    for c in creatives:
        if not c['img'] and not c['redacted'] and c['fmt'] in ('IMAGE', 'VIDEO'):
            advs = {x['adv'] for x in out_ads if x['cr'] == c['id']}
            if advs and advs <= suspended:
                c['mediaNote'] = 'suspended'
    codes = {d[0] for x in out_ads for d in x['del']}
    starts = [x['start'] for x in out_ads if x['start']]
    lasts = [x['last'] for x in out_ads if x['last']]
    data = {'asOf': pulls[-1]['date'], 'pulls': pulls, 'query': 'explee', 'suspended': sorted(suspended),
            'period': {'from': min(starts) if starts else None, 'to': max(lasts) if lasts else None},
            'countries': {k: CN.get(k, k) for k in codes}, 'creatives': sorted(creatives, key=lambda c: int(re.sub(r'\D', '', c['id']) or 0)),
            'ads': out_ads}
    save(os.path.join(R, 'data.json'), data, compact=True)
    save(os.path.join(R, 'data/registry.json'), reg)
    build_downloads(R, data)
    print('data.json:', len(out_ads), 'ads,', len(creatives), 'creatives, period', data['period'], 'impressions', sum(x['imp'] for x in out_ads))


BASE_CPM = {'BR': .8}
for _c in 'DE FR NL BE AT IE LU DK SE FI'.split(): BASE_CPM[_c] = 3.0
for _c in 'ES IT PT GR CY MT'.split(): BASE_CPM[_c] = 1.8
for _c in 'PL CZ SK HU RO BG HR SI EE LV LT'.split(): BASE_CPM[_c] = 1.2


def spend(ad):
    return sum(i * BASE_CPM.get(c, 3.0) / 1000 for c, i, r in ad['del'])


def build_downloads(R, data):
    """Ranked creatives ZIP plus CSV files in downloads/."""
    os.makedirs(os.path.join(R, 'downloads'), exist_ok=True)
    ads, CN = data['ads'], data['countries']
    susp = set(data.get('suspended', []))
    repo = lambda i: f'https://ads.x.com/ads-repository/ads/{i}'
    post = lambda a: '' if a['adv'] in susp else f"https://x.com/{a['adv']}/status/{a['id']}"
    by = {}
    for a in ads:
        by.setdefault(a['cr'], []).append(a)
    rows = []
    for c in data['creatives']:
        L = sorted(by.get(c['id'], []), key=lambda a: -a['imp'])
        if not L:
            continue
        imp = sum(a['imp'] for a in L)
        ctry = {}
        for a in L:
            for cc, i, r in a['del']:
                ctry[cc] = ctry.get(cc, 0) + i
        firsts = [a['first'] for a in L if a['first']]
        rows.append({'creative_id': c['id'], 'format': c['fmt'], 'impressions': imp, 'unique_users_summed': sum(a['reach'] for a in L),
                     'est_spend_usd_base': round(sum(spend(a) for a in L), 2), 'ads': len(L), 'live_ads': sum(a['status'] == 'ACTIVE' for a in L),
                     'impressions_per_ad': round(imp / len(L)), 'accounts': ' '.join(sorted({'@' + a['adv'] for a in L})),
                     'first_impression': min(firsts) if firsts else '', 'last_impression': max(a['last'] or '' for a in L),
                     'top_countries': '; '.join(f'{CN.get(k, k)} {v}' for k, v in sorted(ctry.items(), key=lambda x: -x[1])[:5]),
                     'hook': c['hook'], 'copy': c['text'], 'image_file': '', 'top_ad_repository': repo(L[0]['id']), 'top_ad_post': post(L[0]),
                     'all_ad_ids': ' '.join(a['id'] for a in L), '_img': c.get('full') or c.get('img'), 'note': 'image hidden (well-known person)' if c.get('redacted') else ('account suspended by X' if c.get('mediaNote') else '')})
    rows.sort(key=lambda r: -r['impressions'])
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, 'w', zipfile.ZIP_STORED) as z:
        for rank, r in enumerate(rows, 1):
            r['rank'] = rank
            if r['_img']:
                ext = os.path.splitext(r['_img'])[1]
                name = f"{rank:03d}_{r['creative_id']}_{r['impressions']}impr{ext}"
                r['image_file'] = name
                z.write(os.path.join(R, r['_img']), name)
        cols = ['rank', 'creative_id', 'format', 'impressions', 'unique_users_summed', 'est_spend_usd_base', 'ads', 'live_ads', 'impressions_per_ad',
                'accounts', 'first_impression', 'last_impression', 'top_countries', 'hook', 'copy', 'image_file', 'top_ad_repository', 'top_ad_post', 'all_ad_ids', 'note']
        cbuf = io.StringIO(); w = csv.DictWriter(cbuf, cols, extrasaction='ignore'); w.writeheader(); w.writerows(rows)
        z.writestr('creatives_ranking.csv', '\ufeff' + cbuf.getvalue())
        z.writestr('README.txt', f"Explee ads in the X Ads Repository, period {data['period']['from']} to {data['period']['to']}, pulled {data['asOf']}.\n"
                   "Files are ranked by total impressions (EU + Brazil delivery). See creatives_ranking.csv for metrics and links.\n")
    open(os.path.join(R, 'downloads/explee_creatives_ranked.zip'), 'wb').write(zbuf.getvalue())
    with open(os.path.join(R, 'downloads/explee_creatives_ranking.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, cols, extrasaction='ignore'); w.writeheader(); w.writerows(rows)
    acols = ['library_id', 'creative_id', 'creative_rank', 'account', 'paid_by', 'brand', 'format', 'status', 'scheduled_start', 'first_impression', 'last_impression',
             'impressions', 'unique_users', 'est_spend_usd_base', 'countries', 'top_countries', 'hook', 'cta', 'landing_page', 'targeting', 'copy',
             'repository_url', 'post_url', 'first_seen_pull', 'last_seen_pull']
    rank = {r['creative_id']: r['rank'] for r in rows}
    with open(os.path.join(R, 'downloads/explee_x_ads.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, acols); w.writeheader()
        for a in sorted(ads, key=lambda a: -a['imp']):
            w.writerow({'library_id': a['id'], 'creative_id': a['cr'], 'creative_rank': rank.get(a['cr'], ''), 'account': '@' + a['adv'], 'paid_by': a['payer'],
                        'brand': a['brand'], 'format': a['fmt'], 'status': a['status'], 'scheduled_start': a['start'], 'first_impression': a['first'],
                        'last_impression': a['last'], 'impressions': a['imp'], 'unique_users': a['reach'], 'est_spend_usd_base': round(spend(a), 2),
                        'countries': len(a['del']), 'top_countries': '; '.join(f'{CN.get(c, c)} {i}' for c, i, r in sorted(a['del'], key=lambda x: -x[1])[:5]),
                        'hook': a['hook'], 'cta': a['cta'], 'landing_page': a['lp'] or '', 'targeting': '; '.join(a['tgt']), 'copy': a['text'],
                        'repository_url': repo(a['id']), 'post_url': post(a), 'first_seen_pull': a['fs'], 'last_seen_pull': a['ls']})
    print('downloads: zip', round(len(zbuf.getvalue()) / 1e6, 1), 'MB,', sum(1 for r in rows if r['image_file']), 'images')


if __name__ == '__main__':
    main()
