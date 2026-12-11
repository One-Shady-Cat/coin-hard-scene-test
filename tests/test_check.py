"""Tests for check.py. Synthetic PNGs and trial folders only; no FreeCAD.

    D:\\python.exe -I tests/test_check.py
"""
import json, os, shutil, struct, sys, tempfile, unittest, zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.environ.get('HARDSCENE_CHECK_DIR', str(ROOT)))  # mutation runs point at a mutated copy
import check  # noqa: E402

COL = {'yellow_lit': (255, 255, 51), 'yellow_dark': (192, 172, 34), 'green': (0, 255, 0), 'cyan': (0, 255, 255),
       'orange': (255, 128, 0), 'purple': (128, 0, 128), 'env_magenta': (255, 0, 255), 'lime': (128, 255, 0), 'red': (255, 0, 0), 'blue': (0, 0, 255), 'bg': (90, 90, 140), 'box': (26, 166, 206)}


def write_png(path, w, h, pixel):
    raw = b''.join(b'\x00' + b''.join(bytes(pixel(x, y)) for x in range(w)) for y in range(h))
    def chunk(k, d): return struct.pack('>I', len(d)) + k + d + struct.pack('>I', zlib.crc32(k + d) & 0xffffffff)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                     + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def scene_image(features, w=200, h=100):
    """Stripes of feature colours sized above the checker's minimums."""
    stripes = ['bg', 'box']
    if 'shadow' in features: stripes += ['yellow_lit'] * 6 + ['yellow_dark']
    if 'scene_tex' in features or 'hazard' in features: stripes += ['green']
    if 'hazard' in features: stripes += ['cyan']
    if 'annotation' in features: stripes += ['orange']
    if 'textured' in features: stripes += ['red', 'blue']
    used = int(w * 0.85)   # keep clear of the right 10 % strip the checker ignores (FreeCAD UI)
    return lambda x, y: COL[stripes[x * len(stripes) // used]] if x < used else COL['bg']


def make_trial(run, name, build, family, case, features, pipeline=None, image=True, obs_patch=None, outcome='SUCCESS'):
    d = run / name; d.mkdir(parents=True)
    feats = ','.join(features)
    (d / 'trial.json').write_text(json.dumps({'build': build, 'family': family, 'case': feats, 'case_name': case,
                                              'pipeline': pipeline}))
    (d / 'process.result.json').write_text(json.dumps({'outcome': outcome, 'exit_code': 0 if outcome == 'SUCCESS' else 3}))
    obs = {'complete': True, 'features': {f: {'built': True} for f in features},
           'types': {'ShadowGroup': True, 'ShadowDirectionalLight': True, 'SceneTexture2': True, 'Annotation': True},
           'frames_after_ms': [1.0], 'steps': ['done']}
    if pipeline:
        obs['pipeline'] = {'requested': pipeline, 'available': True, 'active': pipeline}
    if obs_patch:
        obs_patch(obs)
    (d / 'observations.json').write_text(json.dumps(obs))
    if image:
        write_png(d / 'view.png', 200, 100, image if callable(image) else scene_image(features))
    return d


ALL = ['shadow', 'scene_tex', 'annotation', 'textured']


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='hardscene_test_'))
        self.run_dir = self.tmp / 'run'; self.run_dir.mkdir()
        (self.run_dir / 'manifest.json').write_text(json.dumps({'builds': {
            'ref': {'family': 'f'}, 'cand': {'family': 'f'}, 'ret': {'family': 'r', 'pipelines': ['LegacyGL', 'DrawList']}}}))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def verdict(self, d):
        return check.judge_trial(d)['verdict']


