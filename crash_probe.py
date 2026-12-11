"""Crash probe: try to reproduce the crash ShowRoom documents (docs/agents/pitfalls.md, "Delayed paths").

ShowRoom's account: an SoSceneTexture2 renders its scene with the view's own render action; when that
scene holds FreeCAD's own nodes, FreeCAD queues delayed paths (transparent shapes, "selection on top",
annotations) from INSIDE the pass. Coin then replays the queue from the wrong root: nodes vanish or
FreeCAD crashes in SoSeparator::GLRenderInPath (seen selecting a group, editing a sketch, dragging parts).

This probe builds that situation from stock nodes and FreeCAD's own scene nodes (shared, not copied):
  case 'pass'   : an SoSceneTexture2 whose scene contains every object's ViewObject.RootNode, mapped on a
                  quad in the main view (no SoAnnotation guard around it, unlike ShowRoom 1.4.0)
  case 'nopass' : the same document and sequence without the pass (control)
Sequence (each step logged to progress.txt, so a crash shows where it happened):
  redraws -> select group -> preselect a face -> select a face -> transparency change ->
  sketch edit (setEdit / resetEdit, if Sketcher exists) -> placement drag (20 small moves) -> done
"""
import ctypes, json, os, sys, time, traceback, hashlib
from pathlib import Path

spec = json.loads(Path(os.environ['HARDSCENE_TRIAL']).read_text())
out = Path(spec['run_dir'])
sys.path.insert(0, str(Path(sys.executable).parent))
import FreeCAD as App, FreeCADGui as Gui
App.ParamGet('User parameter:BaseApp/Preferences/General').SetString('AutoloadModule', 'PartWorkbench')
Gui.showMainWindow()
import ctypes, json, os, sys, time, traceback, hashlib  # GUI start can reset this namespace
from pathlib import Path
from pivy import coin
from PySide import QtCore, QtWidgets
try:
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
except Exception:
    QOpenGLWidget = QtWidgets.QOpenGLWidget


def grab(name):
    try:
        w = max((x for x in Gui.getMainWindow().findChildren(QOpenGLWidget) if x.isVisible()), key=lambda x: x.width() * x.height())
        w.grabFramebuffer().save(str(out / (name + '.png')))
    except Exception:
        data.setdefault('grab_errors', []).append(name)

data = {'schema': 'hardscene-crash/1', 'spec': spec, 'freecad_version': App.Version(),
        'coin_version': coin.SoDB.getVersion(), 'steps': []}


def step(name):
    data['steps'].append(name)
    (out / 'progress.txt').write_text('\n'.join(data['steps']))
    (out / 'observations.json').write_text(json.dumps(data, indent=1, default=str))


def pump(n=3):
    for _ in range(n):
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, 20)


def frames(view, n=3):
    for _ in range(n):
        view.redraw(); pump(1)


doc = None
try:
    step('start')
    case = spec['case_name']
    doc = App.newDocument('CrashProbe')
    import Part
    box = doc.addObject('Part::Box', 'Box'); box.Length, box.Width, box.Height = 20, 20, 20
    cyl = doc.addObject('Part::Cylinder', 'Cyl'); cyl.Radius, cyl.Height = 8, 15
    cyl.Placement = App.Placement(App.Vector(40, 0, 0), App.Rotation())
    grp = doc.addObject('App::DocumentObjectGroup', 'Group'); grp.addObjects([box, cyl])
    sketch = None
    try:
        import Sketcher  # noqa: F401
        sketch = doc.addObject('Sketcher::SketchObject', 'Sketch')
        sketch.addGeometry(Part.LineSegment(App.Vector(0, 0, 0), App.Vector(30, 0, 0)))
        sketch.Placement = App.Placement(App.Vector(0, 0, 25), App.Rotation())
    except Exception:
        data['sketcher'] = 'not available'
    doc.recompute()
    cyl.ViewObject.Transparency = 50
    win = Gui.getMainWindow(); win.resize(1100, 800); win.showNormal(); pump(5)
    view = Gui.ActiveDocument.ActiveView
    view.setAnimationEnabled(False); view.viewIsometric(); view.fitAll()
    step('document')
    if case == 'pass':
        if not hasattr(coin, 'SoSceneTexture2'):
            raise RuntimeError('pivy has no SoSceneTexture2 class in this build')
        tex = coin.SoSceneTexture2()
        pass_scene = coin.SoSeparator()
        pass_scene.addChild(coin.SoDirectionalLight())
        cam = coin.SoPerspectiveCamera(); pass_scene.addChild(cam)
        for o in doc.Objects:
            vo = getattr(o, 'ViewObject', None)
            if vo is not None and getattr(vo, 'RootNode', None) is not None:
                pass_scene.addChild(vo.RootNode)          # FreeCAD's own nodes, shared
        cam.viewAll(pass_scene, coin.SbViewportRegion(256, 256))
        quad = coin.SoSeparator(); quad.setName('CrashProbePass')
        quad.addChild(coin.SoTransform())
        tex.size.setValue(256, 256)
        tex.scene.setValue(pass_scene)
        holder = coin.SoSeparator()
        holder.addChild(tex)
        cube = coin.SoCube(); cube.width = cube.height = cube.depth = 10
        holder.addChild(cube)
        quad.addChild(holder)
        view.getSceneGraph().addChild(quad)
        data['pass_children'] = pass_scene.getNumChildren()
    step('pass built' if case == 'pass' else 'no pass (control)')
    frames(view, 5); grab('initial'); step('initial frames')
    Gui.Selection.addSelection(grp); frames(view); step('select group')
    Gui.Selection.setPreselection(box, 'Face6'); frames(view); step('preselect face')
    Gui.Selection.clearPreselection(); Gui.Selection.clearSelection()
    Gui.Selection.addSelection(box, 'Face6'); frames(view); step('select face')
    Gui.Selection.clearSelection()
    cyl.ViewObject.Transparency = 70; frames(view); cyl.ViewObject.Transparency = 30; frames(view); step('transparency')
    if sketch is not None:
        Gui.ActiveDocument.setEdit(sketch.Name); pump(10); frames(view, 5); grab('sketch_edit'); step('sketch edit')
        Gui.ActiveDocument.resetEdit(); pump(10); frames(view, 3); step('sketch edit closed')
    base = box.Placement
    for i in range(20):
        box.Placement = App.Placement(App.Vector(i * 0.5, 0, 0), App.Rotation()); pump(1); view.redraw()
    box.Placement = base; frames(view); grab('final'); step('placement drag')
    data['complete'] = True
    step('done')
except BaseException:
    data['error'] = traceback.format_exc()
    (out / 'observations.json').write_text(json.dumps(data, indent=1, default=str))
finally:
    try:
        if doc is not None:
            App.closeDocument(doc.Name)
    except Exception:
        pass
    Gui.getMainWindow().close()
