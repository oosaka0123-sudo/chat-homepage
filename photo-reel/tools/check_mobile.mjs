// Mobile-width check: no horizontal overflow, no console errors, no failed requests.
// Saves screenshots to reports/mobile/. Usage: node check_mobile.mjs ../site
import { chromium } from 'playwright';
import fs from 'node:fs';
import { startServer, listPages } from './serve.mjs';

const site = process.argv[2] || '../site';
const WIDTHS = [320, 360, 375, 390, 430];
const outDir = 'reports/mobile';
fs.mkdirSync(outDir, { recursive: true });

const server = await startServer(site);
const browser = await chromium.launch();
const errors = [];
const summary = [];
try {
  for (const pagePath of listPages(site)) {
    for (const width of WIDTHS) {
      const ctx = await browser.newContext({ viewport: { width, height: 800 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'ja-JP' });
      const page = await ctx.newPage();
      const problems = [];
      page.on('console', (m) => { if (m.type() === 'error') problems.push(`console: ${m.text()}`); });
      page.on('pageerror', (e) => problems.push(`script error: ${e.message}`));
      page.on('response', (r) => { if (r.status() >= 400 && r.url().startsWith(server.url)) problems.push(`HTTP ${r.status()}: ${r.url().replace(server.url, '')}`); });
      await page.goto(server.url + pagePath, { waitUntil: 'load', timeout: 30000 });
      await page.waitForTimeout(500);
      const m = await page.evaluate(() => {
        const vw = document.documentElement.clientWidth;
        const wide = [...document.querySelectorAll('body *')]
          .filter((el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.right > vw + 1 && getComputedStyle(el).position !== 'fixed'; })
          .slice(0, 5).map((el) => `${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}${el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/).join('.') : ''}`);
        const small = [...document.querySelectorAll('a, button, input, select, textarea')]
          .filter((el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && (r.height < 24 || r.width < 24); }).length;
        return { scrollWidth: document.documentElement.scrollWidth, vw, wide, small };
      });
      if (m.scrollWidth > m.vw + 1) problems.push(`横にはみ出し (${m.scrollWidth}px > ${m.vw}px): ${m.wide.join(', ')}`);
      const name = `${(pagePath.replace(/\//g, '_') || '_').replace(/^_|_$/g, '') || 'top'}-${width}.png`;
      await page.screenshot({ path: `${outDir}/${name}`, fullPage: true });
      for (const p of problems) errors.push(`${pagePath} @${width}px: ${p}`);
      summary.push({ page: pagePath, width, scrollWidth: m.scrollWidth, smallTapTargets: m.small, problems });
      if (m.small) console.log(`WARN  ${pagePath} @${width}px: 24px未満のタップ領域 ${m.small} 個`);
      await ctx.close();
    }
  }
} finally {
  await browser.close();
  await server.close();
}
fs.writeFileSync(`${outDir}/summary.json`, JSON.stringify(summary, null, 2));
for (const e of errors) console.log('ERROR', e);
console.log(`mobile check: ${summary.length} renders, ${errors.length} errors`);
process.exit(errors.length ? 1 : 0);
