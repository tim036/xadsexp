/*
  Explee X Ads collector: run inside a browser tab opened on
  https://ads.x.com/ads-repository?q=explee  (same origin is required).

  1) Paste this whole file into the page (or run it via a JS tool). It defines window.XR.
  2) XR.start({ query: 'explee', skip: [...ids] })   // skip = frozen ads from pipeline/skiplist.py (optional)
       Runs in the background: collects every Library ID from the search pages, then reads each
       ad's detail record slowly (about 2.5 s per ad, with back-off on HTTP 429). Progress is kept
       in localStorage, so if the tab reloads just paste the file again and call XR.start() again.
  3) XR.status()                                      // poll until running === false
  4) await XR.bundle()                                // downloads creative images, dedupes them by dHash
  5) XR.download()                                    // saves explee-ads-bundle-YYYY-MM-DD.json to Downloads
  Then: python3 -I pipeline/merge.py ~/Downloads/explee-ads-bundle-YYYY-MM-DD.json
*/
(() => {
  const NS = 'xr2_';
  const ls = {
    get: k => { try { return JSON.parse(localStorage.getItem(NS + k)); } catch { return null; } },
    set: (k, v) => localStorage.setItem(NS + k, JSON.stringify(v)),
    del: k => localStorage.removeItem(NS + k),
    keys: () => Object.keys(localStorage).filter(k => k.startsWith(NS + 'ad_')).map(k => k.slice(NS.length + 3))
  };
  const sleep = ms => new Promise(r => setTimeout(r, ms));

  function extractAd(html) {
    const parts = [...html.matchAll(/self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)/g)].map(m => JSON.parse(m[1])).join('');
    const k = parts.indexOf('{"ad":{"adId"');
    if (k < 0) return null;
    let d = 0, inS = false, esc = false;
    for (let i = k; i < parts.length; i++) {
      const c = parts[i];
      if (inS) { if (esc) esc = false; else if (c === '\\') esc = true; else if (c === '"') inS = false; continue; }
      if (c === '"') inS = true; else if (c === '{') d++; else if (c === '}') { d--; if (d === 0) return JSON.parse(parts.slice(k, i + 1)).ad; }
    }
    return null;
  }

  async function get(url, tries = 8) {
    for (let a = 0; a < tries; a++) {
      const r = await fetch(url);
      if (r.status === 200) return await r.text();
      XR.log.push(r.status + ' ' + url);
      await sleep(20000 * (a + 1));
    }
    throw new Error('gave up on ' + url);
  }

  const XR = window.XR = {
    log: [], running: false,
    status() {
      const ids = ls.get('ids') || [];
      return { running: XR.running, phase: XR.phase, ids: ids.length, fetched: ls.keys().length, query: ls.get('query'), startedAt: ls.get('startedAt'), log: XR.log.slice(-5) };
    },
    reset() { ls.keys().forEach(id => ls.del('ad_' + id)); ['ids', 'query', 'startedAt', 'skip'].forEach(ls.del); },
    start({ query = 'explee', skip = [], fresh = false, delay = 2500 } = {}) {
      if (XR.running) return 'already running';
      const today = new Date().toLocaleDateString('en-CA');
      if (fresh || ls.get('query') !== query || ls.get('startedAt') !== today) { XR.reset(); ls.set('query', query); ls.set('startedAt', today); }
      ls.set('skip', skip);
      XR.running = true;
      (async () => {
        try {
          let ids = ls.get('ids');
          if (!ids || !ids.length) {
            XR.phase = 'search';
            const s = new Set();
            for (let p = 1; p < 500; p++) {
              const h = await get(`/ads-repository?q=${encodeURIComponent(query)}&page=${p}`);
              const found = [...h.matchAll(/adId\\?":\\?"(\d+)/g)].map(x => x[1]);
              const before = s.size; found.forEach(x => s.add(x));
              if (!found.length || s.size === before) break;
              await sleep(1200);
            }
            ids = [...s]; ls.set('ids', ids);
          }
          XR.phase = 'details';
          const skipSet = new Set(ls.get('skip') || []);
          for (const id of ids) {
            if (skipSet.has(id) || ls.get('ad_' + id)) continue;
            const ad = extractAd(await get('/ads-repository/ads/' + id));
            if (ad) ls.set('ad_' + id, ad); else XR.log.push('noparse ' + id);
            await sleep(delay);
          }
          XR.phase = 'done';
        } catch (e) { XR.log.push('ERR ' + e.message); XR.phase = 'error'; }
        XR.running = false;
      })();
      return 'started';
    },

    async bundle() {
      const ids = ls.get('ids') || [];
      const A = ids.map(id => ls.get('ad_' + id)).filter(Boolean);
      const loadImg = async url => { try { const b = await fetch(url, { mode: 'cors' }).then(r => { if (!r.ok) throw 0; return r.blob(); }); return await createImageBitmap(b); } catch { return null; } };
      const dhash = bm => { const c = new OffscreenCanvas(17, 16), x = c.getContext('2d'); x.drawImage(bm, 0, 0, 17, 16); const d = x.getImageData(0, 0, 17, 16).data; let bits = ''; for (let y = 0; y < 16; y++) for (let i = 0; i < 16; i++) { const p = (y * 17 + i) * 4, q = p + 4; bits += (d[p] * .3 + d[p + 1] * .59 + d[p + 2] * .11) > (d[q] * .3 + d[q + 1] * .59 + d[q + 2] * .11) ? '1' : '0'; } return bits; };
      const ham = (a, b) => { let n = 0; for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) n++; return n; };
      const toJpeg = async bm => { const s = Math.min(1, 560 / Math.max(bm.width, bm.height)); const c = new OffscreenCanvas(Math.round(bm.width * s), Math.round(bm.height * s)); c.getContext('2d').drawImage(bm, 0, 0, c.width, c.height); const b = await c.convertToBlob({ type: 'image/jpeg', quality: 0.8 }); return await new Promise(r => { const fr = new FileReader(); fr.onload = () => r(fr.result); fr.readAsDataURL(b); }); };
      const media = {}, adMedia = {}, cache = {}, ads = [];
      let n = 0;
      for (const a of A) {
        const p = a.post || {}, m = (p.media || [])[0];
        let url = null, video = false;
        if (m) { url = m.type === 'photo' ? m.url : (m.posterUrl || m.url); video = m.type !== 'photo'; }
        else if (p.card && p.card.bindingValues) { const bv = p.card.bindingValues; const im = bv.summary_photo_image_large || bv.photo_image_full_size_large || bv.thumbnail_image_large; if (im) url = im.image_value.url; }
        if (url) {
          if (!(url in cache)) { const bm = await loadImg(url.includes('card_img') ? url : url + (url.includes('?') ? '&' : '?') + 'name=small'); cache[url] = bm ? { hash: dhash(bm), bm } : null; }
          const h = cache[url];
          if (h) {
            let key = Object.keys(media).find(k => media[k].fmt === a.format && ham(media[k].hash, h.hash) <= 12);
            if (!key) { key = 'm' + (++n); media[key] = { hash: h.hash, fmt: a.format, video, card: p.card?.bindingValues?.title?.string_value || null, data: await toJpeg(h.bm) }; }
            adMedia[a.adId] = key;
          }
        }
        ads.push({ adId: a.adId, advertiserScreenName: a.advertiserScreenName, advertiserName: a.advertiserName, payerName: a.payerName, brandName: a.brandName, format: a.format, status: a.status, scheduledStart: a.scheduledStart, scheduledEnd: a.scheduledEnd, firstImpressionDate: a.firstImpressionDate, lastImpressionDate: a.lastImpressionDate, impressions: a.impressions, reach: a.reach, delivery: a.delivery, targeting: a.targeting,
          post: { text: p.text, urls: (p.entities?.urls || []).map(u => ({ url: u.url, expanded: u.expanded_url, display: u.display_url })), cardDomain: p.card?.bindingValues?.domain?.string_value || null, landingUrl: p.landingUrl } });
      }
      XR._bundle = { version: 2, asOf: new Date().toLocaleDateString('en-CA'), query: ls.get('query'), ads, media, adMedia, skipped: (ls.get('skip') || []).length };
      return { ads: ads.length, idsListed: ids.length, mediaWithImage: Object.keys(media).length, sizeMB: +(JSON.stringify(XR._bundle).length / 1e6).toFixed(2) };
    },

    // Full-resolution originals for creatives that do not have one yet.
    // map = output of `python3 -I pipeline/originals_map.py` ({creativeId: [adIds]}); call after XR.start() finished.
    async originals(map) {
      const toData = b => new Promise(r => { const fr = new FileReader(); fr.onload = () => r(fr.result); fr.readAsDataURL(b); });
      const tryUrl = async u => { try { const r = await fetch(u, { mode: 'cors' }); if (!r.ok) return null; const b = await r.blob(); const bm = await createImageBitmap(b); return { data: await toData(b), w: bm.width, h: bm.height, src: u, type: b.type }; } catch { return null; } };
      const out = {}, miss = [];
      for (const [cid, ids] of Object.entries(map)) {
        let got = null;
        for (const id of ids) {
          const a = ls.get('ad_' + id); const m = a && (a.post?.media || [])[0]; if (!m) continue;
          const base = m.type === 'photo' ? m.url : (m.posterUrl || m.url); if (!base) continue;
          got = await tryUrl(base + (base.includes('?') ? '&' : '?') + 'name=large') || await tryUrl(base); if (got) break;
        }
        if (got) out[cid] = got; else miss.push(cid);
      }
      const blob = new Blob([JSON.stringify(out)], { type: 'application/json' });
      const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `explee-creative-originals-${new Date().toLocaleDateString('en-CA')}.json`;
      document.body.appendChild(a); a.click(); a.remove();
      return { saved: Object.keys(out).length, missing: miss };
    },

    download() {
      if (!XR._bundle) return 'run await XR.bundle() first';
      const blob = new Blob([JSON.stringify(XR._bundle)], { type: 'application/json' });
      const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `explee-ads-bundle-${XR._bundle.asOf}.json`;
      document.body.appendChild(a); a.click(); a.remove();
      return a.download;
    }
  };
  return 'XR ready: XR.start(), XR.status(), await XR.bundle(), XR.download()';
})();
