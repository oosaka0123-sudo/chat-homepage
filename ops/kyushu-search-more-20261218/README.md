# Kyushu: four more pages in search (2026-12-18)

Approved by まこ on 2026-12-18 (「全部おすすめで OK」, question 3).

Shows `/blog/`, `/about/`, `/privacy/` and `/contact/` on kyushu.rss7.net in search. `/contact/thanks/` and `/app/` stay hidden.

- Pages: `noindex,nofollow` becomes `index,follow` with a canonical link, the preview footer and notice go,
  and the privacy page says 「このサイトでは」 instead of 「開発プレビューでは」. The release stops if a page loads an analytics script.
- `robots.txt`: exact `Allow: /blog/$` style lines (plus any asset these pages load that is not allowed yet). `Disallow: /` stays.
- `sitemap.xml`: the four URLs, placed before the local blog's marked block.

Run `.github/workflows/kyushu-search-more-20261218.yml` by hand on main: `preflight`, then `publish`, both with the merged commit as `approved_sha`.
Pull requests run the offline tests and a read-only HTTPS check. It shares the `kyushu-lolipop-publication` queue with the other Kyushu writers.
