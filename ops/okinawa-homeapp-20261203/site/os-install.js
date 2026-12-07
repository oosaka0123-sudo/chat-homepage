/* 沖縄サーファーOS: service worker registration + install prompt.
 * Android/Chrome系: beforeinstallprompt を受けて独自バナーから本物のインストール画面を開く。
 * iPhone/iPad Safari: 共有メニュー →「ホーム画面に追加」の手順を案内する。
 * 閉じたら DISMISS_DAYS 日は出さない。インストール済み（スタンドアロン起動）では出さない。 */
(function () {
  'use strict';
  var w = window, d = document, nav = navigator;
  var KEY = 'os-install-dismissed-at';
  var INSTALLED_KEY = 'os-install-installed';
  var DISMISS_DAYS = 14;
  var DELAY_MS = 3000;

  if ('serviceWorker' in nav && w.isSecureContext) {
    w.addEventListener('load', function () {
      nav.serviceWorker.register('/sw.js').catch(function () {});
    });
  }

  function storage() { try { return w.localStorage; } catch (e) { return null; } }
  function get(k) { var s = storage(); try { return s ? s.getItem(k) : null; } catch (e) { return null; } }
  function set(k, v) { var s = storage(); try { if (s) s.setItem(k, v); } catch (e) {} }

  function standalone() {
    return (w.matchMedia && w.matchMedia('(display-mode: standalone)').matches) || nav.standalone === true;
  }
  function suppressed() {
    if (standalone() || get(INSTALLED_KEY)) return true;
    var at = Number(get(KEY)) || 0;
    return at > 0 && Date.now() - at < DISMISS_DAYS * 864e5;
  }
  function iosSafari() {
    var ua = nav.userAgent || '';
    var ios = /iPhone|iPad|iPod/.test(ua) || (nav.platform === 'MacIntel' && nav.maxTouchPoints > 1);
    var otherBrowser = /CriOS|FxiOS|EdgiOS|OPiOS|OPT\/|GSA\/|YaBrowser|Line\/|FBAN|FBAV|Instagram|Twitter/i.test(ua);
    return ios && /Safari\//.test(ua) && !otherBrowser;
  }

  var deferred = null, banner = null, timer = 0;

  function css() {
    if (d.getElementById('os-install-style')) return;
    var st = d.createElement('style');
    st.id = 'os-install-style';
    st.textContent =
      '.os-install{position:fixed;left:50%;bottom:calc(12px + env(safe-area-inset-bottom,0px));transform:translateX(-50%);' +
      'z-index:9000;width:min(calc(100% - 20px),460px);display:grid;grid-template-columns:44px 1fr;gap:10px 12px;align-items:center;' +
      'padding:14px;border:1px solid rgba(172,207,222,.34);border-radius:14px;background:#0a2937;color:#f4efe6;' +
      'box-shadow:0 10px 30px rgba(0,0,0,.45);font:13px/1.6 "Yu Gothic","Hiragino Sans",sans-serif}' +
      '.os-install img{width:44px;height:44px;border-radius:10px}' +
      '.os-install strong{display:block;font-size:14px}' +
      '.os-install p{margin:2px 0 0;color:#8fb5c4;font-size:12px}' +
      '.os-install-actions{grid-column:1/-1;display:flex;justify-content:flex-end;gap:8px}' +
      '.os-install button{min-height:40px;padding:8px 16px;border-radius:999px;border:1px solid rgba(172,207,222,.34);' +
      'background:transparent;color:#f4efe6;font:inherit;cursor:pointer}' +
      '.os-install .os-install-primary{background:#f45d43;border-color:#f45d43;color:#fff;font-weight:700}' +
      '.os-install button:focus-visible{outline:2px solid #f4efe6;outline-offset:2px}';
    d.head.appendChild(st);
  }

  function close(remember) {
    if (remember) set(KEY, String(Date.now()));
    if (banner && banner.parentNode) banner.parentNode.removeChild(banner);
    banner = null;
  }

  function show(mode) {
    if (banner || suppressed() || !d.body) return;
    css();
    banner = d.createElement('aside');
    banner.className = 'os-install';
    banner.setAttribute('role', 'dialog');
    banner.setAttribute('aria-label', 'アプリのインストール');
    banner.setAttribute('data-os-install', mode);
    var text = mode === 'ios'
      ? '共有ボタン<span aria-hidden="true">（□↑）</span>から「ホーム画面に追加」を選ぶと、アプリのように開けます。'
      : 'ホーム画面から波予報をすぐ開けます。アプリストアは不要です。';
    banner.innerHTML =
      '<img src="/os-app-192.png" alt="" width="44" height="44">' +
      '<div><strong>沖縄サーファーOSをインストールしますか？</strong><p>' + text + '</p></div>' +
      '<div class="os-install-actions">' +
      '<button type="button" data-act="later">今はしない</button>' +
      (mode === 'ios'
        ? '<button type="button" class="os-install-primary" data-act="ok">OK</button>'
        : '<button type="button" class="os-install-primary" data-act="install">インストール</button>') +
      '</div>';
    banner.addEventListener('click', function (ev) {
      var act = ev.target && ev.target.getAttribute && ev.target.getAttribute('data-act');
      if (!act) return;
      if (act === 'install' && deferred) {
        var p = deferred;
        deferred = null;
        close(false);
        p.prompt();
        p.userChoice.then(function (r) {
          if (r && r.outcome === 'accepted') set(INSTALLED_KEY, '1');
          else set(KEY, String(Date.now()));
        }, function () {});
        return;
      }
      close(true);
    });
    banner.addEventListener('keydown', function (ev) { if (ev.key === 'Escape') close(true); });
    d.body.appendChild(banner);
  }

  function later(mode) {
    clearTimeout(timer);
    timer = setTimeout(function () { show(mode); }, DELAY_MS);
  }

  w.addEventListener('beforeinstallprompt', function (ev) {
    if (suppressed()) return; // let the browser behave normally; we stay quiet
    ev.preventDefault();
    deferred = ev;
    later('install');
  });
  w.addEventListener('appinstalled', function () {
    set(INSTALLED_KEY, '1');
    deferred = null;
    close(false);
  });

  if (iosSafari() && !suppressed() && !/^\/app\/?$/.test(location.pathname)) {
    if (d.readyState === 'loading') d.addEventListener('DOMContentLoaded', function () { later('ios'); });
    else later('ios');
  }
})();
