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
 const pick=(feed,field)=>{const h=json[feed]?.hourly,i=Array.isArray(h?.time)?h.time.indexOf(date+AT):-1;return i<0||h.time.lastIndexOf(date+AT)!==i||!Array.isArray(h[field])?null:h[field][i]};
 const wave=pick('marine','wave_height'),wind=pick('weather','wind_speed_10m');
 if(!valid(wave,40))return none;
 return {state:'ok',at,wave,wind:valid(wind,100)?wind:null,period:pick('marine','wave_period'),direction:pick('marine','wave_direction'),windDirection:pick('weather','wind_direction_10m')};
}
// Direction-aware KS model reference; same size/period and wind steps as the existing KS reference.
const angle=(a,b)=>Math.abs(((a-b+540)%360)-180);
const inSector=(d,a,b)=>a<=b?d>=a&&d<=b:d>=a||d<=b;
export function modelScore(r,p){
 if(r?.state!=='ok'||!p||!valid(p.offshore_center,360)||!Array.isArray(p.wave_sector)||!p.wave_sector.every(v=>valid(v,360))||!valid(r.wave,40)||!valid(r.period,60)||r.period===0||!valid(r.wind,100)||!valid(r.direction,360)||!valid(r.windDirection,360))return null;
 const h=r.wave,period=r.period,ws=r.wind,wd=r.windDirection,dir=r.direction%360,[a,b]=p.wave_sector;
 if(h<.2)return .5;
 if(h<.3)return Math.min(1.5,h*4);
 const size=h<.4?1.5:h<.6?2.5:h<1?4:h<1.5?5:h<2?4.5:h<2.5?3.5:2.5;
 const ps=period<5?.3:period<7?.8:period<9?1.3:period<11?1.7:2;
 const offshore=angle(wd,p.offshore_center)<=45;
 const onshore=angle(wd,(p.offshore_center+180)%360)<=60;
 const wm=ws<1.5?1:offshore?(ws<4?1:ws<7?.95:ws<10?.85:.7):onshore?(ws<3?.85:ws<5?.65:ws<8?.5:.35):(ws<3?.95:ws<6?.85:ws<9?.7:.55);
 const dm=inSector(dir,a,b)?1:Math.min(angle(dir,a),angle(dir,b))<=30?.7:.4;
 return Math.max(0,Math.min(10,(size+ps)*wm*dm));
}
export function rankRows(rows){
 // Missing/old values never invent a score or a full ranking.
 if(rows.some(r=>r.score===null)||!rows.length||new Set(rows.map(r=>r.at)).size!==1)return null;
 return [...rows].sort((a,b)=>b.score-a.score||a.id.localeCompare(b.id));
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
// 1地点の予報を読む。5分以内の再要求は同じ結果を返すので、BEST15と地図で取得は1回になる。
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
 let feeds=new Map(),day=0,current=root.dataset.default,pending=true,last=0,rankDay=0;
 const rank=document.querySelector('[data-tabs="ranking"]'), rankCards=rank?[...rank.querySelectorAll('[data-rank-spot]')]:[];
 function drawRank(){
  if(!rank)return;
  const now=Date.now(),date=targetDate(now,rankDay);
  const rows=rankCards.map(card=>{const id=card.dataset.rankSpot,r=readSpot(id,feeds.get(id),date,now);let p;try{p=JSON.parse(card.dataset.profile)}catch{}return {id,card,at:r.at,score:modelScore(r,p)}});
  const ranked=rankRows(rows), label=rankDay?'明日':'今日';
  rank.querySelector('[data-day-text]').textContent=ranked?label+' 9:00｜KSモデル参考順位':label+'のランキングは保留中です（'+rows.filter(r=>r.score!==null).length+'/'+rows.length+'地点）';
  const list=rank.querySelector('.spot-cards');
  for(const [i,r] of (ranked??rows).entries()){
   const result=r.card.querySelector('[data-rank-result]');
   result.textContent=r.score===null?'データ・評価保留':(ranked?(i+1)+'位　':'')+(r.score*10).toFixed(1)+'点（モデル参考）';
   list.append(r.card);
  }
 }
 if(rank)for(const b of rank.querySelectorAll('[data-day]'))b.addEventListener('click',()=>{rankDay=Number(b.dataset.day);for(const tab of rank.querySelectorAll('[data-day]')){tab.classList.toggle('is-active',tab===b);tab.setAttribute('aria-pressed',String(tab===b))}drawRank();if(pending)refresh()});

 function draw(){
  const now=Date.now(),date=targetDate(now,day),rows=new Map(ids.map(id=>[id,readSpot(id,feeds.get(id),date,now)]));
  const s=summary([...rows.values()],now,pending);
  set(out.status,s.text);out.status.dataset.kind=s.kind;
  for(const p of pins){
   const r=rows.get(p.dataset.spot),ok=r.state==='ok',on=p.dataset.spot===current;
   if(ok)p.dataset.band=band(Number(r.wave.toFixed(1)));else delete p.dataset.band;
   set(p.querySelector('.smap-v'),ok?r.wave.toFixed(1):'—');
   if(on)p.setAttribute('aria-current','true');else p.removeAttribute('aria-current');
   p.setAttribute('aria-label',p.dataset.name+'（'+p.dataset.pref+'）'+(ok?' 沖合波高'+r.wave.toFixed(1)+'メートル':' 予報なし')+(p.dataset.caution?'。注意あり':''));
  }
  const p=pins.find(x=>x.dataset.spot===current),r=rows.get(current),ok=r.state==='ok';
  set(out.name,p.dataset.name);set(out.pref,p.dataset.pref);set(out.when,(day?'明日':'今日')+' 9:00');
  set(out.size,ok?sizeLabel(Number(r.wave.toFixed(1))):r.state==='stopped'?'更新停止':pending?'—':'未取得');
  set(out.wave,ok?r.wave.toFixed(1)+' m':'—');set(out.wind,ok&&r.wind!==null?r.wind.toFixed(1)+' m/s':'—');
  set(out.caution,p.dataset.caution?'⚠ '+p.dataset.caution:'');
  out.forecast.href=base+'spots/'+current+'/';if(out.guide)out.guide.href=base+'guide/'+current+'/';
  for(const b of days)b.setAttribute('aria-pressed',String(Number(b.dataset.smapDay)===day));drawRank();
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
 if('IntersectionObserver' in window){const o=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)){o.disconnect();refresh()}},{rootMargin:'220px'});o.observe(root);if(rank)o.observe(rank)}else refresh();
 document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!pending)refresh()});
 setInterval(()=>{if(!document.hidden&&!pending)refresh()},60000);
}
if(typeof document!=='undefined')for(const root of document.querySelectorAll('[data-surf-map]'))init(root);
