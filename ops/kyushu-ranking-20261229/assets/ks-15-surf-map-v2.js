// サーフマップ：既存の data/<地点>.json だけを読む。外部の気象APIには接続しない。
const HOUR=3600000,LATE=HOUR,STOP=6*HOUR,AT='T09:00';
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
// Continuous, uncalibrated model reference. Interpolate the former tier centres;
// the number is not a measured shore wave or a safety rating.
const angle=(a,b)=>Math.abs(((a-b+540)%360)-180);
const inSector=(d,a,b)=>a<=b?d>=a&&d<=b:d>=a||d<=b;
const lerp=(a,b,t)=>a+(b-a)*t;
function curve(x,points){
 if(x<=points[0][0])return points[0][1];
 for(let i=1;i<points.length;i++){
  const [x1,y1]=points[i], [x0,y0]=points[i-1];
  if(x<=x1)return lerp(y0,y1,(x-x0)/(x1-x0));
 }
 return points.at(-1)[1];
}
const SIZE=[[0,0],[.2,.8],[.3,1.2],[.35,1.5],[.5,2.5],[.8,4],[1.25,5],[1.75,4.5],[2.25,3.5],[2.75,2.5]];
const PERIOD=[[0,0],[4,.3],[6,.8],[8,1.3],[10,1.7],[12,2]];
const OFF=[[0,1],[4,1],[7,.95],[10,.85],[13,.7]];
const CROSS=[[0,1],[1.5,.98],[3,.95],[6,.85],[9,.7],[12,.55]];
const ON=[[0,1],[1.5,.92],[3,.85],[5,.65],[8,.5],[12,.35]];
const dangerIDs=new Set(['eguchihama','hitotsuba']);
export const needsCaution=id=>dangerIDs.has(id);
export const displayPoints=score=>Math.round(score*100)/10;
export function modelScore(r,p){
 if(r?.state!=='ok'||!p||!valid(p.offshore_center,360)||!Array.isArray(p.wave_sector)||p.wave_sector.length!==2||!p.wave_sector.every(v=>valid(v,360))||!valid(r.wave,40)||!valid(r.period,60)||r.period===0||!valid(r.wind,100)||!valid(r.direction,360)||!valid(r.windDirection,360))return null;
 const h=r.wave,period=r.period,ws=r.wind,wd=r.windDirection,dir=r.direction%360,[a,b]=p.wave_sector;
 const size=curve(h,SIZE),ps=curve(period,PERIOD)*curve(h,[[0,0],[.2,0],[.4,1]]);
 const theta=angle(wd,p.offshore_center),off=curve(ws,OFF),cross=curve(ws,CROSS),on=curve(ws,ON);
 const wm=theta<=45?off:theta<=90?lerp(off,cross,(theta-45)/45):theta<=120?lerp(cross,on,(theta-90)/30):on;
 const delta=inSector(dir,a,b)?0:Math.min(angle(dir,a),angle(dir,b));
 const dm=curve(delta,[[0,1],[30,.7],[60,.4]]);
 return Math.max(0,Math.min(10,(size+ps)*wm*dm));
}
export function rankRows(rows,now){
 // One same-generation, current JST batch; no partial, stale, or fabricated rank.
 if(!rows.length||rows.some(r=>!Number.isFinite(r.score)||!Number.isFinite(r.at))||new Set(rows.map(r=>r.at)).size!==1)return null;
 if(Number.isFinite(now)&&(now-rows[0].at>=HOUR||rows[0].at>now||targetDate(rows[0].at,0)!==targetDate(now,0)))return null;
 const ordered=[...rows].filter(r=>!needsCaution(r.id)).sort((a,b)=>b.score-a.score||a.id.localeCompare(b.id));
 let place=0;
 const rated=ordered.map((r,i)=>{
  if(!i||Math.abs(r.score-ordered[i-1].score)>1e-9)place=i+1;
  return {...r,place};
 });
 return [...rated,...rows.filter(r=>needsCaution(r.id)).map(r=>({...r,place:null}))];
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
  const rows=rankCards.map(card=>{const id=card.dataset.rankSpot,r=readSpot(id,feeds.get(id),date,now);let p;try{p=JSON.parse(card.dataset.profile)}catch{}return {id,card,at:r.at,reading:r,score:modelScore(r,p)}});
  const ranked=rankRows(rows,now), label=rankDay?'明日':'今日';
  const stamps=[...new Set(rows.map(r=>r.at).filter(Number.isFinite))],when=stamps.length===1?JST.format(stamps[0]):null;
  const validCount=rows.filter(r=>r.score!==null).length;
  const age=when&&now-stamps[0]>=HOUR;
  rank.querySelector('[data-day-text]').textContent=ranked?label+' 9:00｜モデル参考順位｜取得 '+JST.format(stamps[0])+' JST':label+' 9:00｜'+(age?'更新遅延・順位保留':when?'確認中・順位保留':'データ確認中・順位保留')+'（'+validCount+'/'+rows.length+'地点）'+(when?'｜前回 '+when+' JST':'');
  const primary=rank.querySelector('[data-rank-primary]')??rank.querySelector('.spot-cards');
  const caution=rank.querySelector('[data-rank-cautions]')??primary;
  const focused=document.activeElement;
  for(const r of (ranked??rows)){
   const result=r.card.querySelector('[data-rank-result]');
   const warning=needsCaution(r.id);
   const point=ranked?displayPoints(r.score).toFixed(1):null;
   result.textContent=warning?(point?'要確認｜参考 '+point+'点':'要確認・予報待ち'):(point?r.place+'位　'+point+'点':'順位保留');
   let metrics=r.card.querySelector('[data-rank-metrics]');
   if(!metrics){metrics=document.createElement('span');metrics.dataset.rankMetrics='';result.after(metrics)}
   const v=r.reading;
   metrics.textContent=ranked?'沖合 '+v.wave.toFixed(2)+'m · 周期 '+v.period.toFixed(1)+'秒 · 風 '+v.wind.toFixed(1)+'m/s':'';
   (warning?caution:primary).append(r.card);
  }
  if(focused?.isConnected&&rank.contains(focused))focused.focus({preventScroll:true});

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
