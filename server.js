const http = require('http');
const fs = require('fs');
const path = require('path');

const ROOT = __dirname;
const PORT = process.env.PORT || 3000;
const TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.jpg': 'image/jpeg',
  '.png': 'image/png',
  '.ico': 'image/x-icon'
};
const PUBLIC = new Set(['.html', '.json', '.jpg', '.png', '.ico']);

// Link previews (Telegram, Slack, etc.) per language
const META = {
  ru: {
    title: 'Реклама Explee в X: аналитика',
    desc: 'Все объявления Explee из X Ads Repository: лучшие креативы, страны, тексты и аккаунты.'
  },
  en: {
    title: 'Explee X Ads Portal',
    desc: 'Every Explee ad in the X Ads Repository: top creatives, countries, messaging and accounts.'
  }
};
const INDEX = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
const pageFor = lang => {
  const m = META[lang];
  return INDEX
    .replace('<html lang="ru">', `<html lang="${lang}">`)
    .replace('<title>Explee X Ads Portal</title>', `<title>${m.title}</title>`)
    .replace('<meta property="og:title" content="Explee X Ads Portal">', `<meta property="og:title" content="${m.title}">`)
    .replace(/<meta property="og:description" content="[^"]*">/, `<meta property="og:description" content="${m.desc}">`);
};
const PAGES = { ru: pageFor('ru'), en: pageFor('en') };

http.createServer((req, res) => {
  let p;
  try { p = decodeURIComponent(new URL(req.url, 'http://x').pathname); } catch { res.writeHead(400); return res.end('Bad request'); }

  // /ru, /en (and /ru/, /en/) open the portal in that language
  const lm = p.match(/^\/(ru|en)(\/.*)?$/);
  let lang = null;
  if (lm) { lang = lm[1]; p = lm[2] || '/'; }

  if (p === '/' || p === '' || p === '/index.html') {
    res.writeHead(200, { 'Content-Type': TYPES['.html'], 'Cache-Control': 'no-cache' });
    return res.end(PAGES[lang || 'en']);
  }

  const file = path.normalize(path.join(ROOT, p));
  const ext = path.extname(file);
  if (!file.startsWith(ROOT + path.sep) || !PUBLIC.has(ext) || path.basename(file) === 'package.json') {
    res.writeHead(404); return res.end('Not found');
  }
  fs.readFile(file, (err, buf) => {
    if (err) { res.writeHead(404); return res.end('Not found'); }
    res.writeHead(200, {
      'Content-Type': TYPES[ext] || 'application/octet-stream',
      'Cache-Control': ext === '.json' ? 'no-cache' : 'public, max-age=604800'
    });
    res.end(buf);
  });
}).listen(PORT, () => console.log('Explee X Ads Portal listening on port ' + PORT));
