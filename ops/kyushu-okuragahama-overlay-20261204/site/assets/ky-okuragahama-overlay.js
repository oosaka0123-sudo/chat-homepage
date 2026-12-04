const hero = document.querySelector('.ky-full-hero');
const header = document.querySelector('.ky-overlay-home .site-header');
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
  toggle.setAttribute('aria-expanded','false');
  header.after(dialog);
  fallbackMenu.replaceWith(toggle);
  const close = dialog.querySelector('button');
  toggle.addEventListener('click', () => {
    dialog.showModal();
    toggle.setAttribute('aria-expanded','true');
    close.focus({preventScroll:true});
    syncVideo();
  });
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    toggle.setAttribute('aria-expanded','false');
    toggle.focus({preventScroll:true});
    syncVideo();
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

const clips = hero?.dataset.media?.trim().split(/\s+/).filter(Boolean) ?? [];
const players = [...(hero?.querySelectorAll('video') ?? [])];
const control = hero?.querySelector('.ky-hero-toggle');
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const connection = navigator.connection;
let inView = true;
let requestedPause = false, playBlocked = false, failed = false, visible = null;
let position = 0, slot = 0;
let generation = 0, fadeTimer;
const allowed = () => !reduced.matches && !connection?.saveData && !['slow-2g','2g'].includes(connection?.effectiveType);
const mayPlay = () => allowed() && inView && !document.hidden && !dialog?.open && !requestedPause && !playBlocked && !failed;
const target = () => players[slot];
const nextIndex = () => (position+1)%clips.length;
function setSource(player,index,preload) {
  player.preload = preload;
  if (player.dataset.clip === String(index)) return;
  player.dataset.clip = index;
  player.src = clips[index];
  player.load();
}
function speeds(player){
  player.loop = false;
  player.defaultPlaybackRate = 0.5;
  player.playbackRate = 0.5;
  player.muted = true;
}
function showFrame(player, token) {
  if (token !== generation || player !== target() || !mayPlay() || player.paused) return;
  const prior = visible;
  player.classList.add('ky-front','ky-fade');
  player.classList.add('ky-visible');
  if (prior && prior !== player) {
    prior.classList.remove('ky-front');
    clearTimeout(fadeTimer);
    fadeTimer = setTimeout(() => {
      if (prior !== visible) prior.classList.remove('ky-visible','ky-fade');
      if (mayPlay() && players[1-slot] !== visible) setSource(players[1-slot],nextIndex(),'metadata');
    },250);
  } else {
    setSource(players[1-slot],nextIndex(),'metadata');
  }
  visible = player;
}
function updateControl() {
  if (!control) return;
  control.hidden = !allowed() || failed;
  control.textContent = requestedPause || playBlocked ? '背景動画を再生' : '背景動画を停止';
}
function syncVideo() {
  if (players.length !== 2 || clips.length === 0) return;
  updateControl();
  if (!mayPlay()) {
    players.forEach(p=>p.pause());
    return;
  }
  const p = target();
  setSource(p,position,'auto');
  speeds(p);
  const token = generation;
  p.play().catch(err=>{
    if (token===generation && p===target() && mayPlay() && err.name!=='AbortError') {
      playBlocked = true;
      updateControl();
    }
  });
}
if (players.length === 2 && clips.length > 0 && control) {
  // Only ended may advance the playlist; frame/fade callbacks do not change clip order.
  for (const p of players) {
    p.addEventListener('ended', () => {
      if (p!==target() || !p.ended || failed) return;
      position = nextIndex();
      slot = 1-slot;
      generation++;
      syncVideo();
    });
    p.addEventListener('playing', () => {
      const token = generation;
      if (p === visible) return;
      if ('requestVideoFrameCallback' in p) p.requestVideoFrameCallback(() => showFrame(p,token));
      else requestAnimationFrame(() => showFrame(p,token));
    });
    p.addEventListener('error',()=>{
      if (p!==target()) return;
      failed = true;
      clearTimeout(fadeTimer);
      players.forEach(v=>{v.pause();v.classList.remove('ky-visible','ky-fade','ky-front');});
      syncVideo();
    });
  }
  control.addEventListener('click',()=>{
    requestedPause = !requestedPause && !playBlocked;
    playBlocked = false;
    syncVideo();
  });
  function policyChanged() {
    if (!allowed()) {
      generation++;
      clearTimeout(fadeTimer);
      visible = null;
      players.forEach(p=>{p.pause();p.classList.remove('ky-visible','ky-fade','ky-front');p.removeAttribute('src');delete p.dataset.clip;p.load();});
    }
    syncVideo();
  }
  reduced.addEventListener('change',policyChanged);
  connection?.addEventListener?.('change',policyChanged);
  document.addEventListener('visibilitychange',syncVideo);
  if ('IntersectionObserver' in window) new IntersectionObserver(([entry])=>{
    inView = entry.isIntersecting;
    syncVideo();
  },{threshold:.05}).observe(hero);
  syncVideo();
}
