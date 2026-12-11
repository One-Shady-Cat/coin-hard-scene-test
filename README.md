# Coin3D "hard scene" test (2026-12-10)

A test that checks whether a FreeCAD/Coin build still draws the Coin features that view add-ons such
as ShowRoom rely on. It uses **only stock Coin nodes**, written as Inventor text; there is no
ShowRoom code here (so no licence question). It came from the ShowRoom comparison
(`../showroom_comparison_2026-12-10/COMPARISON.md`, findings 1 and 2).

Status: research; Windows only. Not affiliated with or reviewed by the Coin or FreeCAD projects.

**Correction (2026-12-10, second commit):** rendered outside FreeCAD, only three of the six `scenes/*.iv` files work as standalone tests: `annotation_on_top.iv`, `environment_ambient.iv`, `scene_texture.iv`. The other three (`shadow`, `annotation_in_texture_pass`, `texture_quality_nearest`) do not behave as intended standalone; the FreeCAD-hosted runs are the evidence for those findings. See "Standalone scene renders" and "Run on the newest DrawList code" below.

**AI disclosure:** built, run and written with Claude Opus 5.5 (Claude Code) under a process owned by the repository owner. Licence: MIT (`LICENSE`). The scenes use only stock Coin nodes; no Coin or ShowRoom code is included.

**Paths:** the documents mention folders on the test computer (`F:\...`, `D:\...`). In this repository the same files sit at the top level; `config.json` lists the FreeCAD runtimes of that computer and must be edited to run elsewhere. `native/ivrender_native.cpp` is the standalone C++ renderer (its original folder is `../coin3d_drawlist_head_2026-12-10`).

## What it draws (top view, fixed camera)
| Feature | Stock Coin nodes | Colour the checker looks for |
|---|---|---|
| Shadow | `ShadowGroup` + `ShadowDirectionalLight`, grey block over a yellow ground | dark yellow (the shadow) |
| Scene texture | `SceneTexture2` rendering its own little scene (green cube) onto a quad | green |
| Hazard | the same, with an `Annotation` (cyan) inside the texture's scene: a delayed path queued from inside a pass, the cause of ShowRoom's crashes | cyan |
| Annotation | `Annotation` sphere hidden inside an opaque FreeCAD `Part::Box` | flat orange (visible only if drawn on top) |
| Texture | `Texture2` red/blue checker, explicit `TextureCoordinate2`, `textureQuality 0.1` | red and blue, sharp (not blended to purple) |
| FreeCAD | `Part::Box`, a 50 % transparent `Part::Cylinder`, both in a group; the group is selected, preselected and cleared, transparency changed | (not counted) |

Cases: each feature alone, `base` (none), `all_safe` (all but the hazard) and `all_hazard`.

## How to run
```
D:\python.exe -I run.py <label> [--builds a,b] [--cases c1,c2]
D:\python.exe -I check.py runs/<label>
D:\python.exe -I tests/test_check.py
```
- **`run.py`:** one bounded FreeCAD process per build × case × render pipeline. Each has a fresh profile and a Job Object limit (240 s, 4 GiB, 8 MiB logs).
- **`check.py`:** an independent verdict from the receipt, the observations and the captured `view.png`, by counting pixels per colour.
  - It ignores the right 10 % of the view (navigation cube, axis cross).
  - It compares each candidate with the first build of its family. DrawList is compared with LegacyGL on the same build.
  - A run that finished every step and then crashed while FreeCAD shut down is judged on its picture and flagged `[crash at exit]`.
- **Checker tests:** 17 tests on synthetic PNGs. Twelve deliberate breakages of the checker were each caught (mutation check).

