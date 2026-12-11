# DrawList fix targets from the hard-scene test (2026-12-10)

## Whose code this is
DrawList (Coin's retained renderer) is an **open, unmerged pull-request stack on FreeCAD's Coin fork**:
- FreeCAD/coin **#28** (retained IR), **#29** (OpenGL backend), **#49** (material, lighting, texture), **#50** (raster), **#52** (picking), **#54** (render-manager integration), **#55** (render layers and delayed replay), the performance PRs **#67–#80**, and **#59** (CoinVisualTests).
- One author, `tritao`, who also wrote the FreeCAD selection-refactor series (#29700 / #32514 / #32515).
- Checked read-only on 2026-12-10: every PR is "review required", none has comments, nothing is merged into `freecad-master`.

So these are **targets for that author's work, not patches for anyone else to apply**. The useful contribution is evidence and ready-made test scenes.

## What was tested
- The retained build in `../coin3d_upstream_alignment_2026-11-06/combined/runtime` (Coin DLL `ea7b8f5d…`), run in `runs/full-02`.
- Same build, same scene: the **LegacyGL** pipeline passes all 8 cases, and **DrawList** fails 7.
- **Source read:** `../coin3d_upstream_alignment_2026-11-06/coin/port`. This is the work package's candidate: baseline plus a face-material change that only adds two `SoLazyElement` exports. The tested DLL is that package's *baseline*. The face-material change doesn't touch the four features below, but the exact match between source and tested binary is **not proven**.
- **Unknown:** which of the upstream PRs (especially #55, delayed replay) this baseline contained.

## The four targets
| # | What DrawList does wrong | Cause found in the source | Proposed fix | Pass condition |
|---|---|---|---|---|
| **T1** | `SoShadowGroup`: the ground is drawn lit with **no shadow**, silently | `SoShadowGroup` has no `IRRender`. The default `SoNode::IRRender` just traverses it like a plain group, so the casters, lights and ground are drawn without the shadow pass. | **First (small, safe):** make it call `markUnsupported`, so the frame falls back to LegacyGL. This mechanism already exists in `SoRenderManager::renderDrawListPipeline`, but **only `SoShaderProgram` uses it**. Same for `SoShadowDirectionalLight` / `SoShadowSpotLight` where they need the pass. **Later, optional:** real shadow support in DrawList. | `scenes/shadow.iv` under DrawList: the same picture as LegacyGL, and the render result reports `usedPipeline = LEGACY_GL` with reason `TRAVERSAL_UNSUPPORTED` |
| **T2** | `SoSceneTexture2`: the quad is **blank white** | `SoSceneTexture2::doAction` does nothing, so its scene is never rendered into a texture under the retained action. | `markUnsupported` in an `IRRender` override, giving LegacyGL fallback. The same applies to `SoSceneTextureCubeMap`. | `scenes/scene_texture.iv` and `annotation_in_texture_pass.iv` match LegacyGL (green cube, cyan marker) |
| **T3** | `SoAnnotation` is **not drawn on top**: the marker stays hidden inside the box | `SoAnnotation` has only `GLRender`. Under the retained action it is traversed inline with depth testing, instead of LegacyGL's behaviour: queued to the end of the frame, then drawn with the depth test **off** (`SoAnnotation::GLRenderBelowPath`). #55's "delayed replay" may cover the queuing; the pictures show the result is still occluded. | Delayed replay with the depth test disabled for annotation content (no depth clear, as in LegacyGL). Until then, `markUnsupported`. | `scenes/annotation_on_top.iv`: the orange sphere is visible over the box, matching LegacyGL |
| **T4** | `Complexity { textureQuality 0.1 }` is **ignored**: a 2×2 checker is blurred into purple | **Confirmed (2026-12-10).** `SoComplexity::doAction` sets complexity and complexity type but **not** texture quality. Only `SoComplexity::GLRender` and `::callback` set `SoTextureQualityElement`. `SoComplexity` has no `IRRender`, so DrawList always samples at Coin's **default quality, 0.5**, which means linear filtering. The quality policy itself is correct. | Give `SoComplexity` an `IRRender` that does what `callback` does: `doAction`, plus set `SoTextureQualityElement` when `textureQuality` is not ignored. Also apply the texture-quality override, as `GLRender` does. | `scenes/texture_quality_nearest.iv`: sharp squares. Re-run `runs/t4-*` with no environment variable: DrawList must PASS |

## T4 diagnosis (2026-12-10): how it was confirmed
Coin reads the "sharp below this quality" limit from `COIN_TEX2_LINEAR_LIMIT` (default 0.2). Moving that limit, without changing the scene, shows which quality each pipeline actually uses. Retained build, `textured` case:

| Limit | LegacyGL (asked for 0.1) | DrawList | Run |
|---|---|---|---|
| 0.2 (default) | sharp | blurred | `runs/t4-default` |
| 0.45 | sharp | blurred | `runs/t4-limit045b` |
| 0.55 | sharp | **sharp** | `runs/t4-limit055b` |
| 0.6 | sharp | **sharp** | `runs/t4-limit060` |
| 0.05 (control: LegacyGL must blur) | blurred | blurred | `runs/t4-limit005` |

DrawList's effective quality lies between 0.45 and 0.55: the default 0.5, not 0.1. LegacyGL honours 0.1. The two `*-aborted-pipe` runs stopped after one trial because of a shell mistake (output pipe closed); they are kept, not used.

**The same pattern may hide elsewhere (leads, not tested).** These nodes set a setting only in `GLRender`, never in `doAction`, and have no `IRRender`. Under DrawList each setting would silently stay at its default:
- `SoEnvironment`: ambient light and light attenuation. DrawList reads `SoEnvironmentElement` for lighting, so a scene's ambient settings may be ignored.
- `SoAlphaTest`: alpha test.
- `SoTextureScalePolicy`: texture scaling.
- `SoBumpMap`, `SoColorIndex`, `SoCamera` (cull volume only), `SoWWWInline`: lower priority.

Found by comparing the element `set` calls in each node's `GLRender` and `doAction` (static scan of `coin/port/src/nodes`). Each needs a scene test before it is called a bug.

## The three suspects, tested (2026-12-10, `runs/suspects-01`)
Run on stock main and the retained build (both pipelines). Each suspect has its own colour oracle.

| Suspect | Result | Evidence |
|---|---|---|
| **`SoEnvironment` (ambient light)** | **Confirmed bug → target T5.** An ambient-only quad lit by `Environment { ambientIntensity 1 ambientColor 1 0 1 }` is magenta in stock and LegacyGL (10,100 px), and dark grey under DrawList (0 magenta). DrawList never receives the environment, so it uses the default ambient. | `002-environment-retained-DrawList` vs `001-…-LegacyGL` |
| `SoAlphaTest` | **Not a bug (lead refuted).** `GREATER 1` discards the whole quad in all three runs. The control (`GREATER 0`) draws it in all three. DrawList gets alpha test through another route. | `003`–`008` |
| `SoTextureScalePolicy` | **No difference found.** My first expectation (that `SCALE_DOWN` removes the middle green texel of a 3×1 texture) was wrong: stock FreeCAD keeps it too. The check was reduced to "the strip is drawn" and judged by comparing pipelines. DrawList differs from LegacyGL by 0.24 % of pixels, the same as the empty scene. The policy's real effect remains untested. | `009`–`011`; first verdicts kept in `check.first-oracle.json` |

**T5 (`SoEnvironment`):**
- **Cause:** `GLRender` sets `SoEnvironmentElement` and `SoLightAttenuationElement`; `doAction` does not; there is no `IRRender`.
- **Fix:** an `IRRender` that sets both elements, as `GLRender` does without the GL calls. DrawList already reads `SoEnvironmentElement` in `SoIRRenderContext::captureFromState`.
- **Pass condition:** `scenes/environment_ambient.iv` shows a magenta quad.

## The general lesson (the most useful single point)
DrawList's default for a node it does not understand is to **draw it as a plain group**, which fails silently. Its own safety net, falling back to LegacyGL, is used by just one node type.

A rule worth proposing: **every node with its own `GLRender` but no `IRRender` is unsupported by default.** An allowlist would then grow as each node is given real retained support. With that rule, T1–T3 become correct pictures at once, through fallback, and any future custom node fails safe instead of drawing wrong.

## Test material ready to offer
- **`scenes/*.iv`:** standalone Inventor files (only `annotation_on_top`, `environment_ambient` and `scene_texture` are reliable outside FreeCAD; see README) using only stock Coin nodes, with a fixed orthographic camera, each targeting one gap. They suit #59's `CoinVisualTests`, which renders `.iv` scenes and compares PNGs.
  - Each file loads with Coin 4.0.10.
  - **Not done:** rendering them standalone. The verified pictures come from the FreeCAD runs, where a real `Part::Box` occludes the annotation. The `.iv` uses a plain grey cube instead.
- **`probe.py` / `check.py`:** the FreeCAD-hosted test and its pixel checker (17 tests, 12 mutation checks).
- **Pictures:** `runs/full-02/*-retained-LegacyGL/view.png` vs `*-retained-DrawList/view.png`.

## Order
1. **T1 + T2 + the general rule** (fallback). The smallest change, it removes three wrong pictures, and it uses the existing mechanism.
2. **T4 and T5:** causes known; one small function each (`SoComplexity::IRRender`, `SoEnvironment::IRRender`).
3. **T3** (needs the delayed-replay design).
4. **Native shadow and scene-texture support:** only if the author wants it.

## Reconciliation notes
- These targets sit in another person's open stack. This repository offers evidence and scenes; it does not propose competing patches.

## Status at the newest stack head (2026-12-10, read-only GitHub check)
FreeCAD/coin #80 head `17a9e4b21b64`: the five nodes still have no `IRRender`, only `SoShaderProgram` calls `markUnsupported`, and the IR action has no annotation handling. **Source check only; not re-run.**

## Confirmed by running the #80 head (2026-12-10)
A standalone C++ renderer linked against a Coin built from `17a9e4b21b64` (README, last section, and `runs/iv-head-native`) shows:
- **Findings 2, 3 and 5 reproduce:** the old renderer is correct and DrawList is wrong.
- **No scene triggered the fallback:** every DrawList render reported `used = DrawList`, fallback `NONE`.

Findings 1 and 4 at the head rest on the source check plus the earlier FreeCAD-hosted runs, because their standalone scenes are not reliable.