class Trials(Base):
    def test_full_scene_passes(self):
        self.assertEqual(self.verdict(make_trial(self.run_dir, 't0', 'ref', 'f', 'all', ALL)), 'PASS')

    def test_hazard_scene_passes(self):
        self.assertEqual(self.verdict(make_trial(self.run_dir, 't0', 'ref', 'f', 'hz', ['hazard'])), 'PASS')

    def test_each_missing_feature_fails(self):
        for i, (feat, drop) in enumerate([('shadow', 'yellow_dark'), ('scene_tex', 'green'), ('annotation', 'orange'),
                                          ('textured', 'red'), ('hazard', 'cyan')]):
            with self.subTest(feat):
                base = scene_image([feat])
                img = lambda x, y, base=base, drop=drop: COL['bg'] if base(x, y) == COL[drop] else base(x, y)
                d = make_trial(self.run_dir, f'm{i}', 'ref', 'f', feat, [feat], image=img)
                self.assertEqual(self.verdict(d), 'FAIL')

    def test_shadow_case_without_ground_fails(self):
        # a sliver of ground (500 px) with a "shadow" in it: the dark fraction alone would pass,
        # but the ground itself was not drawn
        img = lambda x, y: COL['yellow_lit'] if x < 4 else (COL['yellow_dark'] if x == 4 else COL['bg'])
        d = make_trial(self.run_dir, 'g0', 'ref', 'f', 'shadow', ['shadow'], image=img)
        self.assertEqual(self.verdict(d), 'FAIL')

    def test_stray_colour_fails(self):
        d = make_trial(self.run_dir, 't0', 'ref', 'f', 'x', ['shadow'], image=scene_image(['shadow', 'annotation']))
        self.assertEqual(self.verdict(d), 'FAIL')

    def test_box_colour_is_not_cyan(self):
        self.assertEqual(self.verdict(make_trial(self.run_dir, 't0', 'ref', 'f', 'base', [])), 'PASS')

    def test_ui_strip_is_ignored(self):
        # FreeCAD's axis cross (red/green/blue) sits in the right 10 %: not stray feature colour
        d = make_trial(self.run_dir, 'u0', 'ref', 'f', 'base', [], image=lambda x, y: COL['green'] if x >= 185 else COL['bg'])
        self.assertEqual(self.verdict(d), 'PASS')

    def test_blurred_checker_fails(self):
        img = lambda x, y: COL['red'] if x < 20 else (COL['blue'] if x < 40 else (COL['purple'] if x < 120 else COL['bg']))
        d = make_trial(self.run_dir, 'b0', 'ref', 'f', 'tex', ['textured'], image=img)
        self.assertEqual(self.verdict(d), 'FAIL')

    def test_purple_blend_does_not_count_as_annotation(self):
        base = scene_image(ALL)
        img = lambda x, y: COL['purple'] if base(x, y) == COL['orange'] else base(x, y)
        d = make_trial(self.run_dir, 'p0', 'ref', 'f', 'all', ALL, image=img)
        self.assertIn('annotation: not drawn on top', ' '.join(check.judge_trial(d)['problems']))

    def test_exit_crash_after_finishing_is_judged_on_picture(self):
        d = make_trial(self.run_dir, 'e0', 'ref', 'f', 'all', ALL, outcome='EXIT_NONZERO')
        r = check.judge_trial(d)
        self.assertEqual(r['verdict'], 'PASS'); self.assertTrue(r['exit_crash'])

    def test_crash_and_incomplete(self):
        self.assertEqual(self.verdict(make_trial(self.run_dir, 'a', 'ref', 'f', 'c', ALL, outcome='TIMEOUT')), 'CRASH')
        self.assertEqual(self.verdict(make_trial(self.run_dir, 'b', 'ref', 'f', 'c', ALL, obs_patch=lambda o: o.pop('complete'))), 'CRASH')
        self.assertEqual(self.verdict(make_trial(self.run_dir, 'd', 'ref', 'f', 'c', ALL, outcome='EXIT_NONZERO', obs_patch=lambda o: o.update(steps=['captured']))), 'CRASH')
        self.assertEqual(self.verdict(make_trial(self.run_dir, 'c', 'ref', 'f', 'c', ALL, image=False)), 'CRASH')

    def test_unsupported_type_and_pipeline(self):
        d = make_trial(self.run_dir, 'a', 'ref', 'f', 'c', ['shadow'], obs_patch=lambda o: o['types'].update(ShadowGroup=False))
        self.assertEqual(self.verdict(d), 'UNSUPPORTED')
        d = make_trial(self.run_dir, 'b', 'ret', 'r', 'c', ALL, pipeline='DrawList',
                       obs_patch=lambda o: o.update(pipeline={'requested': 'DrawList', 'available': False}))
        self.assertEqual(self.verdict(d), 'UNSUPPORTED')

    def test_wrong_pipeline_active_fails(self):
        d = make_trial(self.run_dir, 'a', 'ret', 'r', 'c', ALL, pipeline='DrawList',
                       obs_patch=lambda o: o['pipeline'].update(active='LegacyGL'))
        self.assertEqual(self.verdict(d), 'FAIL')

    def test_feature_not_built_fails(self):
        d = make_trial(self.run_dir, 'a', 'ref', 'f', 'c', ALL, obs_patch=lambda o: o['features']['shadow'].update(built=False))
        self.assertEqual(self.verdict(d), 'FAIL')


