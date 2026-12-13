/* PHOTO REEL 問い合わせフォーム（外部ライブラリなし） */
(function () {
  'use strict';
  var form = document.querySelector('.pr-form');
  if (!form) return;
  // 受付開始まで送信を止める（data-paused を外すと再開）
  if (form.hasAttribute('data-paused')) {
    form.addEventListener('submit', function (e) { e.preventDefault(); });
    return;
  }
  var endpoint = form.getAttribute('data-endpoint') || form.action;
  var errBox = form.querySelector('.pr-form__errors');
  var btn = form.querySelector('.pr-form__submit');
  var capBox = form.querySelector('.pr-form__captcha');
  var done = document.querySelector('.pr-form__done');
  var captcha = 'none';
  var siteKey = '';

  function showErrors(list) {
    errBox.innerHTML = '';
    var ul = document.createElement('ul');
    list.forEach(function (m) { var li = document.createElement('li'); li.textContent = m; ul.appendChild(li); });
    errBox.appendChild(ul);
    errBox.hidden = false;
    errBox.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  function loadScript(src) {
    var s = document.createElement('script'); s.src = src; s.async = true; s.defer = true;
    document.head.appendChild(s);
  }

  function refreshToken() {
    return fetch(endpoint + '?action=token', { headers: { Accept: 'application/json' }, cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        form.elements.token.value = j.token || '';
        captcha = j.captcha || 'none';
        siteKey = j.site_key || '';
      });
  }

  // サイト制作部: 表示直後の通信を避けるため、フォームに初めて触れた時にトークンを取得する
  var prepared = false;
  function prepare() {
    if (prepared) return; prepared = true;
    form.removeEventListener('focusin', prepare);
    form.removeEventListener('pointerdown', prepare);
  refreshToken().then(function () {
    if (captcha === 'turnstile' && siteKey) {
      capBox.hidden = false;
      capBox.innerHTML = '<div class="cf-turnstile" data-sitekey="' + siteKey.replace(/"/g, '') + '" data-theme="dark" data-language="ja"></div>';
      loadScript('https://challenges.cloudflare.com/turnstile/v0/api.js');
    } else if (captcha === 'recaptcha' && siteKey) {
      loadScript('https://www.google.com/recaptcha/api.js?render=' + encodeURIComponent(siteKey));
    }
  }).catch(function () { /* 送信時に再取得する */ });
  }
  form.addEventListener('focusin', prepare);
  form.addEventListener('pointerdown', prepare);

  function recaptchaToken() {
    if (captcha !== 'recaptcha' || !window.grecaptcha) return Promise.resolve();
    return new Promise(function (res) {
      window.grecaptcha.ready(function () {
        window.grecaptcha.execute(siteKey, { action: 'contact' }).then(function (t) {
          var f = form.elements['g-recaptcha-response'];
          if (!f) { f = document.createElement('input'); f.type = 'hidden'; f.name = 'g-recaptcha-response'; form.appendChild(f); }
          f.value = t; res();
        });
      });
    });
  }

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    errBox.hidden = true;
    // ブラウザ側の簡単な確認（最終確認はサーバー側）
    var msgs = [];
    if (!form.elements.name.value.trim()) msgs.push('お名前を入力してください。');
    if (!form.elements.email.checkValidity() || !form.elements.email.value.trim()) msgs.push('メールアドレスを正しく入力してください。');
    if (!form.elements.product.value.trim()) msgs.push('商品・サービスの内容を入力してください。');
    if (!form.elements.agree.checked) msgs.push('プライバシーポリシーへの同意が必要です。');
    if (msgs.length) { showErrors(msgs); return; }

    btn.disabled = true;
    var label = btn.textContent;
    btn.textContent = '送信しています…';

    var ready = form.elements.token.value ? Promise.resolve() : refreshToken();
    ready.then(recaptchaToken).then(function () {
      return fetch(endpoint, {
        method: 'POST',
        body: new FormData(form),
        headers: { Accept: 'application/json', 'X-Requested-With': 'fetch' }
      });
    }).then(function (r) { return r.json(); })
      .then(function (j) {
        if (j.ok) {
          form.hidden = true;
          done.querySelector('.pr-form__receipt').textContent = j.receipt;
          if (!j.auto_reply) done.querySelector('.pr-form__mailnote').textContent = '';
          done.hidden = false;
          done.focus();
          if (window.gtag) window.gtag('event', 'generate_lead', { method: 'contact_form' });
        } else {
          showErrors(j.errors || [j.message || '送信できませんでした。']);
          refreshToken();
          if (window.turnstile) window.turnstile.reset();
        }
      })
      .catch(function () {
        showErrors(['通信に失敗しました。電波の良い所でもう一度お試しください。']);
      })
      .then(function () { btn.disabled = false; btn.textContent = label; });
  });
})();
