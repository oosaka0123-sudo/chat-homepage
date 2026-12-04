(() => {
'use strict';
const hero = document.querySelector('.ko-full-hero');
const header = document.querySelector('.ko-overlay-home .site-header');
if (!hero || !header) return;
const originalNav = header.querySelector('#site-menu');
const originalToggle = header.querySelector('.menu-button');
let dialog;
if (originalNav && originalToggle && typeof HTMLDialogElement !== 'undefined' && typeof HTMLDialogElement.prototype.showModal === 'function') {
  dialog = document.createElement('dialog');
  dialog.className = 'ko-full-menu';
  dialog.id = 'ko-full-menu';
  dialog.setAttribute('aria-labelledby','ko-menu-title');
  dialog.innerHTML = '<div class="ko-menu-shell"><div class="ko-menu-heading"><h2 id="ko-menu-title">サイトメニュー</h2><button class="ko-menu-close" type="button" autofocus>閉じる ✕</button></div></div>';
  const nav = originalNav.cloneNode(true);
  nav.removeAttribute('id');
  nav.hidden = false;
  nav.classList.add('ko-menu-links');
  dialog.firstElementChild.append(nav);
  header.after(dialog);
  const toggle = originalToggle.cloneNode(true);
  toggle.setAttribute('aria-controls', dialog.id);
  originalToggle.replaceWith(toggle);
  const close = dialog.querySelector('button');
  toggle.addEventListener('click', () => {
    if (dialog.open) return;
    dialog.showModal();
    toggle.setAttribute('aria-expanded','true');
    toggle.setAttribute('aria-label','メニューを閉じる');
    close.focus({preventScroll:true});
    syncVideo();
  });
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    toggle.setAttribute('aria-expanded','false');
    toggle.setAttribute('aria-label','メニューを開く');
    toggle.focus({preventScroll:true});
    syncVideo();
  });
  dialog.addEventListener('keydown', event => {
    if (event.key !== 'Tab') return;
    const items = [...dialog.querySelectorAll('button:not(:disabled),a[href]')].filter(el=>el.getClientRects().length);
    if (event.shiftKey && document.activeElement === items[0]) {
      event.preventDefault(); items.at(-1).focus();
    } else if (!event.shiftKey && document.activeElement === items.at(-1)) {
      event.preventDefault(); items[0].focus();
    }
  });
}
header.classList.add('ko-ready');
const scrollHeader = () => header.classList.toggle('ko-scrolled', window.scrollY > 18);
scrollHeader();
window.addEventListener('scroll', scrollHeader, {passive:true});

const clips = hero?.dataset.media?.trim().split(/\s+/).filter(Boolean) ?? [];
const players = [...(hero?.querySelectorAll('video') ?? [])];
const control = hero?.querySelector('.ko-hero-toggle');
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
  player.classList.add('ko-front','ko-fade');
  player.classList.add('ko-visible');
  if (prior && prior !== player) {
    prior.classList.remove('ko-front');
    clearTimeout(fadeTimer);
    fadeTimer = setTimeout(() => {
      if (prior !== visible) prior.classList.remove('ko-visible','ko-fade');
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
      players.forEach(v=>{v.pause();v.classList.remove('ko-visible','ko-fade','ko-front');});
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
      players.forEach(p=>{p.pause();p.classList.remove('ko-visible','ko-fade','ko-front');p.removeAttribute('src');delete p.dataset.clip;p.load();});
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
})();
