const http = require('http');
const fs = require('fs');
const path = require('path');

const ROOT = __dirname;
const PORT = process.env.PORT || 3000;
const TYPES = { '.html': 'text/html; charset=utf-8', '.json': 'application/json; charset=utf-8', '.jpg': 'image/jpeg', '.png': 'image/png', '.zip': 'application/zip', '.csv': 'text/csv; charset=utf-8' };

// Link previews (Telegram, Slack, etc.) per language
const META = {
  ru: { title: 'Реклама Explee в X: аналитика', desc: 'Все объявления Explee из X Ads Repository: лучшие креативы, страны, тексты, аккаунты и оценка затрат.' },
  en: { title: 'Explee X Ads Portal', desc: 'Every Explee ad in the X Ads Repository: top creatives, countries, messaging, accounts and estimated spend.' }
};
const INDEX = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
const pageFor = lang => INDEX
  .replace('<html lang="ru">', `<html lang="${lang}">`)
  .replace('<title>Explee X Ads Portal</title>', `<title>${META[lang].title}</title>`)
  .replace('<meta property="og:title" content="Explee X Ads Portal">', `<meta property="og:title" content="${META[lang].title}">`)
  .replace(/<meta property="og:description" content="[^"]*">/, `<meta property="og:description" content="${META[lang].desc}">`);
const PAGES = { ru: pageFor('ru'), en: pageFor('en') };

http.createServer((req, res) => {
  let p;
  try { p = decodeURIComponent(new URL(req.url, 'http://x').pathname); } catch { res.writeHead(400); return res.end('Bad request'); }

  // /ru and /en open the portal in that language
  const lm = p.match(/^\/(ru|en)(\/.*)?$/);
  let lang = null;
  if (lm) { lang = lm[1]; p = lm[2] || '/'; }

  if (p === '/' || p === '' || p === '/index.html') {
    res.writeHead(200, { 'Content-Type': TYPES['.html'], 'Cache-Control': 'no-cache' });
    return res.end(PAGES[lang || 'en']);
  }

  // only the site's own files are public: data.json and creatives/*.jpg
  const ok = p === '/data.json' || /^\/creatives\/(full\/|mock\/|cards\/)?[\w-]+\.(jpg|png)$/.test(p) || /^\/downloads\/[\w-]+\.(zip|csv)$/.test(p);
  const file = path.normalize(path.join(ROOT, p));
  if (!ok || !file.startsWith(ROOT + path.sep)) { res.writeHead(404); return res.end('Not found'); }
  fs.readFile(file, (err, buf) => {
    if (err) { res.writeHead(404); return res.end('Not found'); }
    const ext = path.extname(file);
    const headers = { 'Content-Type': TYPES[ext], 'Cache-Control': ext === '.json' || p.startsWith('/downloads/') ? 'no-cache' : 'public, max-age=604800' };
    const dl = new URL(req.url, 'http://x').searchParams.get('dl');
    if (p.startsWith('/downloads/') || dl) headers['Content-Disposition'] = `attachment; filename="${(dl || path.basename(file)).replace(/[^\w.-]/g, '_')}"`;
    res.writeHead(200, headers);
    res.end(buf);
  });
}).listen(PORT, () => console.log('Explee X Ads Portal listening on port ' + PORT));
