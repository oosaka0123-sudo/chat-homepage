const dayNames = ['今日', '明日', '明後日'];
const dateInJapan = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Asia/Tokyo'});
const updatedInJapan = new Intl.DateTimeFormat('ja-JP', {
  timeZone: 'Asia/Tokyo', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'
});
const directions = ['北','北北東','北東','東北東','東','東南東','南東','南南東','南','南南西','南西','西南西','西','西北西','北西','北北西'];
const weatherLabels = new Map([
  [0,'快晴'],[1,'晴れ'],[2,'晴れ時々曇り'],[3,'曇り'],[45,'霧'],[48,'着氷性の霧'],
  ...[51,53,55].map(code=>[code,'霧雨']), ...[56,57].map(code=>[code,'着氷性の霧雨']),
  ...[61,63,65].map(code=>[code,'雨']), ...[66,67].map(code=>[code,'着氷性の雨']),
  ...[71,73,75,77].map(code=>[code,'雪']), ...[80,81,82].map(code=>[code,'にわか雨']),
  ...[85,86].map(code=>[code,'にわか雪']), ...[95,96,99].map(code=>[code,'雷雨'])
]);

function display(field, value) {
  if (!Number.isFinite(value)) return '—';
  if (field.endsWith('_direction')||field.startsWith('wind_direction')) return directions[Math.round(value / 22.5) % 16];
  if (field === 'weather_code') return weatherLabels.get(value) ?? '—';
  return value.toFixed(1);
}

function initTabs(group, changeDay) {
  const buttons = group.querySelectorAll('[data-day]');
  for (const button of buttons) {
    button.addEventListener('click', () => {
      for (const tab of buttons) {
        tab.classList.toggle('is-active', tab === button);
        tab.setAttribute('aria-pressed', String(tab === button));
      }
      changeDay(Number(button.dataset.day));
    });
  }
}

