/* 九州サーファーKS 地域ブログ。JS が動かなくても一覧と記事はそのまま読める。
   一覧: 開いたら posts.json を取り直し、新しい記事があれば並べ直す（スマホで古い一覧が残らないように）。
   地点・ガイドページ: 近い地域の記事を3件までカードで出す。 */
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
    var li = el("li", "klb-item");
    li.setAttribute("data-region", p.region_slug || "");
    var a = el("a", "klb-card");
    a.href = url;
    if (img) {
      var i = el("img");
      i.src = img; i.alt = ""; i.width = 1200; i.height = 675; i.loading = "lazy"; i.decoding = "async";
      a.appendChild(i);
    }
    var body = el("span", "klb-card-body"), meta = el("span", "klb-meta");
    meta.appendChild(el("span", "klb-tag", "#" + (p.region || "")));
    meta.appendChild(el("span", "klb-cat", p.category_name || ""));
    var t = el("time", null, p.date_label || p.date || "");
    t.setAttribute("datetime", p.date || "");
    meta.appendChild(t);
    body.appendChild(meta);
    body.appendChild(el(heading || "h2", "klb-card-title", p.title || ""));
    body.appendChild(el("span", "klb-desc", p.description || ""));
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
      if (!doc || doc.schema !== "kyushu-local-blog-index-v1" || !Array.isArray(doc.posts)) throw new Error("bad index");
      return doc.posts;
    });
  }
  function regionFromUrl() {
    var m = /[?&]region=([a-z\-]+)/.exec(location.search);
    return m ? m[1] : "";
  }
  function setupIndex(list) {
    var status = document.querySelector("[data-klb-status]");
    var buttons = Array.prototype.slice.call(document.querySelectorAll(".klb-filter"));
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
    buttons.forEach(function (b) {
      b.addEventListener("click", function (e) {
        e.preventDefault();
        current = b.getAttribute("data-region") || "";
        if (history.replaceState) history.replaceState(null, "", current ? "?region=" + current : location.pathname);
        apply();
      });
    });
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
      var empty = document.querySelector(".klb-empty");
      if (empty && posts.length) empty.hidden = true;
      apply();
      }).catch(function () {});
    }
    refresh();
    window.addEventListener("pageshow", function (e) { if (e.persisted) refresh(); });
  }
  function setupBlock(block) {
    var list = block.querySelector("[data-klb-cards-list]");
    if (!list || list.getAttribute("data-done")) return;
    list.setAttribute("data-done", "1");
    var area = block.getAttribute("data-area") || "", region = block.getAttribute("data-region") || "";
    load().then(function (posts) {
      var rank = function (p) { return p.area === area ? 0 : p.region_slug === region ? 1 : 2; };
      var picked = posts.slice().sort(function (a, b) {
        return rank(a) - rank(b) || (a.id < b.id ? 1 : a.id > b.id ? -1 : 0);
      }).slice(0, 3);
      picked.forEach(function (p) { var c = card(p, "h3"); if (c) list.appendChild(c); });
    }).catch(function () {});
  }
  function cleanShareUrl(raw) {
    var u = new URL(raw);
    u.search = "";
    u.hash = "";
    return u.href;
  }
  function setupHeaderShare(root) {
    var button = root && root.querySelector("[data-klb-header-share-button]");
    var status = root && root.querySelector("[data-klb-header-share-status]");
    if (!button || button.getAttribute("data-done")) return;
    button.setAttribute("data-done", "1");
    var timer;
    function showStatus(text) {
      if (!status) return;
      status.textContent = text;
      status.hidden = !text;
      clearTimeout(timer);
      if (text) {
        timer = setTimeout(function () {
          status.textContent = "";
          status.hidden = true;
        }, 2200);
      }
    }
    button.addEventListener("click", function () {
      if (button.disabled) return;
      button.disabled = true;
      showStatus("");
      var canonicalEl = document.querySelector('link[rel="canonical"]');
      var canonical = canonicalEl && canonicalEl.getAttribute("href");
      var url = cleanShareUrl(canonical || window.location.href);
      var title = document.title || "九州サーファーKS";
      var copied = false;
      function finish() {
        button.disabled = false;
        if (!copied && status && status.textContent !== "") showStatus("");
      }
      function fallbackCopy() {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
          return navigator.clipboard.writeText(url).then(function () {
            copied = true;
            showStatus("リンクをコピーしました");
          }, function () {
            window.prompt("このページのURLをコピーしてください", url);
          });
        }
        window.prompt("このページのURLをコピーしてください", url);
        return Promise.resolve();
      }
      var action;
      if (typeof navigator.share === "function" && (typeof navigator.canShare !== "function" || navigator.canShare({ title: title, url: url }))) {
        action = navigator.share({ title: title, url: url }).catch(function (err) {
          if (err && err.name === "AbortError") return;
          return fallbackCopy();
        });
      } else {
        action = fallbackCopy();
      }
      Promise.resolve(action).then(finish, finish);
    });
  }
  function start() {
    var list = document.querySelector("[data-klb-list]");
    if (list) setupIndex(list);
    Array.prototype.forEach.call(document.querySelectorAll("[data-klb-cards]"), setupBlock);
    Array.prototype.forEach.call(document.querySelectorAll("[data-klb-header-share]"), setupHeaderShare);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
