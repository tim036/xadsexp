#!/usr/bin/env python3
"""Print the Library IDs that do not need re-reading on the next pull, as a JSON array.

An ad is frozen when it is no longer active and its last impression is at least
3 days before the previous pull, so its numbers can no longer change. Passing
these IDs to XR.start({skip}) makes the next collection much faster; merge.py
keeps the stored record for every skipped ad.

Usage: python3 -I pipeline/skiplist.py [--repo .]
"""
import argparse, json, os
from datetime import date, timedelta

ap = argparse.ArgumentParser()
ap.add_argument('--repo', default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
R = ap.parse_args().repo
ads = json.load(open(os.path.join(R, 'data/ads.json')))
pulls = json.load(open(os.path.join(R, 'data/pulls.json')))
cutoff = (date.fromisoformat(pulls[-1]['date']) - timedelta(days=3)).isoformat()
skip = [i for i, a in ads.items() if a.get('status') != 'ACTIVE' and (a.get('lastImpressionDate') or '9') < cutoff]
print(json.dumps(skip))
