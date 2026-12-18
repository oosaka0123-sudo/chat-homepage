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

  /* Videos stay lazy-loaded. The visible play/pause button also works with
     reduced motion, autoplay blocking, and keyboard navigation. */
  var MEDIA = "/media/samples/";
  var videos = Array.prototype.slice.call(document.querySelectorAll("video.lazy-video[data-video],video.wide-video[data-src]"));
  function loadVideo(v) {
    if (v.dataset.loaded || !v.dataset.ready) return;
    v.dataset.loaded = "1";
    v.src = v.dataset.src || MEDIA + v.dataset.video + ".mp4";
  }
  function play(v, manual) {
    if (!v.dataset.ready || (!manual && (reduce || v.dataset.userPaused))) return;
    loadVideo(v);
    var p = v.play();
    if (p && p.catch) p.catch(function () {});
  }
  function enableVideo(v) {
    v.dataset.ready = "1";
    var button = v.parentNode.querySelector(".g-play");
    if (!button) return;
    var use = button.querySelector("use");
    var label = v.getAttribute("aria-label") || "動画";
    function sync() {
      button.setAttribute("aria-label", label + (v.paused ? "を再生" : "を一時停止"));
      use.setAttribute("href", v.paused ? "#i-play" : "#i-pause");
    }
    button.hidden = false;
    button.addEventListener("click", function () {
      if (v.paused) {
        delete v.dataset.userPaused;
        play(v, true);
      } else {
        v.dataset.userPaused = "1";
        v.pause();
      }
    });
    v.addEventListener("play", sync);
    v.addEventListener("pause", sync);
    v.addEventListener("ended", sync);
    sync();
  }
  var vio = hasIO ? new IntersectionObserver(function (entries) {
    entries.forEach(function (en) {
      var v = en.target;
      if (en.isIntersecting) play(v, false);
      else if (!v.paused) v.pause();
    });
  }, { rootMargin: "200px 0px", threshold: 0.2 }) : null;
  function register(v) {
    enableVideo(v);
    if (v.hasAttribute("data-eager")) play(v, false);
    if (vio) vio.observe(v);
  }
  videos.filter(function(v) { return !!v.dataset.src; }).forEach(register);
  if (videos.length && window.fetch) {
    fetch(MEDIA + "manifest.json", { cache: "no-cache" })
      .then(function (r) { return r.ok ? r.json() : { videos: [] }; })
      .then(function (j) {
        var names = Array.isArray(j.videos) ? j.videos : [];
        videos.filter(function(v) { return names.indexOf(v.dataset.video) !== -1; }).forEach(register);
      }).catch(function () {});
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
