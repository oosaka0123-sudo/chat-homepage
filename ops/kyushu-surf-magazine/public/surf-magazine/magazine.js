/* 九州サーフィンマガジン独立スクリプト（/surf-magazine/ 専用）。
   既存地域ブログには一切関与しない。JS無効時でも一覧・記事本文は静的HTMLで閲覧可能。 */
(function () {
  "use strict";
  var INDEX_URL = "/surf-magazine/posts.json";
  var SCHEMA = "kyushu-surf-magazine-index-v1";
  var DEFAULT_LIMIT = 4;

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function safeMagUrl(u) {
    return typeof u === "string" && /^\/surf-magazine\/[a-z0-9\-\/.]+$/.test(u) && u.indexOf("..") < 0 ? u : "";
  }

  function normalizeTags(post) {
    var out = [];
    var seen = {};
    if (Array.isArray(post && post.tags)) {
      post.tags.forEach(function (raw) {
        if (typeof raw !== "string") return;
        var s = raw.trim().replace(/^#/, "");
        if (!s || seen[s]) return;
        seen[s] = true;
        out.push(s);
      });
    }
    return out;
  }

  function rankPostForContext(post, spot, area, region) {
    if (!spot && !area && !region) return 0;
    if (spot && Array.isArray(post.spots) && post.spots.indexOf(spot) >= 0) return 0;
    if (area && post.area === area) return 1;
    if (region && post.region_slug === region) return 2;
    if (post.region_slug === "kyushu") return 3;
    return 4;
  }

  function selectPostsForBlock(posts, spot, area, region, limit) {
    var maxItems = Number(limit) > 0 ? Number(limit) : DEFAULT_LIMIT;
    var seen = {};
    var unique = [];
    (posts || []).forEach(function (p) {
      if (!p || !p.id || seen[p.id]) return;
      seen[p.id] = true;
      unique.push(p);
    });
    return unique.slice().sort(function (a, b) {
      var ra = rankPostForContext(a, spot, area, region);
      var rb = rankPostForContext(b, spot, area, region);
      if (ra !== rb) return ra - rb;
      var da = String(a.date || "") + "|" + String(a.id || "");
      var db = String(b.date || "") + "|" + String(b.id || "");
      return da < db ? 1 : da > db ? -1 : 0;
    }).slice(0, maxItems);
  }

  function buildCard(post, headingTag, includeDesc) {
    var url = safeMagUrl(post.url);
    var imgUrl = safeMagUrl(post.image);
    if (!url) return null;
    var tags = normalizeTags(post);
    var li = el("li", "ksm-item");
    li.setAttribute("data-category", post.category || "");
    li.setAttribute("data-region", post.region_slug || "");
    li.setAttribute("data-tags", tags.join(","));

    var a = el("a", "ksm-card");
    a.href = url;

    if (imgUrl) {
      var media = el("span", "ksm-card-media");
      var img = el("img");
      img.src = imgUrl;
      img.alt = post.image_alt || "";
      img.width = 1200;
      img.height = 675;
      img.loading = "lazy";
      img.decoding = "async";
      media.appendChild(img);
      a.appendChild(media);
    }

    var body = el("span", "ksm-card-body");
    var meta = el("span", "ksm-meta");
    if (post.category_name) {
      meta.appendChild(el("span", "ksm-cat", post.category_name));
    }
    var timeEl = el("time", "ksm-date", post.date_label || post.date || "");
    timeEl.setAttribute("datetime", post.date || "");
    meta.appendChild(timeEl);
    body.appendChild(meta);

    body.appendChild(el(headingTag || "h3", "ksm-card-title", post.title || ""));
    if (includeDesc && post.description) {
      body.appendChild(el("span", "ksm-desc", post.description));
    }
    if (tags.length) {
      var tagWrap = el("span", "ksm-tags");
      tags.slice(0, 3).forEach(function (tg) {
        tagWrap.appendChild(el("span", "ksm-tag-pill", "#" + tg));
      });
      body.appendChild(tagWrap);
    }

    a.appendChild(body);
    li.appendChild(a);
    return li;
  }

  var cachedPromise = null;
  function loadPosts() {
    if (cachedPromise) return cachedPromise;
    if (typeof window === "undefined" || !window.fetch) {
      return Promise.reject(new Error("fetch unavailable"));
    }
    cachedPromise = fetch(INDEX_URL + "?t=" + Date.now(), { cache: "no-store", credentials: "omit" })
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .then(function (doc) {
        if (!doc || doc.schema !== SCHEMA || !Array.isArray(doc.posts)) {
          throw new Error("invalid surf-magazine index");
        }
        return doc.posts;
      });
    return cachedPromise;
  }

  function queryParam(name) {
    try {
      return (new URLSearchParams(location.search).get(name) || "").trim();
    } catch (_) {
      return "";
    }
  }

  function setupIndex(list) {
    var status = document.querySelector("[data-ksm-status]");
    var catButtons = Array.prototype.slice.call(document.querySelectorAll(".ksm-filter[data-category]"));
    var regButtons = Array.prototype.slice.call(document.querySelectorAll(".ksm-filter[data-region]"));
    var tagBar = document.querySelector("[data-ksm-tag-filters]");

    var currentCat = queryParam("category");
    var currentRegion = queryParam("region");
    var currentTag = queryParam("tag").replace(/^#/, "");

    function syncUrl() {
      if (!history.replaceState) return;
      var q = new URLSearchParams();
      if (currentCat) q.set("category", currentCat);
      if (currentRegion) q.set("region", currentRegion);
      if (currentTag) q.set("tag", currentTag);
      var qs = q.toString();
      history.replaceState(null, "", qs ? "?" + qs : location.pathname);
    }

    function apply() {
      var shown = 0;
      Array.prototype.forEach.call(list.children, function (li) {
        var cOk = !currentCat || li.getAttribute("data-category") === currentCat;
        var rOk = !currentRegion || li.getAttribute("data-region") === currentRegion;
        var tags = (li.getAttribute("data-tags") || "").split(",").filter(Boolean);
        var tOk = !currentTag || tags.indexOf(currentTag) >= 0;
        var visible = cOk && rOk && tOk;
        li.hidden = !visible;
        if (visible) shown++;
      });
      catButtons.forEach(function (b) {
        b.setAttribute("aria-pressed", String((b.getAttribute("data-category") || "") === currentCat));
      });
      regButtons.forEach(function (b) {
        b.setAttribute("aria-pressed", String((b.getAttribute("data-region") || "") === currentRegion));
      });
      if (tagBar) {
        Array.prototype.forEach.call(tagBar.querySelectorAll(".ksm-tag-filter"), function (b) {
          b.setAttribute("aria-pressed", String((b.getAttribute("data-tag") || "") === currentTag));
        });
      }
      if (status) {
        if ((currentCat || currentRegion || currentTag) && !shown) {
          status.textContent = "条件に一致する記事はまだありません。";
        } else if (currentCat || currentRegion || currentTag) {
          status.textContent = "絞り込み結果：" + shown + "件";
        } else {
          status.textContent = "";
        }
      }
    }

    function buildTagFilters(posts) {
      if (!tagBar) return;
      var counts = {};
      var order = [];
      posts.forEach(function (p) {
        normalizeTags(p).forEach(function (tg) {
          if (!counts[tg]) order.push(tg);
          counts[tg] = (counts[tg] || 0) + 1;
        });
      });
      order.sort(function (a, b) { return counts[b] - counts[a]; });
      tagBar.textContent = "";
      if (!order.length) return;
      var allBtn = el("button", "ksm-tag-filter", "タグすべて");
      allBtn.type = "button";
      allBtn.setAttribute("data-tag", "");
      allBtn.setAttribute("aria-pressed", String(!currentTag));
      allBtn.addEventListener("click", function () {
        currentTag = "";
        syncUrl();
        apply();
      });
      tagBar.appendChild(allBtn);
      order.slice(0, 14).forEach(function (tg) {
        var btn = el("button", "ksm-tag-filter", "#" + tg);
        btn.type = "button";
        btn.setAttribute("data-tag", tg);
        btn.setAttribute("aria-pressed", String(currentTag === tg));
        btn.addEventListener("click", function () {
          currentTag = currentTag === tg ? "" : tg;
          syncUrl();
          apply();
        });
        tagBar.appendChild(btn);
      });
    }

    catButtons.forEach(function (b) {
      b.addEventListener("click", function (e) {
        e.preventDefault();
        currentCat = b.getAttribute("data-category") || "";
        syncUrl();
        apply();
      });
    });
    regButtons.forEach(function (b) {
      b.addEventListener("click", function (e) {
        e.preventDefault();
        currentRegion = b.getAttribute("data-region") || "";
        syncUrl();
        apply();
      });
    });

    apply();
    loadPosts().then(function (posts) {
      buildTagFilters(posts);
      var ids = posts.map(function (p) { return p.id; }).join(",");
      if (ids !== (list.getAttribute("data-ids") || "")) {
        var frag = document.createDocumentFragment();
        posts.forEach(function (p) {
          var c = buildCard(p, "h2", true);
          if (c) frag.appendChild(c);
        });
        list.textContent = "";
        list.appendChild(frag);
        list.setAttribute("data-ids", ids);
      }
      apply();
    }).catch(function () {});
  }

  function setupBlock(block) {
    var list = block.querySelector("[data-ksm-cards-list]");
    if (!list || list.getAttribute("data-done")) return;
    list.setAttribute("data-done", "1");
    var spot = block.getAttribute("data-spot") || "";
    var area = block.getAttribute("data-area") || "";
    var region = block.getAttribute("data-region") || "";
    var limit = Number(block.getAttribute("data-limit")) || DEFAULT_LIMIT;
    loadPosts().then(function (posts) {
      var picked = selectPostsForBlock(posts, spot, area, region, limit);
      if (!picked.length) return;
      var frag = document.createDocumentFragment();
      picked.forEach(function (p) {
        var c = buildCard(p, "h3", false);
        if (c) frag.appendChild(c);
      });
      list.textContent = "";
      list.appendChild(frag);
    }).catch(function () {});
  }

  function cleanShareUrl(raw) {
    try {
      var u = new URL(raw);
      u.search = "";
      u.hash = "";
      return u.href;
    } catch (_) {
      return String(raw || "").split("#")[0].split("?")[0];
    }
  }

  function initHeaderShare(root) {
    var button = root && root.querySelector("[data-share-button]");
    var status = root && root.querySelector("[data-share-status]");
    if (!button || button.getAttribute("data-share-bound")) return;
    button.setAttribute("data-share-bound", "1");
    var timer = null;

    function showStatus(text) {
      if (!status) return;
      status.textContent = text;
      if ("hidden" in status) status.hidden = !text;
      if (timer) clearTimeout(timer);
      if (text) {
        timer = setTimeout(function () {
          status.textContent = "";
          if ("hidden" in status) status.hidden = true;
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
      var title = document.title || "九州サーフィンマガジン";
      var copied = false;

      function done() {
        button.disabled = false;
        if (!copied && status && status.textContent !== "") showStatus("");
      }

      function fallbackCopy() {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
          return navigator.clipboard.writeText(url).then(function () {
            copied = true;
            showStatus("リンクをコピーしました");
          }).catch(function () {
            window.prompt("このページのURLをコピーしてください", url);
          }).then(done, done);
        }
        window.prompt("このページのURLをコピーしてください", url);
        done();
      }

      if (typeof navigator.share === "function" && (typeof navigator.canShare !== "function" || navigator.canShare({ title: title, url: url }))) {
        navigator.share({ title: title, url: url }).then(done, function (err) {
          if (err && err.name === "AbortError") {
            done();
            return;
          }
          fallbackCopy();
        });
        return;
      }
      fallbackCopy();
    });
  }

  function start() {
    var idx = document.querySelector("[data-ksm-list]");
    if (idx) setupIndex(idx);
    Array.prototype.forEach.call(document.querySelectorAll("[data-ksm-cards]"), setupBlock);
    Array.prototype.forEach.call(document.querySelectorAll("[data-ksm-share-root]"), initHeaderShare);
  }

  if (typeof window !== "undefined") {
    window.__ksSurfMagazine = {
      normalizeTags: normalizeTags,
      rankPostForContext: rankPostForContext,
      selectPostsForBlock: selectPostsForBlock
    };
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
    else start();
  }
})();
