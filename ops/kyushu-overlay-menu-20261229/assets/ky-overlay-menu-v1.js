// The native dialog already handles close, Escape and focus restoration.
// Close it before native same-document anchor navigation (e.g. home surf map).
document.addEventListener('click', event => {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const link = event.target.closest?.('.ky-overlay-dialog[open] .ky-overlay-links a[href]');
  if (!link || link.target || link.hasAttribute('download')) return;
  const dest = new URL(link.href, location.href);
  if (dest.origin !== location.origin || dest.pathname !== location.pathname || dest.search !== location.search || !dest.hash) return;
  if (!document.getElementById(dest.hash.slice(1))) return;
  link.closest('dialog').close();
});
