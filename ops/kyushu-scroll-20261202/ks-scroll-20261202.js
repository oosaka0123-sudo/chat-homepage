/* Independent, progressive enhancement. Forecast charts and map frames are never transformed. */
const root = document.documentElement;
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
if (!document.querySelector('.ks-scroll-progress')) {
  const bar = document.createElement('div');
  bar.className = 'ks-scroll-progress';
  bar.setAttribute('aria-hidden', 'true');
  const fill = document.createElement('span');
  fill.className = 'ks-scroll-progress__fill';
  bar.append(fill);
  document.body.prepend(bar);
  let frame = 0, previous = -1;
  function update() {
    frame = 0;
    const max = Math.max(0, root.scrollHeight - root.clientHeight);
    const ratio = max ? Math.max(0, Math.min(1, window.scrollY / max)) : 0;
    if (ratio !== previous) {
      fill.style.transform = 'scaleX(' + ratio + ')';
      previous = ratio;
    }
  }
  function schedule() {
    if (!frame) frame = window.requestAnimationFrame(update);
  }
  window.addEventListener('scroll', schedule, {passive:true});
  window.addEventListener('resize', schedule, {passive:true});
  window.addEventListener('pageshow', schedule);
  window.addEventListener('load', schedule, {once:true});
  if ('ResizeObserver' in window) new ResizeObserver(schedule).observe(document.body);
  update();
  // No pre-hidden content: failure or unsupported browsers leave all content readable.
  if ('IntersectionObserver' in window && 'animate' in Element.prototype) {
    const nodes = [...document.querySelectorAll('main .notice, main .section-title, main .spot-card, main .panel, main #articles .forecast-shell, main .info-page > p')];
    const seen = new WeakSet();
    const active = new Map();
    let observer;
    function stop() {
      observer?.disconnect();
      for (const a of active.values()) a.cancel();
      active.clear();
    }
    function start() {
      if (reduced.matches) return;
      observer = new IntersectionObserver(entries => {
        if (reduced.matches) return;
        let cardIndex = 0;
        for (const {target,isIntersecting} of entries) {
          if (!isIntersecting || seen.has(target)) continue;
          seen.add(target);
          observer.unobserve(target);
          if (target.contains(document.activeElement)) continue;
          const delay = target.classList.contains('spot-card') ? Math.min(cardIndex++ * 60, 120) : 0;
          const a = target.animate(
            [{opacity:0,transform:'translateY(15px)'},{opacity:1,transform:'translateY(0)'}],
            {duration:500,delay,easing:'cubic-bezier(0.22, 1, 0.36, 1)',fill:'backwards'}
          );
          active.set(target,a);
          a.finished.then(()=>active.delete(target),()=>active.delete(target));
        }
      }, {threshold:0.08,rootMargin:'0px 0px -8px 0px'});
      for (const node of nodes) if (!seen.has(node)) observer.observe(node);
    }
    document.addEventListener('focusin', e => {
      const target = nodes.find(n=>n.contains(e.target));
      if (target) {
        seen.add(target);
        observer?.unobserve(target);
        active.get(target)?.cancel();
        active.delete(target);
      }
    });
    const change = () => { stop(); start(); };
    if (reduced.addEventListener) reduced.addEventListener('change',change);
    else if (reduced.addListener) reduced.addListener(change);
    start();
  }
}

