"""Hard-scene probe: stock Coin nodes that ShowRoom-style add-ons rely on, drawn in a real FreeCAD view.

Runs inside FreeCAD's own python.exe (one process per case; launched by run.py). No ShowRoom code:
every node below is a stock Coin node built from Inventor text.

Scene (top view, orthographic, fixed camera). Each feature has its own saturated colour so the
checker can verify it by counting pixels, with no screen-coordinate conventions involved:
  shadow       SoShadowGroup + SoShadowDirectionalLight, a grey caster above a YELLOW ground
               -> some yellow pixels must be dark (the shadow)
  scene_tex    SoSceneTexture2 whose own scene is a GREEN cube, mapped onto a quad -> green pixels
  hazard       the same scene texture, but its scene also holds an SoAnnotation (CYAN sphere): a
               delayed path queued from inside a pass (ShowRoom pitfalls.md, "Delayed paths")
  annotation   SoAnnotation flat ORANGE sphere hidden inside an opaque FreeCAD Part::Box -> orange
               pixels only if the annotation draws on top (orange: no red/blue texture blend can make it)
  textured     explicit texture coordinates + a RED/BLUE checker (REPLACE) on a white quad
  freecad      Part::Box, a 50 % transparent Part::Cylinder, both in a group; the group is selected,
               preselected and cleared before capture (exercises delayed/transparent/on-top paths)

Case = a comma list of features (always plus 'freecad'). Optional pipeline ('LegacyGL'/'DrawList') is
applied only where the viewer has setRenderPipeline (the private retained-renderer builds).
"""
import ctypes, json, os, sys, time, traceback, hashlib
from pathlib import Path

spec = json.loads(Path(os.environ['HARDSCENE_TRIAL']).read_text())
out = Path(spec['run_dir'])
runtime = Path(sys.executable).parent
sys.path.insert(0, str(runtime))

import FreeCAD as App, FreeCADGui as Gui
App.ParamGet('User parameter:BaseApp/Preferences/General').SetString('AutoloadModule', 'PartWorkbench')
Gui.showMainWindow()
# FreeCAD's GUI start can reset this namespace: import again.
import ctypes, json, os, sys, time, traceback, hashlib
from pathlib import Path
from pivy import coin
from PySide import QtCore, QtWidgets
try:
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
except Exception:
    QOpenGLWidget = QtWidgets.QOpenGLWidget

data = {'schema': 'hardscene-observation/1', 'spec': spec, 'freecad_version': App.Version(),
        'coin_version': coin.SoDB.getVersion(), 'features': {}, 'steps': []}
k = ctypes.WinDLL('kernel32', use_last_error=True)
k.GetModuleHandleW.restype = ctypes.c_void_p; k.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
k.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
buf = ctypes.create_unicode_buffer(32768)
h = k.GetModuleHandleW('Coin4.dll')
if h and k.GetModuleFileNameW(h, buf, len(buf)):
    data['coin_dll'] = buf.value
    data['coin_sha256'] = hashlib.sha256(Path(buf.value).read_bytes()).hexdigest()


def step(name):
    data['steps'].append(name)
    (out / 'progress.txt').write_text('\n'.join(data['steps']))


def pump(n=3):
    for _ in range(n):
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, 20)


def node_from_iv(text):
    inp = coin.SoInput()
    # Wrapped in a Separator: a lone top-level Annotation after a blank line failed to parse
    # ("Expected '{'; got '.'") on Coin 4.0.10 in FreeCAD main.
    inp.setBuffer('#Inventor V2.1 ascii\nSeparator {\n' + text + '\n}\n')
    root = coin.SoDB.readAll(inp)
    if root is None:
        raise RuntimeError('Inventor text did not parse')
    return root


SHADOW = """
ShadowGroup {
  isActive TRUE  quality 1  precision 0.6
  ShadowDirectionalLight { direction 1 0 -1  intensity 1 }
  Separator { Material { diffuseColor 0.95 0.85 0.10 } Translation { translation 0 0 -0.5 }
              Cube { width 200 height 120 depth 1 } }
  Separator { Material { diffuseColor 0.45 0.45 0.45 } Translation { translation -50 0 40 }
              Cube { width 20 height 20 depth 20 } }
}
"""

