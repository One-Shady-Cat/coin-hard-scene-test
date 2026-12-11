"""Independent checker for hard-scene runs (standard library only).

    D:\\python.exe -I check.py runs/<label>            -> prints verdicts, writes runs/<label>/check.json

It never trusts the probe's own conclusions. Per trial it reads the process receipt, the raw
observations and the captured view.png, and counts pixels of the colours each feature was given:

  shadow      some YELLOW ground pixels are dark (the shadow of the grey caster)
  scene_tex   GREEN pixels (the cube drawn into the scene texture)
  hazard      GREEN and CYAN pixels (the annotation queued from inside the texture pass)
  annotation  ORANGE pixels (sphere hidden inside an opaque box, visible only if drawn on top)
  textured    RED and BLUE pixels (explicit texture coordinates + checker), not blurred into purple

A feature absent from a case must leave its colours absent (catches stray drawing).
The right 10 % of the view (navigation cube, axis cross) is not counted.
Trial verdicts: PASS, FAIL (a feature check failed), CRASH (the process died before the probe
finished), UNSUPPORTED (Coin type or render pipeline not available). A process that finished every
step and then died while FreeCAD shut down is judged on its picture and flagged exit_crash.
Candidates are compared with the first build of their family (config order) on the same case:
a candidate is a REGRESSION where it is worse than that reference (PASS -> FAIL/CRASH, or a new
CRASH). Pixel difference from the reference is reported (fraction of pixels differing by > 8 in
any channel), not gated.
"""
from __future__ import annotations

import json, struct, sys, zlib
from pathlib import Path

# ------------------------------------------------------------------ PNG (stdlib)
def _png_stream(data: bytes):
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('not a PNG')
    pos, ihdr, idat = 8, None, []
    while pos < len(data):
        n = struct.unpack('>I', data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]; body = data[pos + 8:pos + 8 + n]
        if kind == b'IHDR': ihdr = body
        elif kind == b'IDAT': idat.append(body)
        pos += 12 + n
    return ihdr, zlib.decompress(b''.join(idat))


def read_png(path: Path):
    """-> (width, height, list of (r,g,b)) for 8-bit RGB/RGBA, non-interlaced."""
    ihdr, raw = _png_stream(path.read_bytes())
    width, height, depth, ctype, _, _, interlace = struct.unpack('>IIBBBBB', ihdr)
    if depth != 8 or interlace or ctype not in (2, 6):
        raise ValueError(f'unsupported PNG layout depth={depth} ctype={ctype} interlace={interlace}')
    bpp = 3 if ctype == 2 else 4
    stride = width * bpp
    prev = bytearray(stride); pos = 0; px = []
    for _ in range(height):
        f = raw[pos]; row = bytearray(raw[pos + 1:pos + 1 + stride]); pos += 1 + stride
        for i in range(stride):
            a = row[i - bpp] if i >= bpp else 0; b = prev[i]; c = prev[i - bpp] if i >= bpp else 0
            if f == 1: row[i] = (row[i] + a) & 255
            elif f == 2: row[i] = (row[i] + b) & 255
            elif f == 3: row[i] = (row[i] + ((a + b) >> 1)) & 255
            elif f == 4:
                p = a + b - c; pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            elif f != 0:
                raise ValueError(f'bad PNG filter {f}')
        px.extend((row[i], row[i + 1], row[i + 2]) for i in range(0, stride, bpp))
        prev = row
    return width, height, px


# ------------------------------------------------------------------ colour classes
CLASSES = {
    'yellow_lit':  lambda r, g, b: r > 235 and g > 235 and b < 120,
    'yellow_dark': lambda r, g, b: 110 <= r <= 230 and 95 <= g <= 220 and b < 80 and abs(r - g) < 45 and r > b + 60,
    'green':       lambda r, g, b: g > 200 and r < 80 and b < 80,
    'cyan':        lambda r, g, b: r < 60 and g > 220 and b > 220,
    'orange':      lambda r, g, b: r > 220 and 100 <= g <= 160 and b < 50,
    'purple':      lambda r, g, b: r > 90 and b > 90 and g < 60 and abs(r - b) < 70,   # red/blue texture blend
    'env_magenta': lambda r, g, b: r > 200 and b > 200 and g < 60,      # SoEnvironment ambient (1,0,1)
    'lime':        lambda r, g, b: 100 <= r <= 160 and g > 220 and b < 60,   # alpha-test quad (0.5,1,0)
    'red':         lambda r, g, b: r > 200 and g < 60 and b < 60,
    'blue':        lambda r, g, b: b > 200 and r < 60 and g < 60,
}
MIN = {'shadow_fraction': 0.01, 'green': 500, 'cyan': 50, 'orange': 50, 'red': 500, 'blue': 500}
STRAY = 20   # a colour that belongs to an absent feature may appear at most this often (antialiasing)
UI_STRIP = 0.9   # ignore the right 10 % of the view: FreeCAD's navigation cube and axis cross (red/green/blue)


