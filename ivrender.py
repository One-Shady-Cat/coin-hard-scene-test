"""Render the standalone .iv scenes outside FreeCAD's viewer: Coin's SoRenderManager into an
offscreen OpenGL 3.3 compatibility context (PySide6), one PNG per scene and pipeline.

    <FreeCAD bin>/python.exe -I ivrender.py <scenes dir> <out dir> [LegacyGL,DrawList]

Uses FreeCAD's Python only for pivy and Qt; no FreeCAD document, viewer or workbench is involved.
Pipelines other than LegacyGL need a Coin with SoRenderManager.setRenderPipeline (the retained build).
Writes <out>/<scene>-<pipeline>.png and <out>/ivrender.json (what ran, what failed).
"""
import json, os, sys, traceback
sys.path.insert(0, os.path.dirname(sys.executable))
import FreeCAD  # noqa: F401  (puts pivy and the Qt plugins on the path)
import json, os, sys, traceback  # FreeCAD's import can reset this namespace
from pathlib import Path
from pivy import coin
from PySide6 import QtGui, QtOpenGL

W, H = 1100, 600
scenes_dir, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
pipelines = (sys.argv[3] if len(sys.argv) > 3 else 'LegacyGL').split(',')
out_dir.mkdir(parents=True, exist_ok=True)

coin.SoDB.init()
app = QtGui.QGuiApplication([])
fmt = QtGui.QSurfaceFormat()
fmt.setVersion(3, 3); fmt.setProfile(QtGui.QSurfaceFormat.OpenGLContextProfile.CompatibilityProfile)
fmt.setDepthBufferSize(24); fmt.setStencilBufferSize(8)
surface = QtGui.QOffscreenSurface(); surface.setFormat(fmt); surface.create()
ctx = QtGui.QOpenGLContext(); ctx.setFormat(fmt)
report = {'coin_version': coin.SoDB.getVersion(), 'context_created': bool(ctx.create()), 'results': []}
assert report['context_created'] and ctx.makeCurrent(surface), 'no OpenGL context'
fbo_fmt = QtOpenGL.QOpenGLFramebufferObjectFormat()
fbo_fmt.setAttachment(QtOpenGL.QOpenGLFramebufferObject.Attachment.CombinedDepthStencil)
report['gl'] = {'version': list(ctx.format().version()), 'profile': str(ctx.format().profile())}

for iv in sorted(scenes_dir.glob('*.iv')):
    for pipe in pipelines:
        rec = {'scene': iv.stem, 'pipeline': pipe}
        try:
            inp = coin.SoInput()
            if not inp.openFile(str(iv)):
                raise RuntimeError('cannot open')
            root = coin.SoDB.readAll(inp)
            if root is None:
                raise RuntimeError('does not parse')
            root.ref()
            fbo = QtOpenGL.QOpenGLFramebufferObject(W, H, fbo_fmt)
            fbo.bind()
            rm = coin.SoRenderManager()
            rm.setSceneGraph(root)
            rm.setWindowSize(coin.SbVec2s(W, H)); rm.setSize(coin.SbVec2s(W, H))
            rm.setViewportRegion(coin.SbViewportRegion(W, H))
            rm.setBackgroundColor(coin.SbColor4f(0.35, 0.35, 0.55, 1.0))
            if pipe != 'LegacyGL':
                if not hasattr(rm, 'setRenderPipeline'):
                    rec['result'] = 'UNSUPPORTED (no setRenderPipeline in this Coin)'
                    report['results'].append(rec); fbo.release(); root.unref(); continue
                rm.setRenderPipeline(getattr(coin.SoRenderManager, 'RenderPipeline_DRAW_LIST'))
            for _ in range(3):   # a few frames: scene textures and shadow maps settle
                rm.render(True, True)
            ctx.functions().glFinish()
            if hasattr(rm, 'getRenderPipeline'):
                rec['active_pipeline'] = str(rm.getRenderPipeline())
            img = fbo.toImage()
            rec['png'] = f'{iv.stem}-{pipe}.png'
            rec['saved'] = bool(img.save(str(out_dir / rec['png'])))
            rec['result'] = 'rendered'
            fbo.release()
            del rm
            root.unref()
        except Exception:
            rec['result'] = 'ERROR'; rec['error'] = traceback.format_exc()[-500:]
        report['results'].append(rec)

ctx.doneCurrent()
(out_dir / 'ivrender.json').write_text(json.dumps(report, indent=1))
print(json.dumps({'gl': report['gl'], 'results': [(r['scene'], r['pipeline'], r['result']) for r in report['results']]}, indent=0))