## Results: `runs/full-02` (72 trials, the evidence run)
| Build | Coin | Result |
|---|---|---|
| FreeCAD main `0f6000ab21` (stock build) | 4.0.10 | 8/8 PASS |
| Installed FreeCAD 26.3 | 4.0.10 | 8/8 PASS, **every run crashes on exit** (even `base`: the known 26.3 shutdown crash, not this scene) |
| Sandboxes on FreeCAD 1.1.4: A (Coin 4.0.3), B (master), C (PR #833), F (#833 hardening v3) | 4.0.3 / 4.0.10 | 8/8 PASS each. B, C and F differ from A by at most 0.01 % of pixels |
| Sandbox W2 (Codex package-gate Coin) | 4.0.10 | 8/8 PASS, **every run crashes on exit** (as 26.3; W2 is built on the weekly) |
| Retained-renderer build, LegacyGL pipeline | 4.0.10 | 8/8 PASS |
| **Retained-renderer build, DrawList pipeline** | 4.0.10 | **1/8 PASS: 7 regressions against its own LegacyGL** |

### DrawList (the retained renderer's new pipeline): what it does not draw
Seen in the pictures and confirmed by the checker:
- **No shadow.** `ShadowGroup` draws the ground lit, with no shadow.
- **Scene texture blank.** `SceneTexture2` shows a plain white quad (0 green pixels).
- **Annotation inside a texture pass not drawn** (follows from the blank scene texture).
- **Annotation not on top.** The orange sphere stays hidden inside the box (0 orange pixels).
- **Texture blurred.** The checker is linearly filtered into purple, so `Complexity { textureQuality 0.1 }` is ignored. **Cause confirmed** (FIX_TARGETS.md, T4): `SoComplexity` sets texture quality only in `GLRender`, so DrawList uses the default 0.5.
- **The plain scene (`base`) matches LegacyGL closely** (0.24 % of pixels differ).

So DrawList is not yet a drop-in replacement for scenes that use shadows, scene textures,
annotations or texture-quality settings. Any view add-on of this kind (ShowRoom, MatCap-style
shaders) would look wrong under it. That matches its earlier selection result (7/10 in
`coin3d_retained_alpha_2026-11-06`) and adds four feature gaps.

### Hazard (ShowRoom's crash path)
An `Annotation` inside a `SceneTexture2` scene, plus FreeCAD selection, preselection and transparency changes, **did not crash any build** here. ShowRoom's crashes need more than this:
- selection on top;
- sketch edit;
- assembly drag.

This test reproduces the setup, not the crash. Turning it into a crash reproducer is open.

## Evidence and history
- **`runs/smoke-03`:** first working smoke run on stock main.
- **`runs/full-01`:** first full run, **superseded**. Kept because it exposed two checker flaws:
  - FreeCAD 1.1.4's red/green/blue axis cross was counted as stray feature colour (fixed by ignoring the right 10 %);
  - DrawList's purple red/blue blend was counted as the old magenta annotation colour, hiding the missing annotation (fixed by making the annotation flat orange).

  Both fixes are tested. Its DrawList findings are the same as in `full-02`.
- **Coin parser quirk found on the way:** a lone top-level `Annotation` after a blank line fails to parse ("Expected '{'; got '.'") on Coin 4.0.10. The probe wraps every fragment in a `Separator`.

## Not covered
- Real GPU and driver variety: one host, an RX 6700 XT.
- Linux and macOS.
- Perspective cameras.
- Timing: per-frame times are recorded but not compared.
- A real ShowRoom install.
- The crash sequences ShowRoom reports (sketch edit, assembly drag).

## Suspects follow-up (`runs/suspects-01`)
- **`SoEnvironment` ambient is ignored by DrawList:** confirmed, new target T5.
- **`SoAlphaTest` works.**
- **`SoTextureScalePolicy`:** no difference from LegacyGL (the original oracle was wrong and was narrowed; see FIX_TARGETS.md).

Checker: 22 tests; 7 more mutation checks caught.

## Standalone scene renders (`ivrender.py`, `ivcheck.py`, `runs/iv-*`, 2026-12-10)
Each `scenes/*.iv` file was rendered **outside FreeCAD's viewer**: Coin's `SoRenderManager` drawing into an offscreen OpenGL 4.6 compatibility context, once per pipeline.

| Scene | Main Coin (LegacyGL) | Retained LegacyGL | Retained DrawList | Usable as a standalone test? |
|---|---|---|---|---|
| `annotation_on_top.iv` | PASS | PASS | FAIL (not on top) | **Yes** |
| `environment_ambient.iv` | PASS | PASS | FAIL (no ambient) | **Yes** |
| `scene_texture.iv` | PASS | PASS | FAIL (white quad) | **Yes** |
| `shadow.iv` | FAIL (black ground) | FAIL (shadow too faint for the checker) | FAIL (nothing drawn) | **No**: behaves differently standalone |
| `annotation_in_texture_pass.iv` | FAIL (no cyan marker) | FAIL | FAIL | **No** |
| `texture_quality_nearest.iv` | PASS | PASS | FAIL (nothing drawn at all, unlike inside FreeCAD, where it was blurred) | **No** for DrawList |

The FreeCAD-hosted runs (`runs/full-02`, `runs/t4-*`, `runs/suspects-01`) remain the evidence for findings 1 and 4. The first attempt (`runs/iv-*-failed-bgcolor`) failed on a wrong colour type in my script; it is kept.

## ShowRoom crash reproduction attempt (`crash_probe.py`, `runs/crash-01`, 2026-12-10)
- **Setup:** an `SoSceneTexture2` whose scene **shares FreeCAD's own object nodes** (`ViewObject.RootNode`), mapped onto a cube in the main view, with no `SoAnnotation` guard. This is the situation ShowRoom's pitfalls describe.
- **Sequence:** redraws → select a group → preselect a face → select a face → transparency changes → sketch edit (`setEdit` / `resetEdit`) → 20-step placement drag.
- **Control:** the same sequence without the pass.
- **Result:** **no crash in any build** (main, 26.3, sandboxes A/B/C/F/W2, retained LegacyGL and DrawList). Every trial reached `done`. 26.3 and W2 died only at exit, as always.
- **Proof the pass really rendered FreeCAD's nodes:** `runs/crash-01/*-pass-*/initial.png` shows the box and the transparent cylinder on the textured cube.
- **Not tried:**
  - FreeCAD's "selection on top" preference;
  - assembly part dragging (needs the Assembly workbench);
  - ShowRoom's own multi-pass ambient occlusion;
  - an annotation inside the pass together with FreeCAD's delayed nodes.

## Run on the newest DrawList code (FreeCAD/coin #80 head `17a9e4b21b64`, 2026-12-10)
- **Coin built** from `stack/retained-instance-data` with the same options as the research build (`D:\coin3d_drawlist_head_2026-12-10\build`, no compile errors).
- **The FreeCAD-hosted test could not run with it.** A copy of the retained runtime with this `Coin4.dll` fails to load: `FreeCADGui` and pivy's `_coin` both need a Coin function the newest branch lacks ("The specified procedure could not be found", `runs/head-smoke-01`). That FreeCAD was built against the older research Coin; running it would need FreeCAD and pivy rebuilt.
- **Instead, a standalone C++ renderer** linked directly against that Coin (`../coin3d_drawlist_head_2026-12-10/ivrender_native.cpp`): hidden WGL context, offscreen framebuffer, `SoRenderManager` with an explicit pipeline; it also reports the manager's `RenderResult`. Results are in `runs/iv-head-native`.

| Scene | LegacyGL | DrawList | DrawList `RenderResult` |
|---|---|---|---|
| `annotation_on_top.iv` | PASS | **FAIL** (not on top) | used DrawList, fallback NONE |
| `environment_ambient.iv` | PASS | **FAIL** (no ambient) | used DrawList, fallback NONE |
| `scene_texture.iv` | PASS | **FAIL** (blank) | used DrawList, fallback NONE |
| `shadow.iv`, `annotation_in_texture_pass.iv`, `texture_quality_nearest.iv` | not reliable standalone (as before) | — | used DrawList, fallback NONE |

**So findings 2, 3 and 5 are now confirmed by running the newest head, not only by reading it.** Every DrawList render reported `usedPipeline = DrawList` with fallback `NONE`, including the shadow and scene-texture scenes: no node triggered the LegacyGL fallback. That confirms the general point (fallback is not used for these nodes) at the head.