QUAD = """
  Coordinate3 { point [ %(x0)s %(y0)s 1, %(x1)s %(y0)s 1, %(x1)s %(y1)s 1, %(x0)s %(y1)s 1 ] }
  TextureCoordinate2 { point [ 0 0, %(r)s 0, %(r)s %(r)s, 0 %(r)s ] }
  IndexedFaceSet { coordIndex [ 0, 1, 2, 3, -1 ] textureCoordIndex [ 0, 1, 2, 3, -1 ] }
"""


def scene_texture(with_annotation):
    inner = 'Annotation { LightModel { model BASE_COLOR } BaseColor { rgb 0 1 1 } Translation { translation 1.2 1.2 0 } Sphere { radius 0.6 } }' \
        if with_annotation else ''
    quad = QUAD % {'x0': -90, 'x1': -60, 'y0': -50, 'y1': -30, 'r': 1}
    return """
Separator {
  LightModel { model BASE_COLOR } BaseColor { rgb 1 1 1 }
  SceneTexture2 {
    size 128 128  backgroundColor 0 0 0 1  model REPLACE
    scene Separator {
      OrthographicCamera { position 0 0 5  height 4 }
      LightModel { model BASE_COLOR } BaseColor { rgb 0 1 0 }
      Cube { width 2 height 2 depth 2 }
      %s
    }
  }
  %s
}
""" % (inner, quad)


ANNOTATION = """
Annotation { LightModel { model BASE_COLOR } BaseColor { rgb 1 0.5 0 } Translation { translation 40 20 10 } Sphere { radius 4 } }
"""

TEXTURED = """
Separator {
  LightModel { model BASE_COLOR } BaseColor { rgb 1 1 1 }
  Complexity { textureQuality 0.1 }
  Texture2 { image 2 2 3 0xff0000 0x0000ff 0x0000ff 0xff0000  model REPLACE  wrapS REPEAT  wrapT REPEAT }
  %s
}
""" % (QUAD % {'x0': 50, 'x1': 90, 'y0': -50, 'y1': -30, 'r': 4})

# --- Suspects from the static scan (FIX_TARGETS.md, T4 section): settings applied only in GLRender.
# environment: SoEnvironment ambient (1,0,1) at intensity 1 on a quad whose material is ambient-only
#              -> MAGENTA if the environment is applied, dark grey (default ambient 0.2 white) if not.
ENVIRONMENT = """
Separator {
  Environment { ambientIntensity 1  ambientColor 1 0 1 }
  Material { ambientColor 1 1 1  diffuseColor 0 0 0  specularColor 0 0 0  emissiveColor 0 0 0 }
  %s
}
""" % (QUAD % {'x0': -95, 'x1': -70, 'y0': 25, 'y1': 50, 'r': 1})


def alpha_quad(value):
    # SoAlphaTest GREATER <value> on an opaque LIME quad (alpha 1): value 1 discards every fragment
    # (quad invisible), value 0 keeps every fragment (control: the quad itself renders).
    return """
Separator {
  AlphaTest { function GREATER  value %s }
  LightModel { model BASE_COLOR } BaseColor { rgb 0.5 1 0 }
  %s
}
""" % (value, QUAD % {'x0': -65, 'x1': -40, 'y0': 25, 'y1': 50, 'r': 1})


# texscale: a 3x1 red/green/blue texture (not a power of two) with SoTextureScalePolicy SCALE_DOWN:
# scaled to 2 texels, so no pure GREEN should survive; kept at 3 texels, green shows in the middle.
TEXSCALE = """
Separator {
  LightModel { model BASE_COLOR } BaseColor { rgb 1 1 1 }
  TextureScalePolicy { policy SCALE_DOWN }
  Texture2 { image 3 1 3 0xff0000 0x00ff00 0x0000ff  model REPLACE  wrapS CLAMP  wrapT CLAMP }
  %s
}
""" % (QUAD % {'x0': -35, 'x1': -5, 'y0': 25, 'y1': 50, 'r': 1})

FEATURES = {'shadow': lambda: SHADOW, 'scene_tex': lambda: scene_texture(False),
            'hazard': lambda: scene_texture(True), 'annotation': lambda: ANNOTATION, 'textured': lambda: TEXTURED,
            'environment': lambda: ENVIRONMENT, 'alphatest': lambda: alpha_quad(1),
            'alpha_pass': lambda: alpha_quad(0), 'texscale': lambda: TEXSCALE}


