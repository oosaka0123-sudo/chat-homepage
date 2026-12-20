function cleanShareUrl(raw) {
  const u = new URL(raw);
  u.search = '';
  u.hash = '';
  return u.href;
}

function initHeaderShare(root) {
  const button = root?.querySelector?.('[data-header-share-button]');
  const status = root?.querySelector?.('[data-header-share-status]');
  if (!button) return;
  let timer;
  const showStatus = text => {
    if (!status) return;
    status.textContent = text;
    if ('hidden' in status) status.hidden = !text;
    clearTimeout(timer);
    if (text) {
      timer = setTimeout(() => {
        status.textContent = '';
        if ('hidden' in status) status.hidden = true;
      }, 2200);
    }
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

for (const el of document.querySelectorAll?.('[data-header-share]') ?? []) initHeaderShare(el);
