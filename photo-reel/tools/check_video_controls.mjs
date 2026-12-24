import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { startServer } from './serve.mjs';
const server=await startServer('../site');
const browser=await chromium.launch();
try {
  const page=await browser.newPage({viewport:{width:390,height:800},reducedMotion:'reduce'});
  await page.goto(server.url);
  const videos=await page.locator('video').count();
  await page.waitForFunction(()=>[...document.querySelectorAll('.g-play')].every(b=>!b.hidden));
  assert.equal(await page.locator('video[src]').count(),0);
  for (const selector of ['video[data-video="g-amazon"]','video.wide-video']) {
    const video=page.locator(selector).first();
    const button=video.locator('..').locator('.g-play');
    assert.equal(await video.evaluate(v=>v.paused),true);
    await button.click();
    await page.waitForFunction(s=>{const v=document.querySelector(s);return !v.paused&&v.readyState>=2},selector);
    assert.match(await button.getAttribute('aria-label'),/\u4e00\u6642\u505c\u6b62$/);
    await button.press('Space');
    await page.waitForFunction(s=>document.querySelector(s).paused,selector);
    assert.match(await button.getAttribute('aria-label'),/\u518d\u751f$/);
    console.log(selector+' play, keyboard pause: PASS');
  }
  console.log(videos+' videos, reduced motion prevents initial load: PASS');
} finally { await browser.close(); await server.close(); }
