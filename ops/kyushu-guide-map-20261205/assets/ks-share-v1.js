// Shared page action; no external SDK or tracking.
function initPageShare(group) {
  const button = group.querySelector('[data-share-button]');
  const status = group.querySelector('[data-share-status]');
  if (!button || !status) return;
  button.addEventListener('click', async () => {
    if (button.disabled) return;
    const url = new URL(window.location.href);
    url.search = '';
    url.hash = '';
    const data = { title: document.title, url: url.href };
    status.textContent = '';
    button.disabled = true;
    try {
      if (typeof navigator.share === 'function') {
        try {
          if (typeof navigator.canShare !== 'function' || navigator.canShare(data)) {
            await navigator.share(data);
            return;
          }
        } catch (error) {
          if (error?.name === 'AbortError') return;
        }
      }
      try {
        if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable');
        await navigator.clipboard.writeText(data.url);
        status.textContent = 'リンクをコピーしました';
      } catch {
        window.prompt('共有するリンクをコピーしてください', data.url);
      }
    } finally {
      button.disabled = false;
    }
  });
}
const pageShare = document.querySelector('[data-share]');
if (pageShare) initPageShare(pageShare);
