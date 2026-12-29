import re
from publish import patch,SPOTS,CAUTION,REPLACEMENTS
cards=''.join(f'<li class="spot-card" data-rank-spot="{id}" data-profile="{{}}"><a href="spots/{id}/">link</a></li>' for id in sorted(SPOTS))
refs=''.join(f'<li class="spot-card" data-ky-spot="{id}"><a href="spots/{id}/">link</a></li>' for id in sorted(SPOTS))
head=''.join(f'<script src="/{key}"></script>' for key in REPLACEMENTS)
raw=(head+'X<section id="ranking"><h2>old</h2><p class="forecast-note">old</p><ul class="spot-cards">'+cards+'</ul></section>Y<section id="model-strength"><div class="section-title"><h2>old</h2></div><ul class="spot-cards">'+refs+'</ul></section>Z').encode()
new=patch(raw)
assert patch(new)==new
assert len(re.findall('data-rank-spot=',new.decode()))==15
assert len(re.findall('data-ky-spot=',new.decode()))==15
assert new.count(b'ks-rank-details')==1
assert new.count(b'data-rank-cautions')==1
assert new.endswith(b'</details></section>Z')
try:patch(raw.replace(b'data-rank-spot="nokita"',b'data-rank-spot="keya"'))
except Exception:pass
else:raise AssertionError('Duplicate spot accepted')
print('PASS exact homepage scope, 15 links each, fold and idempotence')
