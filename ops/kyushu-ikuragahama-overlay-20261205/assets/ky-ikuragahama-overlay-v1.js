const header = document.querySelector('.ky-overlay-ikuragahama .site-header');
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