class Suspects(Base):
    def stripes(self, cols):
        used = 170
        return lambda x, y: COL[cols[x * len(cols) // used]] if x < used else COL['bg']

    def test_environment(self):
        self.assertEqual(self.verdict(make_trial(self.run_dir, 'e1', 'ref', 'f', 'environment', ['environment'],
                                                 image=self.stripes(['bg', 'env_magenta']))), 'PASS')
        self.assertEqual(self.verdict(make_trial(self.run_dir, 'e2', 'ref', 'f', 'environment', ['environment'],
                                                 image=self.stripes(['bg', 'box']))), 'FAIL')

    def test_alpha_test(self):
        self.assertEqual(self.verdict(make_trial(self.run_dir, 'a1', 'ref', 'f', 'alphatest', ['alphatest'],
                                                 image=self.stripes(['bg', 'box']))), 'PASS')
        self.assertEqual(self.verdict(make_trial(self.run_dir, 'a2', 'ref', 'f', 'alphatest', ['alphatest'],
                                                 image=self.stripes(['bg', 'lime']))), 'FAIL')

    def test_alpha_control(self):
        self.assertEqual(self.verdict(make_trial(self.run_dir, 'c1', 'ref', 'f', 'alpha_pass', ['alpha_pass'],
                                                 image=self.stripes(['bg', 'lime']))), 'PASS')
        self.assertEqual(self.verdict(make_trial(self.run_dir, 'c2', 'ref', 'f', 'alpha_pass', ['alpha_pass'],
                                                 image=self.stripes(['bg', 'box']))), 'FAIL')

    def test_texture_scale(self):
        self.assertEqual(self.verdict(make_trial(self.run_dir, 's1', 'ref', 'f', 'texscale', ['texscale'],
                                                 image=self.stripes(['bg', 'red', 'blue']))), 'PASS')
        # green and a red-green (yellow) blend are allowed: stock FreeCAD keeps the green texel
        self.assertEqual(self.verdict(make_trial(self.run_dir, 's2', 'ref', 'f', 'texscale', ['texscale'],
                                                 image=self.stripes(['bg', 'red', 'yellow_lit', 'green', 'blue']))), 'PASS')
        self.assertEqual(self.verdict(make_trial(self.run_dir, 's3', 'ref', 'f', 'texscale', ['texscale'],
                                                 image=self.stripes(['bg', 'box']))), 'FAIL')

    def test_stray_lime_and_magenta(self):
        self.assertEqual(self.verdict(make_trial(self.run_dir, 'x1', 'ref', 'f', 'base', [],
                                                 image=self.stripes(['bg', 'lime']))), 'FAIL')
        self.assertEqual(self.verdict(make_trial(self.run_dir, 'x2', 'ref', 'f', 'base', [],
                                                 image=self.stripes(['bg', 'env_magenta']))), 'FAIL')


class Regressions(Base):
    def test_candidate_worse_than_reference(self):
        make_trial(self.run_dir, '000-c-ref', 'ref', 'f', 'c', ALL)
        make_trial(self.run_dir, '001-c-cand', 'cand', 'f', 'c', ALL, outcome='TIMEOUT')
        r = check.check(self.run_dir)
        self.assertTrue(r['regressions']); self.assertFalse(r['passed'])

    def test_drawlist_compared_with_legacy(self):
        make_trial(self.run_dir, '000-c-ret-LegacyGL', 'ret', 'r', 'c', ALL, pipeline='LegacyGL')
        base = scene_image(ALL)
        make_trial(self.run_dir, '001-c-ret-DrawList', 'ret', 'r', 'c', ALL, pipeline='DrawList',
                   image=lambda x, y: COL['bg'] if base(x, y) == COL['orange'] else base(x, y))
        r = check.check(self.run_dir)
        self.assertTrue(any('DrawList' in x for x in r['regressions']))

    def test_equal_runs_pass_with_zero_diff(self):
        make_trial(self.run_dir, '000-c-ref', 'ref', 'f', 'c', ALL)
        make_trial(self.run_dir, '001-c-cand', 'cand', 'f', 'c', ALL)
        r = check.check(self.run_dir)
        self.assertTrue(r['passed'])
        self.assertEqual(next(t for t in r['trials'] if t['build'] == 'cand')['diff_from_reference'], 0.0)


if __name__ == '__main__':
    unittest.main(verbosity=1)
