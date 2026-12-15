/* PHOTO REEL — no dependencies */
(function () {
  "use strict";
  var doc = document.documentElement;

  /* nav */
  var toggle = document.querySelector(".nav-toggle");
  if (toggle) {
    var setOpen = function (open) {
      doc.classList.toggle("nav-open", open);
      toggle.setAttribute("aria-expanded", String(open));
      toggle.setAttribute("aria-label", open ? "メニューを閉じる" : "メニューを開く");
    };
    toggle.addEventListener("click", function () { setOpen(!doc.classList.contains("nav-open")); });
    document.querySelectorAll(".global-nav a").forEach(function (a) { a.addEventListener("click", function () { setOpen(false); }); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") setOpen(false); });
  }

  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var hasIO = "IntersectionObserver" in window;

  /* videos: サンプル動画部が /media/samples/ に置いた名前だけを読み込む。
     manifest.json の "videos" に名前（例 "hero"）があれば name.mp4 と name.jpg(poster) を使う。
     無い間はSVGのポスター画像だけを表示し、存在しないファイルを読みに行かない。 */
  var MEDIA = "/media/samples/";
  var videos = Array.prototype.slice.call(document.querySelectorAll("video.lazy-video[data-video]"));
  function loadVideo(v) {
    if (v.dataset.loaded || !v.dataset.ready) return;
    v.dataset.loaded = "1";
    v.src = MEDIA + v.dataset.video + ".mp4";
  }
  function play(v) { if (reduce || !v.dataset.ready) return; var p = v.play(); if (p && p.catch) p.catch(function () {}); }
  function startVideos(names) {
    videos.forEach(function (v) {
      if (names.indexOf(v.dataset.video) === -1) return;
      v.dataset.ready = "1";
      v.poster = MEDIA + v.dataset.video + ".jpg";
    });
    videos.filter(function (v) { return v.hasAttribute("data-eager"); }).forEach(function (v) { loadVideo(v); play(v); });
    if (hasIO) {
      var vio = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          var v = en.target;
          if (en.isIntersecting) { loadVideo(v); play(v); } else if (!v.paused) { v.pause(); }
        });
      }, { rootMargin: "200px 0px", threshold: 0.2 });
      videos.forEach(function (v) { if (v.dataset.ready) vio.observe(v); });
    }
  }
  if (videos.length && window.fetch) {
    fetch(MEDIA + "manifest.json", { cache: "no-cache" })
      .then(function (r) { return r.ok ? r.json() : { videos: [] }; })
      .then(function (j) { startVideos(Array.isArray(j.videos) ? j.videos : []); })
      .catch(function () {});
  }

  /* wide videos: /media/works/ の横長動画。見える位置に来たら読み込んで再生する */
  var wides = Array.prototype.slice.call(document.querySelectorAll("video.wide-video[data-src]"));
  if (wides.length && hasIO) {
    var wio = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        var v = en.target;
        if (en.isIntersecting) {
          if (!v.dataset.loaded) { v.dataset.loaded = "1"; v.src = v.dataset.src; }
          if (!reduce) { var p = v.play(); if (p && p.catch) p.catch(function () {}); }
        } else if (!v.paused) { v.pause(); }
      });
    }, { rootMargin: "200px 0px", threshold: 0.2 });
    wides.forEach(function (v) { wio.observe(v); });
  } else {
    wides.forEach(function (v) { v.src = v.dataset.src; v.controls = true; });
  }

  /* reveal */
  var rev = document.querySelectorAll(".reveal");
  if (hasIO && !reduce) {
    var rio = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) { if (en.isIntersecting) { en.target.classList.add("in"); rio.unobserve(en.target); } });
    }, { rootMargin: "0px 0px -8% 0px" });
    rev.forEach(function (el) { rio.observe(el); });
  } else {
    rev.forEach(function (el) { el.classList.add("in"); });
  }

  /* fixed CTA on mobile: show after hero, hide near contact */
  var cta = document.querySelector(".fixed-cta");
  var hero = document.getElementById("hero");
  var contact = document.getElementById("contact");
  if (cta && hero && contact && hasIO) {
    var heroOut = false, contactIn = false;
    var upd = function () { cta.classList.toggle("show", heroOut && !contactIn); };
    new IntersectionObserver(function (e) { heroOut = !e[0].isIntersecting; upd(); }).observe(hero);
    new IntersectionObserver(function (e) { contactIn = e[0].isIntersecting; upd(); }).observe(contact);
  }

})();

/* 共有ボタン: Web Share API、使えない時はURLをコピー */
(function () {
  document.querySelectorAll('[data-share]').forEach(function (btn) {
    var msg = btn.parentNode.querySelector('.share-msg');
    function say(t) { if (msg) { msg.textContent = t; setTimeout(function () { msg.textContent = ''; }, 4000); } }
    btn.addEventListener('click', function () {
      var url = location.href.split('#')[0];
      var data = { title: document.title, url: url };
      if (navigator.share) {
        navigator.share(data).catch(function (e) { if (e && e.name !== 'AbortError') copy(); });
      } else { copy(); }
      function copy() {
        if (navigator.clipboard && window.isSecureContext) {
          navigator.clipboard.writeText(url).then(function () { say('URLをコピーしました'); }, function () { say(url); });
        } else { say(url); }
      }
    });
  });
})();