def counts(px, width=None):
    c = {k: 0 for k in CLASSES}
    limit = int(width * UI_STRIP) if width else None
    for i, (r, g, b) in enumerate(px):
        if limit is not None and i % width >= limit:
            continue
        for k, f in CLASSES.items():
            if f(r, g, b):
                c[k] += 1
    return c


def feature_checks(features: list[str], c: dict) -> list[str]:
    bad = []
    yellow = c['yellow_lit'] + c['yellow_dark']
    if 'shadow' in features:
        frac = c['yellow_dark'] / yellow if yellow else 0.0
        if yellow < 1000:
            bad.append(f'shadow: ground not drawn ({yellow} yellow pixels)')
        elif frac < MIN['shadow_fraction']:
            bad.append(f'shadow: no shadow on the ground (dark fraction {frac:.4f})')
    elif yellow > STRAY and 'texscale' not in features:   # the red-green blend of the texscale strip is yellow
        bad.append(f'shadow absent but {yellow} yellow pixels drawn')
    if 'scene_tex' in features or 'hazard' in features:
        if c['green'] < MIN['green']:
            bad.append(f"scene texture: {c['green']} green pixels")
    elif c['green'] > STRAY and 'texscale' not in features:   # texscale judges its own green below
        bad.append(f"scene texture absent but {c['green']} green pixels")
    if 'hazard' in features:
        if c['cyan'] < MIN['cyan']:
            bad.append(f"hazard: annotation inside the texture pass not drawn ({c['cyan']} cyan pixels)")
    elif c['cyan'] > STRAY:
        bad.append(f"hazard absent but {c['cyan']} cyan pixels")
    if 'annotation' in features:
        if c['orange'] < MIN['orange']:
            bad.append(f"annotation: not drawn on top ({c['orange']} orange pixels)")
    elif c['orange'] > STRAY:
        bad.append(f"annotation absent but {c['orange']} orange pixels")
    if 'textured' in features:
        if c['red'] < MIN['red'] or c['blue'] < MIN['blue']:
            bad.append(f"texture: checker missing (red {c['red']}, blue {c['blue']})")
        elif c['purple'] > (c['red'] + c['blue']) // 2:
            bad.append(f"texture: checker blurred ({c['purple']} blended purple pixels; textureQuality 0.1 asks for sharp squares)")
    elif (c['red'] > STRAY or c['blue'] > STRAY) and 'texscale' not in features:
        bad.append(f"texture absent but red {c['red']} / blue {c['blue']} pixels")
    # suspects from the static scan
    if 'environment' in features:
        if c['env_magenta'] < 500:
            bad.append(f"environment: SoEnvironment ambient not applied ({c['env_magenta']} magenta pixels)")
    elif c['env_magenta'] > STRAY and 'textured' not in features:
        bad.append(f"environment absent but {c['env_magenta']} magenta pixels")
    if 'alphatest' in features:
        if c['lime'] > STRAY:
            bad.append(f"alpha test: GREATER 1 should discard the whole quad, {c['lime']} lime pixels drawn")
    if 'alpha_pass' in features:
        if c['lime'] < 500:
            bad.append(f"alpha test control: GREATER 0 quad not drawn ({c['lime']} lime pixels)")
    if 'alphatest' not in features and 'alpha_pass' not in features and c['lime'] > STRAY:
        bad.append(f"alpha quad absent but {c['lime']} lime pixels")
    if 'texscale' in features:
        # Only "the strip is drawn" is asserted. The first expectation (SCALE_DOWN removes the green
        # texel) was falsified by stock FreeCAD itself (runs/suspects-01: stock keeps green), so the
        # policy's effect is judged only by comparing DrawList with LegacyGL (diff_from_reference).
        if c['red'] < 200 or c['blue'] < 200:
            bad.append(f"texture scale: strip not drawn (red {c['red']}, blue {c['blue']})")
    return bad


