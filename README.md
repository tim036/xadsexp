# Explee X Ads Portal

Analytics portal for every Explee ad in the [X Ads Repository](https://ads.x.com/ads-repository?q=explee):
creative leaderboard, countries, top creative per country, messaging, accounts, all ads, estimated spend.
RU/EN, shareable as `/ru` and `/en`.

Live: https://xadsexp-production.up.railway.app/ru · https://xadsexp-production.up.railway.app/en

## Files

| Path | What it is |
|---|---|
| `index.html` | The whole site (HTML, CSS, JS). Reads `data.json`. |
| `data.json` | Built by `pipeline/merge.py`. The only data file the site loads. |
| `creatives/*.jpg` | Creative previews (max 560 px), named by stable creative ID. |
| `creatives/mock/*`, `creatives/cards/*` | Rendered post mockups for text ads, and the link card images they use. |
| `creatives/full/*` | Full-resolution originals (downloadable from the site). |
| `downloads/` | Ranked ZIP of all creatives with a CSV inside, creatives ranking CSV, all ads CSV. Rebuilt on every merge. |
| `server.js` | Zero-dependency Node server for Railway (`npm start`). Serves `/`, `/ru`, `/en`, `data.json`, `creatives/`. |
| `data/ads.json` | Every ad ever seen, latest record from the repository. |
| `data/history.json` | Impressions, reach and status of each ad at every pull. |
| `data/registry.json` | Creative IDs with their image hash or copy key. Keeps IDs stable between pulls. `"redacted": true` hides an image. |
| `data/accounts.json` | Accounts X has suspended (their posts and images are gone). |
| `data/pulls.json` | One entry per pull: date, ads found, new ads, new creatives. |
| `pipeline/collect_in_browser.js` | Collector that runs inside a browser tab on ads.x.com. |
| `pipeline/merge.py` | Merges a collector bundle into `data/` and rebuilds `data.json`. |
| `pipeline/skiplist.py` | Lists frozen ads (ended, no impressions for 3+ days) so the next pull skips them. |

## Updating the data (weekly)

The repository is behind Cloudflare and only works from a real browser, so collection happens in a browser tab.
Each detail page is read about every 2.5 s; a full pull of ~370 ads takes ~20 min, a pull with the skip list
only re-reads active and recent ads.

1. `python3 -I pipeline/skiplist.py > /tmp/skip.json` (optional, makes the pull faster).
2. Open `https://ads.x.com/ads-repository?q=explee` in a browser tab. Do not navigate that tab while collecting.
3. Run the contents of `pipeline/collect_in_browser.js` in the tab, then `XR.start({query:'explee', skip:<contents of skip.json>})`.
4. Poll `XR.status()` until `running` is `false` and `phase` is `done`.
5. `await XR.bundle()` then `XR.download()` saves `explee-ads-bundle-YYYY-MM-DD.json` to Downloads.
6. `python3 -I pipeline/merge.py ~/Downloads/explee-ads-bundle-YYYY-MM-DD.json`
7. Review the new creative images it lists. Any image built on a photo of a well-known person:
   `python3 -I pipeline/merge.py --redact c140,c141 --rebuild`
8. Full-resolution originals for new creatives: `python3 -I pipeline/originals_map.py`, pass its output to
   `await XR.originals(<map>)` in the same ads.x.com tab, then `python3 -I pipeline/merge.py --originals ~/Downloads/explee-creative-originals-YYYY-MM-DD.json`.
   Every merge also rebuilds `downloads/` (ranked ZIP of creatives, rankings CSV, all-ads CSV).
9. Text-only ads: `python3 -I pipeline/mockups.py` renders a downloadable post mockup (copy + link card) for every new
   text creative. Link card images come from live posts on x.com (the repository's card URLs expire); if a new landing
   page appears, grab its card image URL from one live post and pass `--cards <json>` (see the script's docstring).
10. Missing images: for image or video creatives without a picture, open one of their posts on x.com in the browser.
   If the account is suspended, record it: `python3 -I pipeline/merge.py --suspended handle1,handle2`.
   If the post is live, grab the post's media URL, save `{creativeId: {data: <jpeg data URL>, src}}` to a JSON file
   from an ads.x.com tab (x.com blocks downloads), then `python3 -I pipeline/merge.py --images that.json`.
11. Check locally: `PORT=4568 node server.js` and open http://localhost:4568/ru
12. Commit and push to `main`, then in Railway run **Deploy latest commit** (Cmd+K) on the `xadsexp` service.
   Railway's GitHub app has no access to this repo, so pushes do not deploy by themselves.

Merging never deletes anything: ads that vanish from search keep their last record, and the site shows
growth since the previous pull (KPI deltas, "New since last update" filter, per-ad history).

## Spend estimates

The repository has no spend. The site multiplies each country's impressions by an assumed CPM per market group
(Brazil $0.80, Western and Nordic EU $3.00, Southern EU $1.80, Central and Eastern EU $1.20 in the base case),
editable on the **Cost model** tab, with Low and High presets. Defaults live in `PRESETS` in `index.html`.

## Caveats

* Delivery (impressions, unique users) is reported only for EU countries and Brazil.
* Unique users is X's per-ad estimate; summing across ads double-counts people.
* Creatives are grouped by perceptual hash of the image (Hamming distance <= 12) or by identical copy for text posts.
