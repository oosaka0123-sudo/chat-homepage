import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const hashes = {
  "katakai": "8dd9872916949ec3fe34bcc764ff077ee57b71b16f88d8df19e3c074721cd667",
  "ichinomiya": "8dd9872916949ec3fe34bcc764ff077ee57b71b16f88d8df19e3c074721cd667",
  "taito": "8dd9872916949ec3fe34bcc764ff077ee57b71b16f88d8df19e3c074721cd667",
  "onjuku": "7c72ccf89097c7c6884379a171a585126e92f367744f93e559ab412eb101968b",
  "kamogawa-maruki": "7c72ccf89097c7c6884379a171a585126e92f367744f93e559ab412eb101968b",
  "kugenuma": "c612e566c9b7603f8382a91840e0429d7c50225b4ec12524a5f4272dd279b23f",
  "yuigahama": "c612e566c9b7603f8382a91840e0429d7c50225b4ec12524a5f4272dd279b23f"
};
const anchor = '<section class="forecast-section" aria-labelledby="forecast-title">';
const fragmentRE = /<div class="ks-(?:chiba-north|chiba-south|shonan)-line-wrap">[\s\S]*?<\/div>/g;
const canonical = slug => '<link rel="canonical" href="https://kanto.rss7.net/spots/' + slug + '/">';
const digest = s => createHash('sha256').update(s, 'latin1').digest('hex');

export function patch(slug, liveBytes, artifactBytes) {
  if (!Object.hasOwn(hashes, slug)) throw Error('Route outside release allowlist');
  const live = liveBytes.toString('latin1');
  const artifact = artifactBytes.toString('latin1');
  const assertOne = (html, marker) => {
    if (html.split(marker).length !== 2) throw Error('Missing or duplicate page marker');
  };
  for (const html of [live, artifact]) {
    assertOne(html, canonical(slug));
    assertOne(html, anchor);
  }
  const fragments = artifact.match(fragmentRE) ?? [];
  if (fragments.length !== 1 || digest(fragments[0]) !== hashes[slug]) {
    throw Error('Unrecognized fragment from Pages run 48053608125');
  }
  const fragment = fragments[0];
  if (!artifact.slice(0, artifact.indexOf(anchor)).trimEnd().endsWith(fragment)) {
    throw Error('Unexpected fragment placement in artifact');
  }
  if ((live.match(fragmentRE) ?? []).length || live.includes('line.me/ti/g2/')) {
    if ((live.match(fragmentRE) ?? []).length === 1 &&
        live.split('line.me/ti/g2/').length === 2 && live.includes(fragment + '\n    ' + anchor)) return liveBytes;
    throw Error('Unexpected existing regional invite');
  }
  return Buffer.from(live.replace(anchor, () => fragment + '\n    ' + anchor), 'latin1');
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [slug, livePath, artifactPath, outputPath] = process.argv.slice(2);
  if (!slug || !livePath || !artifactPath || !outputPath) throw Error('Usage: node kanto_line_candidate.mjs <slug> <live-html> <artifact-html> <new-output>');
  writeFileSync(outputPath, patch(slug, readFileSync(livePath), readFileSync(artifactPath)), { flag: 'wx' });
}