# ------------------------------------------------------------------ trials
def judge_trial(d: Path) -> dict:
    spec = json.loads((d / 'trial.json').read_text())
    res = {'trial': d.name, 'build': spec['build'], 'family': spec['family'], 'case': spec['case_name'],
           'pipeline': spec.get('pipeline'), 'problems': []}
    rec = json.loads((d / 'process.result.json').read_text()) if (d / 'process.result.json').exists() else None
    obs = json.loads((d / 'observations.json').read_text()) if (d / 'observations.json').exists() else None
    res['process'] = rec and rec.get('outcome'); res['exit_code'] = rec and rec.get('exit_code')
    if obs and obs.get('pipeline') and not obs['pipeline'].get('available', True):
        res['verdict'] = 'UNSUPPORTED'; res['problems'].append('render pipeline not available'); return res
    # Finished = the probe did every step and saved its picture. A process that then died while
    # FreeCAD shut down is judged on its picture and flagged exit_crash (a separate, known problem).
    finished = bool(obs and obs.get('complete') and (obs.get('steps') or [''])[-1] == 'done' and (d / 'view.png').exists())
    res['exit_crash'] = bool(finished and rec and (rec.get('outcome') != 'SUCCESS' or rec.get('exit_code') != 0))
    if not finished or not rec or rec.get('outcome') not in ('SUCCESS', 'EXIT_NONZERO'):
        res['verdict'] = 'CRASH'
        res['problems'].append(f"process {res['process']} exit {res['exit_code']}; observations "
                               f"{'missing' if not obs else ('last step ' + (obs.get('steps') or ['?'])[-1])}")
        if obs and obs.get('error'):
            res['problems'].append(obs['error'][-300:])
        return res
    features = [f for f in spec['case'].split(',') if f]
    types = obs.get('types', {})
    need = {'shadow': ['ShadowGroup', 'ShadowDirectionalLight'], 'scene_tex': ['SceneTexture2'],
            'hazard': ['SceneTexture2', 'Annotation'], 'annotation': ['Annotation']}
    missing = sorted({t for f in features for t in need.get(f, []) if not types.get(t, False)})
    not_built = [f for f in features if not obs['features'].get(f, {}).get('built')]
    if missing:
        res['verdict'] = 'UNSUPPORTED'; res['problems'].append(f'Coin types missing: {missing}'); return res
    if not_built:
        res['verdict'] = 'FAIL'; res['problems'].append(f'features not built: {not_built}'); return res
    if pipe := spec.get('pipeline'):
        if obs.get('pipeline', {}).get('active') != pipe:
            res['verdict'] = 'FAIL'; res['problems'].append(f"pipeline asked {pipe}, active {obs.get('pipeline')}"); return res
    w, h, px = read_png(d / 'view.png')
    res['size'] = [w, h]
    res['counts'] = counts(px, w)
    res['problems'] += feature_checks(features, res['counts'])
    res['verdict'] = 'FAIL' if res['problems'] else 'PASS'
    res['coin'] = obs.get('coin_version'); res['coin_sha256'] = (obs.get('coin_sha256') or '')[:12]
    res['frame_ms_median'] = sorted(obs.get('frames_after_ms') or [0])[len(obs.get('frames_after_ms') or [0]) // 2]
    return res


def pixel_diff(a: Path, b: Path):
    wa, ha, pa = read_png(a); wb, hb, pb = read_png(b)
    if (wa, ha) != (wb, hb):
        return None
    n = sum(1 for x, y in zip(pa, pb) if max(abs(x[0] - y[0]), abs(x[1] - y[1]), abs(x[2] - y[2])) > 8)
    return n / len(pa)


RANK = {'PASS': 0, 'UNSUPPORTED': 0, 'FAIL': 1, 'CRASH': 2}


def check(run: Path) -> dict:
    manifest = json.loads((run / 'manifest.json').read_text())
    order = list(manifest['builds'])
    trials = [judge_trial(d) for d in sorted(p for p in run.iterdir() if p.is_dir() and (p / 'trial.json').exists())]
    by_key = {(t['family'], t['case'], t['pipeline'] or ''): [] for t in trials}
    for t in trials:
        by_key[(t['family'], t['case'], t['pipeline'] or '')].append(t)
    regressions = []
    for t in trials:
        fam_builds = [b for b in order if manifest['builds'][b].get('family', b) == t['family']]
        ref_build = fam_builds[0]
        if t['pipeline'] == 'DrawList':
            ref = next((x for x in trials if x['build'] == t['build'] and x['case'] == t['case'] and x['pipeline'] == 'LegacyGL'), None)
        elif t['build'] == ref_build:
            continue
        else:
            ref = next((x for x in trials if x['build'] == ref_build and x['case'] == t['case'] and x['pipeline'] == t['pipeline']), None)
        if not ref:
            continue
        t['reference'] = ref['trial']
        if RANK[t['verdict']] > RANK[ref['verdict']]:
            regressions.append(f"{t['trial']}: {t['verdict']} where {ref['trial']} is {ref['verdict']}")
        if t['verdict'] == 'PASS' and ref['verdict'] == 'PASS':
            t['diff_from_reference'] = pixel_diff(run / t['trial'] / 'view.png', run / ref['trial'] / 'view.png')
    return {'schema': 'hardscene-check/1', 'run': run.name, 'trials': trials, 'regressions': regressions,
            'passed': not regressions and not any(t['verdict'] in ('FAIL', 'CRASH') for t in trials)}


def main(argv):
    if len(argv) != 1:
        print(__doc__); return 2
    run = Path(argv[0]).resolve()
    r = check(run)
    (run / 'check.json').write_text(json.dumps(r, indent=1))
    for t in r['trials']:
        diff = t.get('diff_from_reference')
        print(f"{t['verdict']:11} {t['trial']:44} {t.get('coin') or '':16} " + ('[crash at exit] ' if t.get('exit_crash') else '')
              + (f'diff {diff:.4f} vs {t.get("reference")}' if diff is not None else '')
              + ('' if not t['problems'] else '  ' + ' | '.join(t['problems'])[:220]))
    print('REGRESSIONS:', r['regressions'] or 'none')
    print('OVERALL', 'PASS' if r['passed'] else 'FAIL')
    return 0 if r['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
