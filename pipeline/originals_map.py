#!/usr/bin/env python3
"""Print {creativeId: [adIds by impressions]} for image/video creatives that have no full-resolution original yet.
Pass the output to XR.originals(...) in the ads.x.com tab, then: python3 -I pipeline/merge.py --originals <downloaded json>"""
import json, os, sys
R = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
d = json.load(open(os.path.join(R, 'data.json')))
m = {}
for c in d['creatives']:
    if c['img'] and not c.get('full') and not c.get('redacted'):
        m[c['id']] = [a['id'] for a in sorted((a for a in d['ads'] if a['cr'] == c['id']), key=lambda a: -a['imp'])][:6]
print(json.dumps(m, separators=(',', ':')))