const hours=Array.from({length:17},(_,i)=>i+4);
const iconFor=code=>!Number.isFinite(code)?'—':code<=1?'☀️':code===2?'🌤️':code===3?'☁️':code<=48?'🌫️':code<=57?'🌦️':code<=67?'🌧️':code<=77?'🌨️':code<=82?'🌧️':code<=86?'🌨️':'⛈️';
const safeNumber=v=>Number.isFinite(v)&&v>=0?v:null;
function tideDay(data,day){const t=data?.reference_tide;const date=data?.marine?.daily?.time?.[day];return t?.status==='candidate_reference_only'&&t.local_applicability_verified===false&&Array.isArray(t.days)?t.days.find(d=>d.date===date):undefined;}
function tideCycleForDate(date){try{if(!date)return '—';const n=Number(new Intl.DateTimeFormat('en-US-u-ca-chinese',{timeZone:'Asia/Tokyo',day:'numeric'}).formatToParts(new Date(date+'T12:00:00+09:00')).find(p=>p.type==='day')?.value);if(!Number.isInteger(n)||n<1||n>30)return '—';if([29,30,1,2,14,15,16,17].includes(n))return '大潮';if([7,8,9,22,23,24].includes(n))return '小潮';if([10,25].includes(n))return '長潮';if([11,26].includes(n))return '若潮';return '中潮';}catch{return '—';}}
function hourlyIcon(code,h){return (code===0||code===1)&&(h<6||h>=18)?'🌙':iconFor(code);}
function chartMarkup(data,day,rain=false,chosen=-1,now=Date.now()){
  if(!data||!Number.isInteger(day)||day<0||day>2)return '';
  const values=(feed,field)=>hours.map(h=>safeNumber(data[feed]?.hourly?.[field]?.[day*24+h]));
  const wave=values(rain?'weather':'marine',rain?'precipitation':'wave_height');
  const tide=rain?tideDay(data,day):null;
  const wind=rain?hours.map(h=>Number.isFinite(tide?.hourly_cm?.[h])?tide.hourly_cm[h]:null):values('weather','wind_speed_10m');
  if([...wave,...wind].every(v=>v===null))return '';
  const max=(feed,field,step)=>Math.max(step*4,Math.ceil(Math.max(0,...(data[feed]?.hourly?.[field]??[]).slice(0,72).filter(v=>safeNumber(v)!==null))/(step*4))*step*4);
  const waveMax=rain?max('weather','precipitation',1):3;
  const allTides=rain?[...(tide?.hourly_cm??[]),...(tide?.high??[]).map(e=>e.height_cm),...(tide?.low??[]).map(e=>e.height_cm)].filter(Number.isFinite):[];
  const tideMin=rain&&allTides.length?Math.floor((Math.min(...allTides)-8)/20)*20:0;
  const windMax=rain?Math.max(tideMin+40,Math.ceil((Math.max(tideMin,...allTides)+8)/20)*20):15;
  const height=rain?200:190, top=rain?42:58,bottom=rain?182:184,usable=bottom-top;
  const x=i=>48+(i+.5)*40,y=(v,m)=>bottom-Math.min(v/m,1)*usable;
  const windY=v=>rain?bottom-(v-tideMin)/(windMax-tideMin)*usable:y(v,windMax);
  let svg='<svg class="forecast-chart" viewBox="0 0 728 '+height+'" preserveAspectRatio="none" role="img" aria-label="'+(rain?'参考港の天文潮位と降水量。現地実測ではありません。':'沖合波高と風速の時間別予報')+'" xmlns="http://www.w3.org/2000/svg">';
  if(chosen>=4&&chosen<=20)svg+='<rect x="'+(48+(chosen-4)*40)+'" y="0" width="40" height="'+height+'" class="ks-chart-selected"/>';
  const ticks=rain?4:6;
  let axis='<g data-fixed-axis transform="translate(0 0)"><rect width="48" height="'+height+'" fill="#082331"/>';
  axis+='<text x="2" y="'+(top-10)+'" class="'+(rain?'ks-rain-axis':'kyushu-wave-axis')+'">'+(rain?'mm':'m')+'</text><text x="46" y="'+(top-10)+'" text-anchor="end" class="'+(rain?'ks-tide-axis':'kyushu-wind-axis')+'">'+(rain?'cm':'m/s')+'</text>';
  for(let i=0;i<=ticks;i++){
    const yy=bottom-i*usable/ticks;
    svg+='<line x1="48" y1="'+yy+'" x2="728" y2="'+yy+'" class="kyushu-chart-grid"/>';
    axis+='<text x="2" y="'+(yy+3)+'" class="'+(rain?'ks-rain-axis':'kyushu-wave-axis')+'">'+(waveMax*i/ticks).toFixed(1)+'</text>';
    if(!rain||allTides.length)axis+='<text x="46" y="'+(yy+3)+'" text-anchor="end" class="'+(rain?'ks-tide-axis':'kyushu-wind-axis')+'">'+(rain?(tideMin+(windMax-tideMin)*i/ticks).toFixed(0):(windMax*i/ticks).toFixed(1))+'</text>';
  }
  axis+='</g>';
  const nowParts=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Tokyo',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(now).split(':').map(Number);
  const nowHour=nowParts[0]+nowParts[1]/60;
  hours.forEach((h,i)=>{
    svg+='<line x1="'+x(i)+'" x2="'+x(i)+'" y1="'+top+'" y2="'+bottom+'" class="ks-vertical-grid"/>';
    if(!rain)svg+='<text x="'+x(i)+'" y="46" text-anchor="middle" class="ks-chart-weather">'+hourlyIcon(data.weather?.hourly?.weather_code?.[24*day+h],h)+'</text>';
  });
  const red='#EF4444';
  wave.forEach((v,i)=>{if(v!==null){
    const over=!rain&&v>3;
    svg+='<rect class="'+(rain?'ks-rain-bar':'kyushu-wave-bar')+'" x="'+(x(i)-14)+'" y="'+y(v,waveMax)+'" width="28" height="'+(bottom-y(v,waveMax))+'" rx="2" opacity="'+(over?'1':day===0&&hours[i]<nowHour?'.46':'.92')+'"'+(over?' style="fill:'+red+'"':'')+'><title>'+v.toFixed(1)+(rain?'mm':'m')+'</title></rect>';
  }});
  const segment=(a,b,ay,by,over=false)=>'<line class="'+(rain?'ks-tide-line':'kyushu-wind-line')+'" x1="'+a+'" y1="'+ay+'" x2="'+b+'" y2="'+by+'"'+(over?' style="stroke:'+red+'"':'')+'/>';
  wind.forEach((v,i)=>{
    if(v===null)return;
    const yy=windY(v),prev=wind[i-1],over=!rain&&v>15;
    if(i&&prev!==null){
      if(!rain&&((prev>15)!==over)){
        const cross=x(i-1)+(15-prev)/(v-prev)*(x(i)-x(i-1));
        if(cross>x(i-1))svg+=segment(x(i-1),cross,windY(prev),top,prev>15);
        if(cross<x(i))svg+=segment(cross,x(i),top,yy,over);
      }else svg+=segment(x(i-1),x(i),windY(prev),yy,over);
    }
    svg+='<circle class="'+(rain?'ks-tide-point':'kyushu-wind-point')+'" cx="'+x(i)+'" cy="'+yy+'" r="3"'+(over?' style="fill:'+red+'"':'')+'><title>'+v.toFixed(rain?0:1)+(rain?'cm':'m/s')+'</title></circle>';
  });
  if(rain&&tide)for(const [label,events] of [['満潮',tide.high],['干潮',tide.low]])for(const e of events??[]){
    if(!/^\d{2}:\d{2}$/.test(e.time)||!Number.isFinite(e.height_cm))continue;
    const h=Number(e.time.slice(0,2))+Number(e.time.slice(3))/60;if(h<4||h>20)continue;
    const xx=x(h-4),yy=windY(e.height_cm),ty=yy<76?yy+15:yy-18;
    svg+='<circle class="ks-tide-event" cx="'+xx+'" cy="'+yy+'" r="3.8"/><text class="ks-tide-event-label" x="'+xx+'" y="'+ty+'" text-anchor="middle">'+label+'</text><text class="ks-tide-event-label" x="'+xx+'" y="'+(ty+11)+'" text-anchor="middle">'+e.time+'</text>';
  }
  if(hours.includes(chosen)){
    const i=chosen-4, xx=x(i);
    const fmt=(v,unit,digits)=>v===null?'—':v.toFixed(digits)+unit;
    const tx=Math.max(50,Math.min(728-160,xx-80));
    const labels=rain
      ? [[fmt(wind[i],'cm',0),'#5bd0e1'],[fmt(wave[i],'mm',1),'#77b8f3']]
      : [[fmt(wave[i],'m',1),wave[i]>3?red:'#5bd0e1'],[fmt(wind[i],'m/s',1),wind[i]>15?red:'#ffad80']];
    svg+='<line x1="'+xx+'" x2="'+xx+'" y1="'+(rain?36:50)+'" y2="'+bottom+'" stroke="#f4efe6" stroke-dasharray="3 5" opacity=".7"/>';
    svg+='<g data-selected-badges data-origin-x="'+tx+'">';
    labels.forEach(([label,fill],j)=>{
      const bx=tx+j*80;
      svg+='<rect x="'+bx+'" y="5" width="76" height="24" rx="4" fill="'+fill+'"/><text class="ks-selected-value" x="'+(bx+38)+'" y="21" text-anchor="middle" font-size="11" font-weight="700" fill="#082331">'+label+'</text>';
    });
    svg+='</g>';
    if(wind[i]!==null)svg+='<circle cx="'+xx+'" cy="'+windY(wind[i])+'" r="4.5" fill="'+(rain?'#53D0DF':wind[i]>15?red:'#f67a3a')+'" stroke="#fff" stroke-width="1.5"/>';
  }
  if(rain&&day===0&&tide?.date===dateInJapan.format(now)&&nowHour>=4&&nowHour<=20){
    const i=Math.floor(nowHour)-4, frac=nowHour-Math.floor(nowHour);
    const first=wind[i],next=wind[i+1];
    if(first!==null&&(frac===0||Number.isFinite(next))){
      const v=frac===0?first:first+(next-first)*frac;
      svg+='<circle data-current-tide cx="'+x(i+frac)+'" cy="'+windY(v)+'" r="5.5" fill="'+red+'" stroke="#fff" stroke-width="2"><title>現在時刻の参考潮位</title></circle>';
    }
  }
  return svg+axis+'</svg>';
}
function waveWindChart(data,day,chosen=-1){return chartMarkup(data,day,false,chosen);}
function track(value,max,label,kind){return value===null?'<div class="daily-track">—</div>':'<div class="daily-track"><span class="daily-fill daily-'+kind+'" style="--daily-fill:'+Math.min(100,Math.max(0,100*value/(max||1))).toFixed(1)+'%"></span><span class="daily-val">'+label+'</span></div>';}
function renderDailyRows(rows,data){
  const daily=data?.daytime_daily??[];
  const maxWave=Math.max(0,...daily.map(d=>safeNumber(d.wave_max)??0)),maxWind=Math.max(0,...daily.map(d=>safeNumber(d.wind_mean)??0));
  rows.forEach((row,i)=>{
    const d=daily[i],cells=row.cells,date=d?.date;
    row.classList.toggle('is-today',i===0&&!!d);
    cells[0].textContent=/^\d{4}-\d{2}-\d{2}$/.test(date??'')?date.slice(5).replace('-','/')+' ('+['日','月','火','水','木','金','土'][new Date(date+'T12:00:00+09:00').getUTCDay()]+')':(i+1)+'日目';
    cells[1].textContent=iconFor(d?.weather_code);
    cells[1].title=weatherLabels.get(d?.weather_code)??'データなし';
    const lo=safeNumber(d?.wave_min),hi=safeNumber(d?.wave_max),w=safeNumber(d?.wind_mean);
    cells[2].innerHTML=track(lo===null?null:hi,maxWave,lo===null||hi===null?'—':lo.toFixed(1)+'-'+hi.toFixed(1)+'m','wave');
    cells[3].innerHTML=track(w,maxWind,w===null?'—':w.toFixed(1)+'m/s','wind');
    const dir=Number.isFinite(d?.wind_dir)?Math.round(d.wind_dir/45)%8:-1;
    cells[4].textContent=dir>=0?['↑','↗','→','↘','↓','↙','←','↖'][dir]+['北','北東','東','南東','南','南西','西','北西'][dir]:'—';
    cells[5].textContent='検証中';
  });
}
// Forecasts are dated in JST. At midnight, use the actual next-day rows of
// a still-fresh previous-night forecast; never relabel yesterday as today.
function forecastForToday(forecast,now=Date.now()){
  const age=now-Date.parse(forecast?.retrieved);
  if(!(age>=0&&age<6*3600000))return null;
  const today=dateInJapan.format(now);
  const offset=forecast?.marine?.daily?.time?.indexOf(today)??-1;
  if(offset<0||offset>1||forecast?.weather?.daily?.time?.[offset]!==today)return null;
  for(const feed of [forecast.marine,forecast.weather]){
    if(feed?.hourly?.time?.[offset*24]!==today+'T00:00')return null;
    for(let d=0;d<3;d++){
      const expected=dateInJapan.format(Date.parse(today+'T12:00:00+09:00')+d*86400000);
      if(feed.daily.time[offset+d]!==expected||feed.hourly.time[(offset+d)*24]!==expected+'T00:00')return null;
    }
  }
  const shift=(feed)=>({...feed,hourly:Object.fromEntries(Object.entries(feed.hourly).map(([k,v])=>[k,Array.isArray(v)?v.slice(offset*24):v])),daily:Object.fromEntries(Object.entries(feed.daily).map(([k,v])=>[k,Array.isArray(v)?v.slice(offset):v]))});
  const daily=Array.isArray(forecast.daytime_daily)?forecast.daytime_daily:[];
  const rows=Array.from({length:10},(_,i)=>{
    const date=dateInJapan.format(Date.parse(today+'T12:00:00+09:00')+i*86400000);
    // A date label is calendar metadata; unavailable forecast values stay absent.
    return daily.find(d=>d.date===date)??{date};
  });
  return {...forecast,marine:shift(forecast.marine),weather:shift(forecast.weather),daytime_daily:rows,dayOffset:offset};
}
// SVG coordinates are independent of mobile zoom and horizontal scroll.
function chartHour(clientX,bounds){
  if(!Number.isFinite(clientX)||!Number.isFinite(bounds?.left)||!(bounds?.width>0))return null;
  const px=(clientX-bounds.left)*728/bounds.width;
  if(px<48||px>=728)return null;
  return 4+Math.floor((px-48)/40);
}
function bindChartSelection(container,choose){
  if(!container)return;
  container.addEventListener('click',event=>{
    if(event.target?.closest?.('[data-fixed-axis]'))return;
    const svg=container.querySelector('svg.forecast-chart');
    if(!svg)return;
    const hour=chartHour(event.clientX,svg.getBoundingClientRect());
    if(hour!==null)choose(hour);
  });
}
function initForecast(group) {
  const status = group.querySelector('[data-status]');
  const chart = group.querySelector('[data-wave-chart]');
  const rain = group.querySelector('[data-rain-chart]');
  const tideMeta = group.querySelector('[data-tide-meta]');
  const tidePhase=group.querySelector('[data-tide-phase]');
  const rainTotal=group.querySelector('[data-rain-total]');
  const dailyUpdated = document.querySelector('[data-daily-updated]');
  const dailyRows = document.querySelectorAll('#daily tbody tr');
  // Keep the old live HTML compatible with the new rendering asset.
  const rainGrid=group.querySelector('.ks-tide-panel .forecast-grid');
  if(rainGrid&&!rainGrid.querySelector('[data-field="temperature_2m"]')){
    const label=document.createElement('div');label.className='cell label';
    const wrap=document.createElement('span'),unit=document.createElement('small');
    wrap.textContent='気温';unit.textContent='℃';wrap.append(unit);label.append(wrap);rainGrid.append(label);
    for(const hour of hours){
      const cell=document.createElement('div');cell.className='cell value';
      cell.dataset.field='temperature_2m';cell.dataset.hour=hour;cell.textContent='—';rainGrid.append(cell);
    }
  }
  const legend=group.querySelector('.forecast-legend');
  const legendNames=['波高(m)','風(m/s)'];
  legend?.querySelectorAll('span').forEach((el,i)=>{if(i<2&&el.lastChild?.nodeType===3)el.lastChild.textContent=legendNames[i]});
  group.style.background='#082331';
  const windLegend=legend?.querySelector('.legend-wind');if(windLegend){windLegend.style.width='17px';windLegend.style.height='3px';}
  const waveCredit=group.nextElementSibling;
  const setCredit=(el,url,name,description)=>{
    if(!el)return;
    const link=document.createElement('a');link.href=url;link.textContent=name;
    el.replaceChildren('出典：',link,description);
  };
  if(waveCredit?.matches('.forecast-note')){
    const shared=waveCredit.textContent.match(/[^。]*と同じ沖合格子を参照します。/)?.[0]?.trim()||'';
    setCredit(waveCredit,'https://open-meteo.com/','Open-Meteo','（沖合モデル波高・気象予報。現地実測ではありません）'+(shared?' '+shared:''));
  }
  const tideCredit=group.querySelector('.ks-tide-panel .forecast-note');
  setCredit(tideCredit,'https://www.data.jma.go.jp/kaiyou/db/tide/suisan/index.php','気象庁','（参考港の天文潮位・潮位表基準面・地点適合未検証）、Open-Meteo');
  const hourlyCells = group.querySelectorAll('[data-field]');
  const scrollers=[...group.querySelectorAll('[data-sync-scroll]')];
  const updateAxes=()=>{
    for(const scroller of scrollers){
      const svg=scroller.querySelector('svg.forecast-chart'),axis=svg?.querySelector('[data-fixed-axis]');
      if(axis&&svg.getBoundingClientRect().width>0){
        const scale=728/svg.getBoundingClientRect().width;
        const left=scroller.scrollLeft*scale;
        axis.setAttribute('transform','translate('+left+' 0)');
        const badges=svg.querySelector('[data-selected-badges]');
        if(badges){
          const origin=Number(badges.dataset.originX);
          const min=left+50,max=Math.max(min,left+scroller.clientWidth*scale-160);
          const desired=Math.min(max,Math.max(min,origin));
          badges.setAttribute('transform','translate('+(desired-origin)+' 0)');
        }
      }
    }
  };
  let forecast;
  let selected = 0;
  let chosenHour = Math.max(4,Math.min(20,Number(new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Tokyo',hour:'2-digit',hourCycle:'h23'}).format(Date.now()))));
  let waiting = true;

  function render() {
    const now = Date.now();
    const data = forecastForToday(forecast,now);
    if (chart) chart.innerHTML = waveWindChart(data, selected,chosenHour) || '<p class="chart-empty">最新の波・風予報は未取得です。</p>';
    const t=tideDay(data,selected);
    if(tideMeta){
      const name=data?.reference_tide?.name;
      const events=list=>Array.isArray(list)&&list.length?list.map(e=>e.time+' '+e.height_cm+'cm').join('・'):'—';
      tideMeta.textContent=(name?'参考港：'+name+'（地点適合未検証）':'参考港の潮位未取得')+'　満潮：'+events(t?.high)+'　干潮：'+events(t?.low);
    }
    if(tidePhase)tidePhase.textContent='潮回り：'+tideCycleForDate(data?.marine?.daily?.time?.[selected])+'（目安）';
    if(rainTotal){const vals=hours.map(h=>safeNumber(data?.weather?.hourly?.precipitation?.[selected*24+h])).filter(v=>v!==null);rainTotal.textContent=vals.length===17?'表示範囲合計 '+vals.reduce((a,b)=>a+b,0).toFixed(1)+'mm':vals.length?'取得済み分 '+vals.reduce((a,b)=>a+b,0).toFixed(1)+'mm（'+vals.length+'/17）':'降水データ未取得';}
    if(rain) rain.innerHTML=chartMarkup(data,selected,true,chosenHour)||'<p class="chart-empty">降水量データ未取得</p>';
    if (data) {
      const grid = data.marine;
      status.textContent = dayNames[selected] + ' ' + grid.daily.time[selected] +
        '（日本時間）｜沖合格子 ' + grid.latitude.toFixed(3) + '°N, ' + grid.longitude.toFixed(3) +
        '°E｜取得 ' + updatedInJapan.format(Date.parse(data.retrieved))+(data.dayOffset?'（前日取得・日付整合済み）':'');
    } else {
      status.textContent = waiting ? '予報を読み込んでいます。' : '最新の予報は未取得です。';
    }
    for (const cell of hourlyCells) {
      const {field, hour} = cell.dataset;
      const idx=24*selected+Number(hour);
      cell.classList.toggle('current',Number(hour)===chosenHour);
      if(field==='time'){
        cell.textContent=String(hour).padStart(2,'0')+':00';
        if(cell.closest('.ks-tide-panel')){
          const weather=document.createElement('span');weather.className='weather-icon';
          const code=data?.weather?.hourly?.weather_code?.[idx];weather.textContent=hourlyIcon(code,Number(hour));weather.title=weatherLabels.get(code)??'天気未取得';cell.append(weather);
        }
        continue;
      }
      const feed = field.startsWith('wave_') ? data?.marine : data?.weather;
      const val=field==='tide'?t?.hourly_cm?.[Number(hour)]:feed?.hourly?.[field]?.[idx];
      const invalid=(['wave_height','wave_period','wind_speed_10m','precipitation'].includes(field)&&safeNumber(val)===null)||(field==='precipitation_probability'&&(!Number.isFinite(val)||val<0||val>100))||(['wind_direction_10m','wave_direction'].includes(field)&&(!Number.isFinite(val)||val<0||val>360));
      cell.textContent = invalid?'—':field==='tide'&&Number.isFinite(val)?String(val):field==='precipitation_probability'&&Number.isFinite(val)?String(Math.round(val)):display(field,val);
      cell.style.color=((field==='wave_height'&&val>3)||(field==='wind_speed_10m'&&val>15))?'#EF4444':'';
      if(field==='wind_direction_10m'&&Number.isFinite(val)&&val>=0&&val<=360){
        const dir=display(field,val);cell.textContent='';
        const arrow=document.createElement('span');arrow.className='ks-wind-arrow';arrow.textContent='↑';arrow.style.transform='rotate('+(val-180)+'deg)';arrow.setAttribute('aria-hidden','true');
        const label=document.createElement('small');label.className='ks-wind-direction';label.textContent=dir;cell.append(arrow,label);
      }
    }
    const article=document.querySelector('#articles .forecast-shell');
    if(article&&!article.hasAttribute('data-kyushu-forecast-blog')){
      const lines=[...article.querySelectorAll('p.pending')];
      for(const [day,line] of lines.entries()){
        const slot=day*24+9, h=data?.marine?.hourly?.wave_height?.[slot], p=data?.marine?.hourly?.wave_period?.[slot], d=data?.marine?.hourly?.wave_direction?.[slot], w=data?.weather?.hourly?.wind_speed_10m?.[slot], wd=data?.weather?.hourly?.wind_direction_10m?.[slot];
        line.textContent=dayNames[day]+' 9:00：'+([h,p,d,w,wd].every(Number.isFinite)&&d>=0&&d<=360&&wd>=0&&wd<=360?'沖合波高 '+h.toFixed(1)+'m、周期 '+p.toFixed(1)+'秒、波向 '+display('wave_direction',d)+'、風 '+display('wind_direction_10m',wd)+' '+w.toFixed(1)+'m/s。'+(p<7?'短周期の波。':'周期にも注目。')+'現地の波・流れは別途確認してください。':'予報は保留中です。');
      }
    }
    updateAxes();
    renderDailyRows(dailyRows,data);
    if(dailyUpdated)dailyUpdated.textContent=data?'更新：'+updatedInJapan.format(Date.parse(data.retrieved))+' JST':'予報データ未取得';

  }

  async function refresh() {
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), 8000) : null;
    try {
      const response = await fetch('../../data/' + group.dataset.spot + '.json?v=' + Date.now(), {
        cache: 'no-store',
        ...(controller ? {signal: controller.signal} : {})
      });
      if (!response.ok) throw new Error('Forecast unavailable');
      const result = await response.json();
      if (result.id === group.dataset.spot && Number.isFinite(Date.parse(result.retrieved)) && (!forecast || Date.parse(result.retrieved)>=Date.parse(forecast.retrieved))) forecast = result;
    } catch {
      // An open page can keep the last successfully retrieved forecast until it expires.
    } finally {
      if (timer !== null) clearTimeout(timer);
      waiting = false;
      render();
    }
  }

  for(const scroller of scrollers)scroller.addEventListener('scroll',()=>{for(const other of scrollers)if(other!==scroller&&Math.abs(other.scrollLeft-scroller.scrollLeft)>1)other.scrollLeft=scroller.scrollLeft;updateAxes();},{passive:true});
  const chooseHour=hour=>{if(hours.includes(hour)){chosenHour=hour;render();}};
  for(const scroller of scrollers){
    scroller.setAttribute('aria-label','時間別グラフと表。左右矢印キーで時刻選択、HomeとEndで最初と最後の時刻に移動');
    scroller.addEventListener('keydown',e=>{
      if(e.target!==scroller||!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;
      e.preventDefault();
      chooseHour(e.key==='Home'?4:e.key==='End'?20:Math.max(4,Math.min(20,chosenHour+(e.key==='ArrowRight'?1:-1))));
      for(const view of scrollers)view.scrollLeft=Math.max(0,(chosenHour-6)*40);
      updateAxes();
    });
  }
  bindChartSelection(chart,chooseHour);
  bindChartSelection(rain,chooseHour);
  for(const cell of hourlyCells)cell.addEventListener('click',()=>chooseHour(Number(cell.dataset.hour)));
  initTabs(group, day => { selected = day; chosenHour=day===0?Math.max(4,Math.min(20,Number(new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Tokyo',hour:'2-digit',hourCycle:'h23'}).format(Date.now())))):4; render(); for(const scroller of scrollers)scroller.scrollLeft=Math.max(0,(chosenHour-6)*40); });
  render();
  refresh();
  for(const scroller of scrollers)scroller.scrollLeft=Math.max(0,(chosenHour-6)*40);
  setInterval(refresh, 5 * 60000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { render(); refresh(); } });
}

const forecastGroup = document.querySelector('[data-tabs="forecast"]');
if (forecastGroup) initForecast(forecastGroup);

function initWindy(group) {
  const buttons = Array.from(group.querySelectorAll('button[data-overlay]'));
  const loadButton = group.querySelector('[data-load-windy]');
  let activeOverlay = 'wind';
  const ensureFrame = overlay => {
    const next = group.dataset[overlay === 'wind' ? 'windUrl' : 'wavesUrl'];
    if (!next || !next.startsWith('https://embed.windy.com/embed2.html?')) return null;
    let frame = group.querySelector('iframe');
    if (!frame) {
      frame = document.createElement('iframe');
      frame.title = 'Windyの風・波予報';
      frame.loading = 'lazy';
      frame.referrerPolicy = 'strict-origin-when-cross-origin';
      frame.width = '100%';
      frame.height = '420';
      frame.style.display = 'block';
      frame.style.border = '0';
      const facade = group.querySelector('[data-windy-facade]');
      if (facade) facade.replaceWith(frame); else group.append(frame);
    }
    if (frame.getAttribute('src') !== next) frame.setAttribute('src', next);
    return frame;
  };
  if (loadButton) loadButton.addEventListener('click', () => ensureFrame(activeOverlay));
  for (const button of buttons) button.addEventListener('click', () => {
    const overlay = button.dataset.overlay;
    if (overlay !== 'wind' && overlay !== 'waves') return;
    activeOverlay = overlay;
    if (!ensureFrame(overlay)) return;
    for (const item of buttons) {
      item.classList.toggle('is-active', item === button);
      item.setAttribute('aria-pressed', String(item === button));
    }
  });
}
const windyGroup = document.querySelector('[data-windy]');
if (windyGroup) initWindy(windyGroup);

function initMapFacade(container) {
  const btn = container.querySelector('[data-load-map]');
  const url = container.dataset.mapEmbed;
  if (!btn || !url || !url.startsWith('https://www.google.com/maps?')) return;
  btn.addEventListener('click', () => {
    if (container.querySelector('iframe')) return;
    const frame = document.createElement('iframe');
    frame.title = container.dataset.mapTitle || 'Googleマップ航空写真';
    frame.src = url;
    frame.loading = 'lazy';
    frame.referrerPolicy = 'strict-origin-when-cross-origin';
    frame.allowFullscreen = true;
    btn.replaceWith(frame);
  });
}
if (typeof document.querySelectorAll === 'function') {
  for (const mapFrame of document.querySelectorAll('[data-map-embed]')) initMapFacade(mapFrame);
}

function cleanShareUrl(raw) {
  const u = new URL(raw);
  u.search = '';
  u.hash = '';
  return u.href;
}
function initPageShare(root) {
  const button = root?.querySelector?.('[data-share-button]');
  const status = root?.querySelector?.('[data-share-status]');
  if (!button) return;
  let timer;
  const showStatus = text => {
    if (!status) return;
    status.textContent = text;
    if ('hidden' in status) status.hidden = !text;
    clearTimeout(timer);
    if (text) timer = setTimeout(() => { status.textContent = ''; if ('hidden' in status) status.hidden = true; }, 2200);
  };
  button.addEventListener('click', async () => {
    if (button.disabled) return;
    button.disabled = true;
    showStatus('');
    const canonical = document.querySelector('link[rel="canonical"]')?.getAttribute?.('href');
    const url = cleanShareUrl(canonical || window.location.href);
    const title = document.title || '九州サーファーKS';
    let copied = false;
    try {
      if (typeof navigator.share === 'function' && (typeof navigator.canShare !== 'function' || navigator.canShare({title, url}))) {
        try {
          await navigator.share({title, url});
          return;
        } catch (err) {
          if (err?.name === 'AbortError') return;
        }
      }
      if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        try {
          await navigator.clipboard.writeText(url);
          copied = true;
          showStatus('リンクをコピーしました');
          return;
        } catch {}
      }
      window.prompt('このページのURLをコピーしてください', url);
    } finally {
      button.disabled = false;
      if (!copied && status && status.textContent !== '') showStatus('');
    }
  });
}
for (const shareRoot of document.querySelectorAll?.('[data-share]') ?? []) initPageShare(shareRoot);
