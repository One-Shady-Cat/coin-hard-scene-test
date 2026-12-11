"""Run the hard-scene probe on several FreeCAD runtimes, one bounded process per (build, case, pipeline).

    D:\\python.exe -I run.py <label> [--config config.json] [--builds a,b] [--cases c1,c2]

config.json: {"builds": {"name": {"python": "<bin>/python.exe", "family": "<compare group>",
                                   "pipelines": ["LegacyGL", "DrawList"]?}}, "cases": {"name": "feat,feat"}}
Each trial gets a fresh FreeCAD profile, a cleaned environment and a Job Object bound
(timeout, 4 GiB, 8 MiB logs). A crash is recorded as evidence, never retried. Results: runs/<label>/.
Then run:  D:\\python.exe -I check.py runs/<label>
"""
from __future__ import annotations

import argparse, json, os, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'tools'))
from bounded_run import supervise  # noqa: E402


def clean_env(profile: Path, trial: Path, bin_dir: Path):
    system = Path(os.environ.get('SystemRoot', r'C:\Windows'))
    for key in list(os.environ):
        if key.startswith(('PYTHON', 'PYSIDE', 'QT_', 'COIN_', 'FREECAD_', 'FC_', 'QML', 'HARDSCENE_')) or key == 'VIRTUAL_ENV':
            os.environ.pop(key)
    os.environ.update(
        FREECAD_USER_HOME=str(profile / 'home'), FREECAD_USER_DATA=str(profile / 'data'),
        FREECAD_USER_TEMP=str(profile / 'temp'), APPDATA=str(profile / 'appdata'),
        LOCALAPPDATA=str(profile / 'localappdata'), TEMP=str(profile / 'temp'), TMP=str(profile / 'temp'),
        PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1', HARDSCENE_TRIAL=str(trial),
        PATH=os.pathsep.join(str(p) for p in [bin_dir, system / 'System32', system]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('label')
    ap.add_argument('--config', default='config.json')
    ap.add_argument('--builds', default='')
    ap.add_argument('--cases', default='')
    ap.add_argument('--timeout', type=int, default=240)
    ap.add_argument('--probe', default='probe.py', help='probe script in this folder (probe.py or crash_probe.py)')
    ap.add_argument('--env', action='append', default=[], help='KEY=VALUE set in each trial after cleaning (recorded in the manifest)')
    a = ap.parse_args()
    if os.name != 'nt':
        raise SystemExit('Windows only')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', a.label):
        raise SystemExit('label must be [A-Za-z0-9._-]')
    cfg = json.loads((ROOT / a.config).read_text())
    builds = {k: v for k, v in cfg['builds'].items() if not a.builds or k in a.builds.split(',')}
    cases = {k: v for k, v in cfg['cases'].items() if not a.cases or k in a.cases.split(',')}
    missing = [k for k, b in builds.items() if not Path(b['python']).is_file()]
    if missing:
        raise SystemExit(f'preflight failed, no python.exe for {missing}')
    root = ROOT / 'runs' / a.label
    if root.exists():
        raise SystemExit(f'{root} exists; choose a new label')
    root.mkdir(parents=True)
    extra_env = dict(kv.split('=', 1) for kv in a.env)
    (root / 'manifest.json').write_text(json.dumps({'label': a.label, 'builds': builds, 'cases': cases, 'env': extra_env,
                                                    'probe': str(ROOT / a.probe)}, indent=1))
    saved = dict(os.environ)
    n = 0
    for case, feats in cases.items():
        for bname, b in builds.items():
            for pipeline in (b.get('pipelines') or [None]):
                tag = f'{n:03d}-{case}-{bname}' + (f'-{pipeline}' if pipeline else '')
                d = root / tag; n += 1
                prof = d / 'profile'
                for s in ('home', 'data', 'temp', 'appdata', 'localappdata'):
                    (prof / s).mkdir(parents=True)
                spec = {'env': extra_env, 'run_dir': str(d), 'build': bname, 'family': b.get('family', bname), 'case': case,
                        'features': feats, 'pipeline': pipeline}
                # the probe reads 'case' as the feature list
                spec['case'] = feats
                spec['case_name'] = case
                (d / 'trial.json').write_text(json.dumps(spec, indent=1))
                py = Path(b['python'])
                clean_env(prof, d / 'trial.json', py.parent)
                os.environ.update(extra_env)
                r = supervise([str(py), str(ROOT / a.probe)], d / 'process', a.timeout,
                              4 * 1024 ** 3, 8 * 1024 ** 2, show_window=True)
                os.environ.clear(); os.environ.update(saved)
                print(json.dumps({'trial': tag, 'outcome': r['outcome'], 'exit': r.get('exit_code'),
                                  'residual': r['cleanup']['active_job_processes_after_termination']}), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
