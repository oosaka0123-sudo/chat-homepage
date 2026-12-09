const dateInJapan = new Intl.DateTimeFormat('sv-SE', {timeZone: 'Asia/Tokyo'});
const safeNumber=v=>Number.isFinite(v)&&v>=0?v:null;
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

/* Guide map is isolated from existing forecast pages. No new forecast source or scoring. */
function initGuideMap(root){
  const list=[...root.querySelectorAll('[data-ks-map-point]')];
  const rows=new Map(list.map(row=>[row.dataset.slug,row]));
  const markerBySlug=new Map();
  const mapNode=root.querySelector('#ks-coastal-map'),status=root.querySelector('[data-map-status]');
  const card=root.querySelector('[data-map-selection]'),info=card.querySelector('[data-map-selected-info]');
  const locate=root.querySelector('[data-map-locate]');
  let region='all',mode='0',selected='',map=null,L=null,locationLayer=null,feed=null,request=0,waiting=false;
  const activeRows=()=>list.filter(row=>region==='all'||row.dataset.pref===region);
  const pressed=(selector,value,key)=>root.querySelectorAll(selector).forEach(b=>b.setAttribute('aria-pressed',String(b.dataset[key]===value)));
  const coords=row=>[Number(row.dataset.lat),Number(row.dataset.lon)];
  function renderForecast(){
    if(!selected)return;
    if(mode==='guide'){info.textContent='駐車場・施設・現地ルールは個別ガイドをご確認ください。';return;}
    if(waiting){info.textContent='予報を取得しています。';return;}
    let data=null;
    try{data=forecastForToday(feed);}catch{}
    const row=data?.daytime_daily?.[Number(mode)];
    const wave=safeNumber(row?.wave_max),wind=safeNumber(row?.wind_mean);
    info.textContent=(mode==='1'?'明日':'今日')+'の沖合予報：'+(wave===null?'波高未取得':'最大波高 '+wave.toFixed(1)+'m')+' ／ '+(wind===null?'風速未取得':'平均風速 '+wind.toFixed(1)+'m/s')+(data?'（'+row.date+'・モデル参考値）':'。最新予報は未取得です。');
  }
  async function refresh(){
    if(!selected||mode==='guide')return;
    const slug=selected,ticket=++request;
    waiting=true;renderForecast();
    try{
      const response=await fetch('./data/'+encodeURIComponent(slug)+'.json?v='+Date.now(),{cache:'no-store'});
      if(!response.ok)throw Error('unavailable');
      const result=await response.json();
      if(ticket===request&&selected===slug&&result.id===slug&&Number.isFinite(Date.parse(result.retrieved))&&(!feed||Date.parse(result.retrieved)>=Date.parse(feed.retrieved)))feed=result;
    }catch{}
    finally{if(ticket===request&&selected===slug){waiting=false;renderForecast();}}
  }
  function stylePins(){
    for(const [slug,pin] of markerBySlug)pin.setZIndexOffset(slug===selected?1000:0);
    for(const [slug,pin] of markerBySlug){
      const el=pin.getElement();if(el)el.classList.toggle('ks-map-pin-selected',slug===selected);
    }
  }
  function select(slug,pan=false){
    const row=rows.get(slug);if(!row||row.hidden)return;
    if(selected!==slug){request++;feed=null;waiting=false;}
    selected=slug;card.hidden=false;
    card.querySelector('[data-map-selected-pref]').textContent=row.dataset.pref+'県';
    card.querySelector('[data-map-selected-name]').textContent=row.querySelector('[data-map-select]').textContent;
    card.querySelector('[data-map-selected-parking]').textContent='駐車：'+row.dataset.parking;
    for(const kind of ['wave','guide','nav'])card.querySelector('[data-map-selected-'+kind+']').href=row.querySelector('[data-map-'+kind+']').href;
    for(const item of list)item.querySelector('[data-map-select]').setAttribute('aria-pressed',String(item===row));
    if(pan&&map)map.panTo(coords(row));
    stylePins();renderForecast();if(mode!=='guide')refresh();
  }
  function filter(value){
    if(value!=='all'&&!list.some(row=>row.dataset.pref===value))return;
    region=value;pressed('[data-map-pref]',region,'mapPref');
    const active=activeRows();
    for(const row of list){row.hidden=!active.includes(row);const marker=markerBySlug.get(row.dataset.slug);if(map&&marker){if(row.hidden)marker.remove();else if(!map.hasLayer(marker))marker.addTo(map);}}
    if(!active.some(row=>row.dataset.slug===selected)&&active.length)select(active[0].dataset.slug);
    if(map&&active.length)map.fitBounds(active.map(coords),{padding:[28,28],maxZoom:11,animate:false});
    stylePins();
  }
  for(const row of list)row.querySelector('[data-map-select]').addEventListener('click',()=>select(row.dataset.slug,true));
  for(const button of root.querySelectorAll('[data-map-pref]'))button.addEventListener('click',()=>filter(button.dataset.mapPref));
  for(const button of root.querySelectorAll('[data-map-mode]'))button.addEventListener('click',()=>{
    if(!['0','1','guide'].includes(button.dataset.mapMode))return;
    mode=button.dataset.mapMode;pressed('[data-map-mode]',mode,'mapMode');renderForecast();if(mode!=='guide')refresh();
  });
  function initTiles(){
    if(map||!window.L)return;
    L=window.L;
    try{
      mapNode.hidden=false;
      map=L.map(mapNode,{minZoom:5,maxZoom:14,scrollWheelZoom:false,zoomControl:true});
      const tile=L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/blank/{z}/{x}/{y}.png',{minZoom:5,maxZoom:14,attribution:'<a href="https://maps.gsi.go.jp/development/ichiran.html">地理院タイル</a>に海岸代表点を追記'}).addTo(map);
      tile.on('tileerror',()=>{status.textContent='地図の読み込みに失敗しました。地点一覧からも選べます。';});
      for(const row of list){
        const name=row.querySelector('[data-map-select]').textContent;
        const pin=L.marker(coords(row),{title:name,alt:name,keyboard:true,icon:L.divIcon({className:'ks-map-pin',html:'<span aria-hidden="true"></span>',iconSize:[24,24],iconAnchor:[12,12]})});
        const label=document.createElement('span');label.textContent=name;pin.bindTooltip(label);
        pin.on('click',()=>select(row.dataset.slug));markerBySlug.set(row.dataset.slug,pin);
      }
      filter(region);
      status.textContent='ピンをタップして、地点の情報を表示できます。';
      locate.hidden=!navigator.geolocation;
      locate.addEventListener('click',()=>{
        status.textContent='ブラウザーの位置情報の許可を確認しています。';
        navigator.geolocation.getCurrentPosition(position=>{
          const point=[position.coords.latitude,position.coords.longitude];
          if(locationLayer)locationLayer.remove();
          locationLayer=L.circleMarker(point,{radius:8,color:'#1659bd',fillColor:'#48a3ff',fillOpacity:.9}).addTo(map);
          map.setView(point,11);status.textContent='現在地を地図に表示しました。現在地はサーバーに保存しません。';
        },()=>{status.textContent='位置情報を取得できませんでした。';},{enableHighAccuracy:false,timeout:10000,maximumAge:60000});
      });
    }catch{if(map)map.remove();map=null;mapNode.hidden=true;status.textContent='地図を表示できません。地点一覧から選べます。';}
  }
  if(window.L)initTiles();else document.getElementById('ks-leaflet')?.addEventListener('load',initTiles,{once:true});
  if(list.length&&!selected)select(list[0].dataset.slug);
  setInterval(()=>{if(!document.hidden){renderForecast();if(mode!=='guide')refresh();}},5*60000);
  setInterval(()=>{if(!document.hidden)renderForecast();},60000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden){renderForecast();if(mode!=='guide')refresh();}});
}
const guideMap=document.querySelector('[data-ks-guide-map]');
if(guideMap)initGuideMap(guideMap);
