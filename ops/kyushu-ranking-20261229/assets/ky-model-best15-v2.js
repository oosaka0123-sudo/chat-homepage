const HOUR = 3600000;
const JST = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Tokyo', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const OBS_HOURS = ['07', '08', '09', '10'];
export function targetDate(now, day) {
  return JST.format(now + day * 24 * HOUR).slice(0, 10);
}
export function extract(id, json, date, now) {
  if (json?.id !== id || typeof json.retrieved !== 'string' ||
      !/(Z|[+-][0-9]{2}:[0-9]{2})$/.test(json.retrieved)) return null;
  const retrieved = Date.parse(json.retrieved);
  if (!Number.isFinite(retrieved) || retrieved > now || now - retrieved >= HOUR || targetDate(retrieved, 0) !== targetDate(now, 0)) return null;
  const {time, wave_height: height, wave_period: period} = json.marine?.hourly ?? {};
  if (![time, height, period].every(Array.isArray) ||
      time.length !== height.length || time.length !== period.length) return null;
  const samples = OBS_HOURS.map(hour => {
    const label = date + 'T' + hour + ':00';
    const i = time.indexOf(label);
    if (i < 0 || i !== time.lastIndexOf(label)) return null;
    const h = height[i], p = period[i];
    if (!(Number.isFinite(h) && h >= 0 && h <= 40 && Number.isFinite(p) && p >= 0 && p <= 60) ||
        (h > 0 && p === 0)) return null;
    return {h, p};
  });
  if (samples.includes(null)) return null;
  const avg = f => samples.reduce((n, sample) => n + f(sample), 0) / samples.length;
  return {id, retrieved, wave:avg(x=>x.h), period:avg(x=>x.p), strength:avg(x=>x.h*x.h*x.p)};
}
export function rank(ids, feeds, date, now) {
  if (ids.length !== 15 || new Set(ids).size !== 15) return {kind:'held', count:0};
  const rows = ids.map(id=>extract(id, feeds.get(id), date, now)).filter(Boolean);
  if (rows.length !== ids.length || new Set(rows.map(r=>r.retrieved)).size !== 1) return {kind:'held', count:rows.length};
  rows.sort((a,b) => b.strength-a.strength || ids.indexOf(a.id)-ids.indexOf(b.id));
  let place = 0;
  rows.forEach((row, i) => {
    if (!i || Math.abs(row.strength - rows[i-1].strength) > 1e-9) place = i+1;
    row.place = place;
  });
  return {kind:'ready', count:rows.length, rows, oldest:Math.min(...rows.map(r=>r.retrieved))};
}
function init(root) {
  const status = root.querySelector('[data-ky-status]');
  const list = root.querySelector('.spot-cards');
  const tabs = [...root.querySelectorAll('button[data-day]')];
  const cards = new Map([...list.querySelectorAll(':scope > .spot-card[data-ky-spot]')].map(el=>[el.dataset.kySpot, el]));
  const ids = [...cards.keys()];
  const feeds = new Map();
  let select = 0, started = false, pending = false, last = 0;
  let rendered = '';
  function update() {
    const now = Date.now();
    const date = targetDate(now, select);
    const prefix = date.slice(5).replace('-', '/') + ' 7〜10時（日本時間）';
    const result = rank(ids, feeds, date, now);
    const key = JSON.stringify([select, date, pending, result]);
    if (key === rendered) return;
    rendered = key;
    for (const card of cards.values()) card.querySelector('[data-ky-metrics]')?.remove();
    if (result.kind === 'held') {
      const focused = document.activeElement;
      for (const card of cards.values()) list.append(card);
      if (focused?.isConnected && list.contains(focused)) focused.focus({preventScroll:true});
      status.textContent = prefix + (pending ? '｜予報を確認中' :
        '｜参考順位は保留（鮮度・同一取得時刻を確認／有効な予報 ' + result.count + '/15地点）。下は順位ではありません。');
      return;
    }
    // Preserve original spot links and focus, and reorder the existing cards only.
    const focused = document.activeElement;
    for (const row of result.rows) {
      const card = cards.get(row.id);
      const box = document.createElement('span');
      box.className = 'ky-rank-metrics';
      box.setAttribute('data-ky-metrics', '');
      const badge = document.createElement('b');
      badge.className = 'ky-rank-number';
      badge.textContent = row.place + '位';
      const values = document.createElement('span');
      values.textContent = '沖合 ' + row.wave.toFixed(2) + 'm · 周期 ' + row.period.toFixed(1) + '秒';
      box.append(badge, values);
      card.firstElementChild.prepend(box);
      list.append(card);
    }
    if (focused?.isConnected && list.contains(focused)) focused.focus({preventScroll:true});
    status.textContent = prefix + '｜15地点の沖合モデル参考順位。取得 ' +
      JST.format(result.oldest).slice(5).replace('-', '/');
  }
  async function refresh() {
    if (pending || (last && Date.now()-last < 5*60000)) {update(); return;}
    started = true; pending = true; last = Date.now(); update();
    const next = new Map();
    const todo = [...ids];
    const stop = new AbortController();
    const timer = setTimeout(()=>stop.abort(), 10000);
    try {
      await Promise.all(Array.from({length:4}, async()=>{
        while (todo.length && !stop.signal.aborted) {
          const id = todo.shift();
          if (!/^[a-z]+$/.test(id)) continue;
          try {
            const url = new URL('./data/' + id + '.json', document.baseURI);
            const json = await (globalThis.ksForecast ? globalThis.ksForecast(id) :
              fetch(url, {cache:'no-store', signal:stop.signal}).then(res => res.ok ? res.json() : null));
            if (json) next.set(id, json);
          } catch {}
        }
      }));
    } finally {
      clearTimeout(timer);
      feeds.clear();
      for (const [key, value] of next) feeds.set(key, value);
      pending = false;
      update();
    }
  }
  tabs.forEach((button,index)=>button.addEventListener('click',()=>{
    select = index; tabs.forEach((btn,i)=>{
      btn.classList.toggle('is-active', i === index);
      btn.setAttribute('aria-pressed', String(i === index));
    });
    refresh();
  }));
  const details = root.closest('details');
  if (details) {
    details.addEventListener('toggle',()=>{if (details.open) refresh();});
    if (details.open) refresh();
  } else if ('IntersectionObserver' in window) {
    const watcher = new IntersectionObserver(([entry])=>{
      if (entry.isIntersecting) {watcher.disconnect();refresh();}
    },{rootMargin:'220px'});
    watcher.observe(root);
  } else refresh();
  document.addEventListener('visibilitychange',()=>{if (started && !document.hidden && (!details || details.open)) refresh();});
  setInterval(()=>{if (started && !document.hidden && (!details || details.open)) refresh();},30000);
}
if (typeof document !== 'undefined') {
  const root = document.querySelector('[data-ky-model-best15]');
  if (root) init(root);
}
