// サーフマップ：既存の data/<地点>.json だけを読む。外部の気象APIには接続しない。
const HOUR=3600000,LATE=2*HOUR,STOP=6*HOUR,AT='T09:00';
const JST=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Tokyo',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
export const targetDate=(now,day)=>JST.format(now+day*24*HOUR).slice(0,10);
// 沖合波高からの目安。岸の実サイズではない。
const SIZES=[[.3,'フラット〜スネ'],[.6,'スネ〜ヒザ'],[.9,'ヒザ〜モモ'],[1.2,'モモ〜コシ'],[1.5,'コシ〜ハラ'],[2,'ムネ〜カタ'],[Infinity,'アタマ以上']];
export const sizeLabel=h=>SIZES.find(([max])=>h<max)[1];
export const band=h=>h<.6?0:h<1.2?1:h<2?2:3;
const valid=(v,max)=>typeof v==='number'&&Number.isFinite(v)&&v>=0&&v<=max;
export function readSpot(id,json,date,now){
 const none={state:'missing'};
 if(json?.id!==id||typeof json.retrieved!=='string'||!/(Z|[+-]\d{2}:\d{2})$/.test(json.retrieved))return none;
 const at=Date.parse(json.retrieved);
 if(!Number.isFinite(at)||at>now+5*60000)return none;
 if(now-at>=STOP)return {state:'stopped',at};
 const pick=(feed,field)=>{const h=json[feed]?.hourly,i=Array.isArray(h?.time)?h.time.indexOf(date+AT):-1;return i<0||!Array.isArray(h[field])?null:h[field][i]};
 const wave=pick('marine','wave_height'),wind=pick('weather','wind_speed_10m');
 if(!valid(wave,40))return none;
 // 色とサイズの区分は、画面に出る小数1桁の値でそろえる
 return {state:'ok',at,wave:Math.round(wave*10)/10,wind:valid(wind,100)?wind:null};
}
export function summary(rows,now,pending=false){
 const ok=rows.filter(r=>r.state==='ok');
 if(!ok.length){
  if(pending)return {kind:'loading',text:'予報を読み込み中'};
  return rows.some(r=>r.state==='stopped')?{kind:'bad',text:'更新停止｜6時間以上前のため非表示'}:{kind:'bad',text:'未取得｜予報を読み込めません'};
 }
 const oldest=Math.min(...ok.map(r=>r.at)),time=JST.format(oldest).slice(11);
 if(ok.length<rows.length)return {kind:'late',text:'一部未取得｜'+ok.length+'/'+rows.length+'地点を表示中'};
 if(now-oldest>=LATE)return {kind:'late',text:'更新遅延｜'+time+' 取得のデータです'};
 return {kind:'ok',text:'取得 '+time+'（日本時間）'};
}
// 1地点の予報を読む。5分以内の再要求は同じ結果を返すので、BEST13と地図で取得は1回になる。
const TTL=5*60000;
export function feedCache(get,ttl=TTL){
 const jobs=new Map();
 return id=>{
  const old=jobs.get(id);
  if(old&&Date.now()-old.at<ttl)return old.job;
  const entry={at:Date.now(),job:Promise.resolve().then(()=>get(id)).catch(()=>null).then(json=>{if(!json&&jobs.get(id)===entry)jobs.delete(id);return json??null})};
  jobs.set(id,entry);return entry.job;
 };
}
async function fetchSpot(id,base){
 const stop=new AbortController(),timer=setTimeout(()=>stop.abort(),10000);
 try{const r=await fetch(new URL(base+'data/'+id+'.json',document.baseURI),{cache:'no-cache',signal:stop.signal});return r.ok?await r.json():null}finally{clearTimeout(timer)}
}
async function loadFeeds(ids,read){
 const feeds=new Map(),todo=[...ids];
 await Promise.all(Array.from({length:4},async()=>{while(todo.length){const id=todo.shift(),json=await read(id);if(json)feeds.set(id,json)}}));
 return feeds;
}
function init(root){
 const base=root.dataset.base,read=globalThis.ksForecast??=feedCache(id=>fetchSpot(id,base));
 const pins=[...root.querySelectorAll('[data-spot]')],ids=pins.map(p=>p.dataset.spot);
 const out=Object.fromEntries([...root.querySelectorAll('[data-smap]')].map(e=>[e.dataset.smap,e]));
 const days=[...root.querySelectorAll('[data-smap-day]')];
 const set=(el,text)=>{if(el.textContent!==text)el.textContent=text};
 let feeds=new Map(),day=0,current=root.dataset.default,pending=true,last=0;
 function draw(){
  const now=Date.now(),date=targetDate(now,day),rows=new Map(ids.map(id=>[id,readSpot(id,feeds.get(id),date,now)]));
  const s=summary([...rows.values()],now,pending);
  set(out.status,s.text);out.status.dataset.kind=s.kind;
  for(const p of pins){
   const r=rows.get(p.dataset.spot),ok=r.state==='ok',on=p.dataset.spot===current;
   if(ok)p.dataset.band=band(r.wave);else delete p.dataset.band;
   set(p.querySelector('.smap-v'),ok?r.wave.toFixed(1):'—');
   if(on)p.setAttribute('aria-current','true');else p.removeAttribute('aria-current');
   p.setAttribute('aria-label',p.dataset.name+'（'+p.dataset.pref+'）'+(ok?' 沖合波高'+r.wave.toFixed(1)+'メートル':' 予報なし')+(p.dataset.caution?'。注意あり':''));
  }
  const p=pins.find(x=>x.dataset.spot===current),r=rows.get(current),ok=r.state==='ok';
  set(out.name,p.dataset.name);set(out.pref,p.dataset.pref);set(out.when,(day?'明日':'今日')+' 9:00');
  set(out.size,ok?sizeLabel(r.wave):r.state==='stopped'?'更新停止':pending?'—':'未取得');
  set(out.wave,ok?r.wave.toFixed(1)+' m':'—');set(out.wind,ok&&r.wind!==null?r.wind.toFixed(1)+' m/s':'—');
  set(out.caution,p.dataset.caution?'⚠ '+p.dataset.caution:'');
  out.forecast.href=base+'spots/'+current+'/';if(out.guide)out.guide.href=base+'guide/'+current+'/';
  for(const b of days)b.setAttribute('aria-pressed',String(Number(b.dataset.smapDay)===day));
 }
 async function refresh(){
  if(last&&Date.now()-last<10*60000){draw();return}
  last=Date.now();
  const next=await loadFeeds(ids,read);
  for(const [id,json] of next)feeds.set(id,json);
  // 全件失敗なら次の表示時にすぐ再試行する。取得済みの値は期限まで残す。
  if(!next.size)last=0;
  pending=false;draw();
 }
 for(const p of pins)p.addEventListener('click',e=>{if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey||e.button)return;e.preventDefault();current=p.dataset.spot;draw()});
 for(const b of days)b.addEventListener('click',()=>{day=Number(b.dataset.smapDay);draw()});
 draw();
 if('IntersectionObserver' in window){const o=new IntersectionObserver(([e])=>{if(e.isIntersecting){o.disconnect();refresh()}},{rootMargin:'220px'});o.observe(root)}else refresh();
 document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!pending)refresh()});
 setInterval(()=>{if(!document.hidden&&!pending)refresh()},60000);
}
if(typeof document!=='undefined')for(const root of document.querySelectorAll('[data-surf-map]'))init(root);
