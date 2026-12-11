"""Quick look at a run's raw observations (not the verdict; use check.py for that)."""
import json, sys
from pathlib import Path

for d in sorted(p for p in Path(sys.argv[1]).iterdir() if p.is_dir()):
    o = d / 'observations.json'
    r = d / 'process.result.json'
    rec = json.loads(r.read_text()) if r.exists() else {}
    if not o.exists():
        print(f'{d.name:40} NO OBSERVATIONS  outcome={rec.get("outcome")} exit={rec.get("exit_code")}')
        continue
    x = json.loads(o.read_text())
    built = {k: v.get('built') for k, v in x.get('features', {}).items()}
    print(f'{d.name:40} outcome={rec.get("outcome")} exit={rec.get("exit_code")} complete={x.get("complete")} '
          f'img={x.get("image_saved")} saveImage={x.get("saveImage_ok")} built={built} pipeline={x.get("pipeline")}'
          + (f' ERROR={x["error"][-160:]!r}' if x.get('error') else ''))
