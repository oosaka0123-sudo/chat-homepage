import {patch} from './kanto_line_candidate.mjs';
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const [dir] = process.argv.slice(2);
const anchor = '<section class="forecast-section" aria-labelledby="forecast-title">';
for (const slug of ['katakai','ichinomiya','taito','onjuku','kamogawa-maruki','kugenuma','yuigahama']) {
  const live = readFileSync(dir + '/' + slug + '.live');
  const artifact = readFileSync(dir + '/spots/' + slug + '/index.html');
  const out = patch(slug,live,artifact);
  const frag=artifact.toString('latin1').match(/<div class="ks-(?:chiba-north|chiba-south|shonan)-line-wrap">[\s\S]*?<\/div>/)[0];
  assert.deepEqual(Buffer.from(out.toString('latin1').replace(frag+'\n    '+anchor,anchor),'latin1'),live);
  assert.deepEqual(patch(slug,out,artifact),out);
  assert.throws(() => patch(slug,live,Buffer.from(artifact.toString('latin1').replace('line.me/ti/g2/','example.com/ti/g2/'),'latin1')));
  assert.throws(() => patch(slug,Buffer.concat([live,Buffer.from(anchor)]),artifact));
  assert.throws(() => patch(slug,Buffer.from(live.toString('latin1').replace(anchor,''),'latin1'),artifact));
  assert.throws(() => patch(slug,Buffer.concat([live,Buffer.from('line.me/ti/g2/unknown')]),artifact));
  assert.throws(() => patch('oarai-onuki',live,artifact));
  console.log('PASS',slug);
}
