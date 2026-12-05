const header = document.querySelector('.ky-overlay-koigaura-guide .site-header');
const fallbackMenu = header?.querySelector('.menu');
let dialog;
if (header && fallbackMenu && typeof HTMLDialogElement !== 'undefined' && typeof HTMLDialogElement.prototype.showModal === 'function') {
  dialog = document.createElement('dialog');
  dialog.className = 'ky-overlay-dialog';
  dialog.id = 'ky-full-menu';
  dialog.setAttribute('aria-labelledby','ky-overlay-heading');
  dialog.innerHTML = '<div class="ky-overlay-shell"><div class="ky-overlay-title"><h2 id="ky-overlay-heading">サイトメニュー</h2><button type="button" class="ky-overlay-close" autofocus>閉じる ✕</button></div></div>';
  const nav = fallbackMenu.querySelector('nav').cloneNode(true);
  nav.classList.add('ky-overlay-links');
  dialog.firstElementChild.append(nav);
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'ky-overlay-btn';
  toggle.textContent = '☰ メニュー';
  toggle.setAttribute('aria-controls', dialog.id);
  toggle.setAttribute('aria-haspopup','dialog');
  toggle.setAttribute('aria-expanded','false');
  header.after(dialog);
  fallbackMenu.replaceWith(toggle);
  const close = dialog.querySelector('button');
  toggle.addEventListener('click', () => {
    dialog.showModal();
    toggle.setAttribute('aria-expanded','true');
    close.focus({preventScroll:true});
  });
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    toggle.setAttribute('aria-expanded','false');
    toggle.focus({preventScroll:true});
  });
  dialog.addEventListener('keydown', (event) => {
    if (event.key !== 'Tab') return;
    const items = [...dialog.querySelectorAll('button:not(:disabled), a[href]')];
    if (event.shiftKey && document.activeElement === items[0]) {
      event.preventDefault();
      items.at(-1).focus();
    } else if (!event.shiftKey && document.activeElement === items.at(-1)) {
      event.preventDefault();
      items[0].focus();
    }
  });
}
if (header) {
  header.classList.add('ky-ready');
  const scrollHeader = () => header.classList.toggle('ky-scrolled',window.scrollY>18);
  scrollHeader();
  window.addEventListener('scroll', scrollHeader, {passive:true});
}


const clips = ['/assets/ky-koigaura-guide-clip-01-v1.mp4','/assets/ky-koigaura-guide-clip-02-v1.mp4'];
const hero = document.querySelector('.ky-overlay-koigaura-guide .ky-full-hero');
const players = [...(hero?.querySelectorAll('.ky-koigaura-guide-clip') || [])];
const press = hero?.querySelector('.ky-koigaura-guide-toggle');
if (players.length === 2 && press) {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const limited = Boolean(navigator.connection?.saveData ||
    /^(slow-2g|2g)$/.test(navigator.connection?.effectiveType || ''));
  let slot=0, current=0, front=-1, generation=0, playing=false;
  let pausedByUser=false, visible=true, allowLowData=!limited, pending=false;
  const canRun=()=>visible&&!document.hidden&&!reduced.matches&&!pausedByUser&&allowLowData;
  const sync=()=>{
    press.hidden=reduced.matches;
    press.textContent=playing?'映像を一時停止':'映像を再生';
  };
  function configure(v,i,loadMode) {
    if (v.dataset.clip!==String(i)) {
      v.dataset.clip=String(i);
      v.preload=loadMode;
      v.src=clips[i];
    }
    v.defaultPlaybackRate=.5;
    v.playbackRate=.5;
    v.muted=true;
    v.loop=false;
  }
  function expose(v, active) {
    if (active!==generation || !canRun() || players[slot]!==v || v.paused) return;
    players.forEach((p,i)=>p.classList.toggle('is-front',i===slot));
    front=slot;
    playing=true;
    sync();
    if(!limited)configure(players[1-slot],(current+1)%2,'metadata');
  }
  function halt() {
    generation++;
    pending=false;
    players.forEach(v=>v.pause());
    playing=false;
    if (reduced.matches) {
      players.forEach(v=>v.classList.remove('is-front'));
      front=-1;
    }
    sync();
  }
  function begin() {
    if (!canRun()) { halt(); return; }
    if (pending || (playing && !players[slot].paused)) return;
    const v=players[slot], active=++generation;
    configure(v,current,'metadata');
    if (v.ended) v.currentTime=0;
    pending=true;
    v.play().then(()=>{
      if(active!==generation)return;
      pending=false;
      if (v.requestVideoFrameCallback) v.requestVideoFrameCallback(()=>expose(v,active));
      else if (v.readyState>=2) expose(v,active);
      else v.addEventListener('loadeddata',()=>expose(v,active),{once:true});
    }).catch(()=>{
      if(active!==generation)return;
      pending=false;
      playing=false;
      sync();
    });
  }
  players.forEach((v,i)=>{
    v.addEventListener('loadedmetadata',()=>{v.defaultPlaybackRate=.5;v.playbackRate=.5;});
    v.addEventListener('ended',()=>{
      if(i!==slot)return;
      playing=false;
      pending=false;
      current=(current+1)%2;
      slot=1-slot;
      begin();
    });
    v.addEventListener('error',()=>{
      if(i!==slot)return;
      halt();
      if(front===i){v.classList.remove('is-front');front=-1;}
    });
  });
  press.addEventListener('click',()=>{
    if(playing||pending){pausedByUser=true;halt();}
    else {pausedByUser=false;allowLowData=true;begin();}
  });
  document.addEventListener('visibilitychange',()=>canRun()?begin():halt());
  reduced.addEventListener('change',()=>canRun()?begin():halt());
  if('IntersectionObserver' in window) new IntersectionObserver(([entry])=>{
    visible=entry.isIntersecting;
    if(canRun())begin();else halt();
  },{threshold:0.15}).observe(hero);
  sync();
  begin();
}