def frame_times(view, n):
    ts = []
    for _ in range(n):
        t0 = time.perf_counter(); view.redraw(); pump(1); ts.append((time.perf_counter() - t0) * 1e3)
    return ts


doc = None
try:
    step('start')
    features = [f for f in spec['case'].split(',') if f]
    doc = App.newDocument('HardScene')
    box = doc.addObject('Part::Box', 'Box'); box.Length, box.Width, box.Height = 20, 20, 20
    box.Placement = App.Placement(App.Vector(30, 10, 0), App.Rotation())
    cyl = doc.addObject('Part::Cylinder', 'Cyl'); cyl.Radius, cyl.Height = 8, 15
    cyl.Placement = App.Placement(App.Vector(70, 35, 0), App.Rotation())
    grp = doc.addObject('App::DocumentObjectGroup', 'Group'); grp.addObjects([box, cyl])
    doc.recompute()
    cyl.ViewObject.Transparency = 50
    win = Gui.getMainWindow(); win.resize(1100, 800)
    for dock in win.findChildren(QtWidgets.QDockWidget):
        dock.hide()
    win.move(80, 80); win.showNormal(); win.raise_(); win.activateWindow()
    pump(5)
    view = Gui.ActiveDocument.ActiveView
    view.setAnimationEnabled(False)
    viewer = view.getViewer()
    pipeline = spec.get('pipeline')
    if pipeline:
        if not hasattr(viewer, 'setRenderPipeline'):
            data['pipeline'] = {'requested': pipeline, 'available': False}
            raise SystemExit(0)
        viewer.setRenderPipeline(pipeline)
        data['pipeline'] = {'requested': pipeline, 'available': True, 'active': viewer.getRenderPipeline()}
    view.setCamera('#Inventor V2.1 ascii\nOrthographicCamera { viewportMapping ADJUST_CAMERA position 0 0 500 '
                   'orientation 0 0 1 0 nearDistance 1 farDistance 2000 focalDistance 500 height 150 }')
    step('document and camera')
    root = view.getSceneGraph()
    added = coin.SoSeparator(); added.setName('HardSceneRoot')
    for f in features:
        try:
            added.addChild(node_from_iv(FEATURES[f]()))
            data['features'][f] = {'built': True}
        except Exception:
            data['features'][f] = {'built': False, 'error': traceback.format_exc()[-400:]}
    for t in ('ShadowGroup', 'ShadowDirectionalLight', 'SceneTexture2', 'Annotation'):
        data.setdefault('types', {})[t] = not coin.SoType.fromName(t).isBad()
    root.addChild(added)
    step('scene added')
    pump(5)
    data['frames_initial_ms'] = frame_times(view, 5)
    step('initial frames')
    # interaction: the paths ShowRoom saw crash (group selection, preselection, transparency change)
    Gui.Selection.addSelection(grp); pump(3); view.redraw(); pump(2)
    Gui.Selection.setPreselection(box, 'Face6'); pump(3); view.redraw(); pump(2)
    Gui.Selection.clearPreselection(); Gui.Selection.clearSelection(); pump(3)
    cyl.ViewObject.Transparency = 70; pump(3); cyl.ViewObject.Transparency = 50; pump(3)
    step('interaction')
    data['frames_after_ms'] = frame_times(view, 10)
    widget = max((w for w in win.findChildren(QOpenGLWidget) if w.isVisible()), key=lambda w: w.width() * w.height())
    data['viewport'] = {'logical': [widget.width(), widget.height()], 'dpr': widget.devicePixelRatioF()}
    view.redraw(); pump(3)
    img = widget.grabFramebuffer()
    data['image_saved'] = bool(img.save(str(out / 'view.png')))
    step('captured')
    (out / 'observations.json').write_text(json.dumps(data, indent=1, default=str))  # in case saveImage crashes
    try:
        data['saveImage_ok'] = True
        view.saveImage(str(out / 'saveImage.png'), 640, 480, 'Current')
    except Exception as e:
        data['saveImage_ok'] = False; data['saveImage_error'] = repr(e)[:300]
    data['complete'] = True
    step('done')
except SystemExit:
    data['complete'] = True
except BaseException:
    data['error'] = traceback.format_exc()
finally:
    (out / 'observations.json').write_text(json.dumps(data, indent=1, default=str))
    try:
        if doc is not None:
            App.closeDocument(doc.Name)
    except Exception:
        pass
    Gui.getMainWindow().close()
