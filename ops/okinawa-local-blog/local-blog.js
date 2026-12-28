/* 沖縄サーファーOS 地域ブログ。JS が動かなくても一覧と記事はそのまま読める。
   一覧: 開いたら posts.json を取り直し、新しい記事があれば並べ直す（スマホで古い一覧が残らないように）。
   地点・ガイドページ: 近い地域の記事を3件までカードで出す。
   共有ボタン: スマホは共有シート、ほかはURLをコピー。 */
(function () {
  "use strict";
  var INDEX = "/local-blog/posts.json";
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function safeUrl(u) {
    return typeof u === "string" && /^\/local-blog\/[a-z0-9\-\/.]+$/.test(u) && u.indexOf("..") < 0 ? u : "";
  }
  function card(p, heading) {
    var url = safeUrl(p.url), img = safeUrl(p.image);
    if (!url) return null;
    var li = el("li", "olb-item");
    li.setAttribute("data-region", p.region_slug || "");
    var a = el("a", "olb-card");
    a.href = url;
    if (img) {
      var i = el("img");
      i.src = img; i.alt = ""; i.width = 1200; i.height = 675; i.loading = "lazy"; i.decoding = "async";
      a.appendChild(i);
    }
    var body = el("span", "olb-card-body"), meta = el("span", "olb-meta");
    meta.appendChild(el("span", "olb-tag", "#" + (p.region || "")));
    meta.appendChild(el("span", "olb-cat", p.category_name || ""));
    var t = el("time", null, p.date_label || p.date || "");
    t.setAttribute("datetime", p.date || "");
    meta.appendChild(t);
    body.appendChild(meta);
    body.appendChild(el(heading || "h2", "olb-card-title", p.title || ""));
    body.appendChild(el("span", "olb-desc", p.description || ""));
    a.appendChild(body);
    li.appendChild(a);
    return li;
  }
  function load() {
    var url = INDEX + "?t=" + Date.now();
    if (!window.fetch) return Promise.reject(new Error("no fetch"));
    return fetch(url, { cache: "no-store", credentials: "omit" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (doc) {
      if (!doc || doc.schema !== "okinawa-local-blog-index-v1" || !Array.isArray(doc.posts)) throw new Error("bad index");
      return doc.posts;
    });
  }
  function regionFromUrl() {
    var m = /[?&]region=([a-z\-]+)/.exec(location.search);
    return m ? m[1] : "";
  }
  function setupFilterScroll(nav, origButtons, onSelect) {
    if (!nav || !origButtons.length) return;
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (nav.scrollWidth <= nav.clientWidth + 4) return;
    var firstOrig = origButtons[0];
    var clones = [];
    origButtons.forEach(function (b) {
      var c = b.cloneNode(true);
      c.setAttribute("data-olb-clone", "1");
      c.setAttribute("aria-hidden", "true");
      c.setAttribute("tabindex", "-1");
      c.addEventListener("click", function (e) {
        e.preventDefault();
        onSelect(c.getAttribute("data-region") || "");
      });
      nav.appendChild(c);
      clones.push(c);
    });
    var firstClone = clones[0];
    var loopWidth = firstClone.offsetLeft - firstOrig.offsetLeft;
    if (!(loopWidth > 0)) return;
    var pos = nav.scrollLeft || 0;
    var paused = false;
    var resumeTimer = 0;
    var lastTime = 0;
    function pause() {
      paused = true;
      if (resumeTimer) { clearTimeout(resumeTimer); resumeTimer = 0; }
    }
    function scheduleResume() {
      if (resumeTimer) clearTimeout(resumeTimer);
      resumeTimer = setTimeout(function () {
        pos = nav.scrollLeft % loopWidth;
        lastTime = 0;
        paused = false;
      }, 2500);
    }
    ["pointerdown", "touchstart", "mouseenter", "focusin", "wheel"].forEach(function (ev) {
      nav.addEventListener(ev, pause, { passive: true });
    });
    ["pointerup", "touchend", "mouseleave", "focusout"].forEach(function (ev) {
      nav.addEventListener(ev, scheduleResume, { passive: true });
    });
    if (window.requestAnimationFrame) {
      var step = function (now) {
        if (!paused && !document.hidden) {
          if (!lastTime) lastTime = now;
          var dt = Math.min((now - lastTime) / 1000, 0.05);
          lastTime = now;
          pos += 22 * dt;
          if (pos >= loopWidth) pos -= loopWidth;
          nav.scrollLeft = pos;
        } else {
          lastTime = now;
        }
        window.requestAnimationFrame(step);
      };
      window.requestAnimationFrame(step);
    }
    return clones;
  }
  function setupIndex(list) {
    var status = document.querySelector("[data-olb-status]");
    var filterNav = document.querySelector(".olb-filters");
    var origButtons = Array.prototype.slice.call(document.querySelectorAll(".olb-filter"));
    var buttons = origButtons.slice();
    var current = regionFromUrl();
    function apply() {
      var shown = 0;
      Array.prototype.forEach.call(list.children, function (li) {
        var ok = !current || li.getAttribute("data-region") === current;
        li.hidden = !ok;
        if (ok) shown++;
      });
      buttons.forEach(function (b) {
        b.setAttribute("aria-pressed", String((b.getAttribute("data-region") || "") === current));
      });
      if (status) status.textContent = current && !shown ? "この地域の記事はまだありません。" : "";
    }
    function selectRegion(region) {
      current = region;
      if (history.replaceState) history.replaceState(null, "", current ? "?region=" + current : location.pathname);
      apply();
    }
    origButtons.forEach(function (b) {
      b.addEventListener("click", function (e) {
        e.preventDefault();
        selectRegion(b.getAttribute("data-region") || "");
      });
    });
    var clones = setupFilterScroll(filterNav, origButtons, selectRegion);
    if (clones && clones.length) buttons = origButtons.concat(clones);
    apply();
    function refresh() {
      load().then(function (posts) {
      var ids = posts.map(function (p) { return p.id; }).join(",");
      if (ids === (list.getAttribute("data-ids") || "")) return;
      var frag = document.createDocumentFragment();
      posts.forEach(function (p) { var c = card(p, "h2"); if (c) frag.appendChild(c); });
      list.textContent = "";
      list.appendChild(frag);
      list.setAttribute("data-ids", ids);
      var empty = document.querySelector(".olb-empty");
      if (empty && posts.length) empty.hidden = true;
      apply();
      }).catch(function () {});
    }
    refresh();
    window.addEventListener("pageshow", function (e) { if (e.persisted) refresh(); });
  }
  function setupBlock(block) {
    var list = block.querySelector("[data-olb-cards-list]");
    if (!list || list.getAttribute("data-done")) return;
    list.setAttribute("data-done", "1");
    var area = block.getAttribute("data-area") || "", region = block.getAttribute("data-region") || "";
    load().then(function (posts) {
      var rank = function (p) { return p.area === area ? 0 : p.region_slug === region ? 1 : 2; };
      var picked = posts.slice().sort(function (a, b) {
        return rank(a) - rank(b) || (a.id < b.id ? 1 : a.id > b.id ? -1 : 0);
      }).slice(0, 4);
      picked.forEach(function (p) { var c = card(p, "h3"); if (c) list.appendChild(c); });
    }).catch(function () {});
  }
  function setupShare(box) {
    var button = box.querySelector("[data-olb-share-button]"), status = box.querySelector("[data-olb-share-status]");
    if (!button) return;
    button.addEventListener("click", function () {
      var url = location.origin + location.pathname, title = document.title;
      function say(t) { if (status) status.textContent = t; }
      if (navigator.share) {
        navigator.share({ title: title, url: url }).catch(function () {});
      } else if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(url).then(function () { say("URLをコピーしました"); }, function () { say(url); });
      } else {
        say(url);
      }
    });
  }
  function start() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-olb-share]"), setupShare);
    var list = document.querySelector("[data-olb-list]");
    if (list) setupIndex(list);
    Array.prototype.forEach.call(document.querySelectorAll("[data-olb-cards]"), setupBlock);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
