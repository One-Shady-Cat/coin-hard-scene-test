"""Judge the standalone .iv renders (runs/iv-*) with check.py's colour oracles.

    D:\python.exe -I ivcheck.py runs/iv-retained [runs/iv-main ...]
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check

SCENE_FEATURES = {'annotation_in_texture_pass': ['hazard'], 'annotation_on_top': ['annotation'],
                  'environment_ambient': ['environment'], 'scene_texture': ['scene_tex'],
                  'shadow': ['shadow'], 'texture_quality_nearest': ['textured']}
out = {}
for run in map(Path, sys.argv[1:]):
    rep = json.loads((run / 'ivrender.json').read_text())
    for r in rep['results']:
        key = f"{run.name}/{r['scene']}/{r['pipeline']}"
        if r.get('result') != 'rendered':
            out[key] = {'verdict': 'NOT RENDERED', 'problems': [r.get('result')]}; continue
        w, h, px = check.read_png(run / r['png'])
        c = check.counts(px, w)
        bad = check.feature_checks(SCENE_FEATURES[r['scene']], c)
        out[key] = {'verdict': 'FAIL' if bad else 'PASS', 'problems': bad,
                    'counts': {k: v for k, v in c.items() if v}}
        print(f"{out[key]['verdict']:5} {key:55} {' | '.join(bad)[:150]}")
(Path(sys.argv[1]) / 'ivcheck.json').write_text(json.dumps(out, indent=1))
