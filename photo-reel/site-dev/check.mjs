// サイト制作部の検査: node check.mjs <site フォルダ>
import fs from "node:fs"; import path from "node:path";
const site = path.resolve(process.argv[2] || "../site");
const errs = [], warns = [];
const walk = d => fs.readdirSync(d, { withFileTypes: true }).flatMap(e => e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]);
const files = walk(site); const pages = files.filter(f => f.endsWith(".html"));
const rel = f => path.relative(site, f);
const grab = (s, name) => (s.match(new RegExp(`<!-- ===== ${name} [\\s\\S]*?<!-- ===== /${name} ===== -->`)) || [""])[0];
const idx = fs.readFileSync(path.join(site, "index.html"), "utf8");
const H = grab(idx, "HEADER"), F = grab(idx, "FOOTER");
if (!H || !F) errs.push("index.html にヘッダー/フッターの印がない");
const ids = new Set([...idx.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]));
for (const id of ["hero","before-after","gallery","features","pricing","flow","works","faq","contact"]) if (!ids.has(id)) errs.push(`セクション #${id} がない`);
const KNOWN_SERVER = ["/form/contact.php"]; // 受注・業務部が置くPHP（site 外で管理）
for (const p of pages) {
  const s = fs.readFileSync(p, "utf8"), r = rel(p);
  if (grab(s, "HEADER") !== H) errs.push(`${r}: ヘッダーが index と違う`);
  if (grab(s, "FOOTER") !== F) errs.push(`${r}: フッターが index と違う`);
  for (const [re, what] of [[/<html lang="ja">/, "lang=ja"], [/<title>[^<]+<\/title>/, "title"], [/name="description" content="[^"]+"/, "description"], [/rel="canonical"/, "canonical"], [/name="viewport"/, "viewport"], [/property="og:title"/, "OGP"]])
    if (!re.test(s)) errs.push(`${r}: ${what} がない`);
  for (const m of s.matchAll(/\s(?:href|src|poster|action|data-endpoint)="([^"]+)"/g)) {
    const u = m[1];
    if (/^(https?:|mailto:|tel:|javascript:)/.test(u)) continue;
    if (u.startsWith("#")) { if (r === "index.html" && u.length > 1 && !ids.has(u.slice(1))) errs.push(`${r}: アンカー ${u} がない`); continue; }
    const [pth, hash] = u.split("#");
    if (KNOWN_SERVER.includes(pth)) continue;
    let t = path.join(site, pth.startsWith("/") ? pth : path.join(path.dirname(r), pth));
    if (pth.endsWith("/")) t = path.join(t, "index.html");
    if (!fs.existsSync(t)) errs.push(`${r}: リンク切れ ${u}`);
    if (hash && (pth === "/" || pth === "") && !ids.has(hash)) errs.push(`${r}: アンカー #${hash} がない`);
  }
  if (/<script[^>]+src="https?:/.test(s) || /<link[^>]+rel="stylesheet"[^>]+href="https?:/.test(s)) errs.push(`${r}: 外部のCSS/JSを読んでいる`);
  for (const m of s.matchAll(/<video\b[^>]*>/g)) {
    const v = m[0];
    for (const need of ["poster=", "muted", "playsinline", 'preload="none"']) if (!v.includes(need)) errs.push(`${r}: video に ${need} がない`);
  }
}
const man = JSON.parse(fs.readFileSync(path.join(site, "media/samples/manifest.json"), "utf8"));
for (const n of man.videos || []) for (const ext of ["mp4", "jpg"]) {
  const f = path.join(site, "media/samples", `${n}.${ext}`);
  if (!fs.existsSync(f)) errs.push(`manifest の ${n}.${ext} がない`);
  else if (ext === "mp4" && fs.statSync(f).size > 4 * 1024 * 1024) errs.push(`${n}.mp4 が4MBを超えている`);
}
const used = new Set([...idx.matchAll(/data-video="([^"]+)"/g)].map(m => m[1]));
for (const n of used) if (!(man.videos || []).includes(n)) warns.push(`動画 ${n} はまだ無い（ポスター画像で表示）`);
const total = files.reduce((a, f) => a + fs.statSync(f).size, 0);
console.log(`ページ ${pages.length} / ファイル ${files.length} / 合計 ${(total/1024).toFixed(1)}KB`);
warns.forEach(w => console.log("注意:", w));
if (errs.length) { errs.forEach(e => console.log("NG:", e)); process.exit(1); }
console.log("OK: すべての検査に合格");
