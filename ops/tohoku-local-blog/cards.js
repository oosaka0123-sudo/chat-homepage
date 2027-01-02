/* 東北サーファーKS 地域ブログの記事カード。地点ページ・ガイドページのフッターの手前に置いた
   <section data-tlb-cards data-region="地域の英字名" data-spot="地点ID" hidden> に、同じ地域の新しい記事を4件まで並べる。
   トップページの <section data-tlb-cards data-region="all" data-limit="4" hidden> には、全地域の新着記事を新しい順に
   data-limit 件（1〜6、既定4）並べる。記事が無い・読めないときは何も出さない（section は隠れたまま）。 */
(function () {
  "use strict";
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function safeUrl(u) {
    return typeof u === "string" && /^\/local-blog\/[a-z0-9\-\/.]+(?:\?v=[0-9a-f]{6,16})?$/.test(u) && u.indexOf("..") < 0 ? u : "";
  }
  function card(p) {
    var url = safeUrl(p.url), img = safeUrl(p.image);
    if (!url) return null;
    var li = el("li", "tlb-item"), a = el("a", "tlb-card");
    a.href = url;
    if (img) {
      var i = el("img");
      i.src = img; i.alt = ""; i.width = 1200; i.height = 675; i.loading = "lazy"; i.decoding = "async";
      a.appendChild(i);
    }
    var body = el("span", "tlb-card-body"), meta = el("span", "tlb-meta");
    meta.appendChild(el("span", "tlb-tag", "#" + (p.region || "")));
    meta.appendChild(el("span", "tlb-cat", p.category_name || ""));
    var t = el("time", null, p.date_label || p.date || "");
    t.setAttribute("datetime", p.date || "");
    meta.appendChild(t);
    body.appendChild(meta);
    body.appendChild(el("h3", "tlb-card-title", p.title || ""));
    body.appendChild(el("span", "tlb-desc", p.description || ""));
    a.appendChild(body);
    li.appendChild(a);
    return li;
  }
  function fill(blocks, doc) {
    if (/^[0-9a-f]{6,40}$/.test(doc.version || "") && !document.querySelector("link[data-tlb-css]")) {
      var css = document.createElement("link");
      css.rel = "stylesheet"; css.href = "/local-blog/local-blog.css?v=" + doc.version; css.setAttribute("data-tlb-css", "1");
      document.head.appendChild(css);
    }
    blocks.forEach(function (block) {
      var list = block.querySelector("[data-tlb-cards-list]");
      if (!list || list.getAttribute("data-done")) return;
      var region = block.getAttribute("data-region") || "", spot = block.getAttribute("data-spot") || "";
      var all = region === "all", limit = parseInt(block.getAttribute("data-limit") || "4", 10);
      if (!(limit >= 1 && limit <= 6)) limit = 4;
      var picked = doc.posts.filter(function (p) { return all || (region && p.region_slug === region); });
      picked.sort(function (a, b) {
        var sa = (a.spots || []).indexOf(spot) >= 0 ? 0 : 1, sb = (b.spots || []).indexOf(spot) >= 0 ? 0 : 1;
        return sa - sb || (a.id < b.id ? 1 : a.id > b.id ? -1 : 0);
      });
      picked.slice(0, limit).forEach(function (p) { var c = card(p); if (c) list.appendChild(c); });
      list.setAttribute("data-done", "1");
      if (list.children.length) block.hidden = false;
    });
  }
  function start() {
    var blocks = Array.prototype.slice.call(document.querySelectorAll("[data-tlb-cards]"));
    if (!blocks.length || !window.fetch) return;
    fetch("/local-blog/posts.json?t=" + Date.now(), { cache: "no-store", credentials: "omit" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (doc) {
      if (!doc || doc.schema !== "tohoku-local-blog-index-v1" || !Array.isArray(doc.posts)) return;
      fill(blocks, doc);
    }).catch(function () {});
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
