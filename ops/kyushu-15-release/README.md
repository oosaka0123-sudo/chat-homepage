# 九州15地点静的差分公開

Source: kyushu-surfer-ks #61 (merged 6b6bbfe03cd21fbfd8a3d22a2789c55488fa70ff).
The candidate directory contains only public-facing generated sections, new
pages, and browser assets for this release; no private backend repository or
credentials. #260 prepares all 15 data files before this release.

Read-only plan snapshots the 36 existing public HTML pages, PWA/robots/sitemap,
two current reference-ranking assets; stages 48 targets from the latest
public versions. No full-site preview upload. Existing media, external links,
articles, analytics and search files are preserved, with narrowly scoped
menu/ranking/forecast/SEO edits. New assets/paths must not already exist.
The existing Kyushu-only Lolipop FTPS path and Actions concurrency are used.
All pre-existing inputs must match FTPS bytes, all 15 forecast JSONs must be
same-generation and fresh, old files are backed up, upload order is assets,
new pages, existing pages, home, PWA/SEO. Byte and browser checks gate success;
failure rolls back changed files and only removes files created by this release.
No paid APIs or other-region modifications.
