// Lighthouse (mobile) for every page. Fails below thresholds.
// performance >= 0.80 (target 0.90), accessibility / best-practices / seo >= 0.90.
// SEO is not enforced on noindex pages (they fail the crawlable audit by design).
import lighthouse from 'lighthouse';
import * as chromeLauncher from 'chrome-launcher';
import { chromium } from 'playwright';
import fs from 'node:fs';
import { startServer, listPages } from './serve.mjs';

const site = process.argv[2] || '../site';
const MIN = { performance: 0.8, accessibility: 0.9, 'best-practices': 0.9, seo: 0.9 };
const TARGET_PERF = 0.9;
const outDir = 'reports/lighthouse';
fs.mkdirSync(outDir, { recursive: true });

const server = await startServer(site);
const chrome = await chromeLauncher.launch({ chromePath: chromium.executablePath(), chromeFlags: ['--headless=new', '--no-sandbox'] });
const errors = [];
const rows = [];
try {
  for (const pagePath of listPages(site)) {
    const url = server.url + pagePath;
    const html = fs.readFileSync(`${site}${pagePath.endsWith('/') ? pagePath + 'index.html' : pagePath}`, 'utf8');
    const noindex = /<meta[^>]+name=["']robots["'][^>]+noindex/i.test(html);
    const result = await lighthouse(url, { port: chrome.port, output: 'html', logLevel: 'error', formFactor: 'mobile', screenEmulation: { mobile: true, width: 412, height: 823, deviceScaleFactor: 1.75, disabled: false } });
    const name = (pagePath.replace(/\//g, '_').replace(/^_|_$/g, '') || 'top');
    fs.writeFileSync(`${outDir}/${name}.html`, result.report);
    const scores = Object.fromEntries(Object.keys(MIN).map((k) => [k, result.lhr.categories[k]?.score ?? 0]));
    const a = result.lhr.audits;
    rows.push({ page: pagePath, ...scores, lcp: a['largest-contentful-paint']?.displayValue, cls: a['cumulative-layout-shift']?.displayValue, weight: a['total-byte-weight']?.displayValue });
    for (const [k, min] of Object.entries(MIN)) {
      if (k === 'seo' && noindex) continue;
      if (scores[k] < min) errors.push(`${pagePath}: ${k} ${Math.round(scores[k] * 100)} < ${Math.round(min * 100)}`);
    }
    if (scores.performance < TARGET_PERF) console.log(`WARN  ${pagePath}: performance ${Math.round(scores.performance * 100)}（目標 90）`);
  }
} finally {
  await chrome.kill();
  await server.close();
}
fs.writeFileSync(`${outDir}/summary.json`, JSON.stringify(rows, null, 2));
for (const r of rows) console.log(`INFO  ${r.page}: perf ${Math.round(r.performance * 100)} / a11y ${Math.round(r.accessibility * 100)} / bp ${Math.round(r['best-practices'] * 100)} / seo ${Math.round(r.seo * 100)} / LCP ${r.lcp} / CLS ${r.cls} / ${r.weight}`);
for (const e of errors) console.log('ERROR', e);
console.log(`lighthouse: ${rows.length} pages, ${errors.length} errors`);
process.exit(errors.length ? 1 : 0);
