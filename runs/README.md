# Runs (evidence)

- `full-02`: the evidence run (72 trials).
- `full-01`: the first full run, superseded (exposed two checker flaws; see the top-level README).
- `smoke-03`: first working smoke run.
- `t4-*`: the texture-quality diagnosis (`COIN_TEX2_LINEAR_LIMIT` bracketing). `*-aborted-pipe` stopped after one trial because of a shell mistake; kept, not used.
- `suspects-01`: SoEnvironment / SoAlphaTest / SoTextureScalePolicy. `check.first-oracle.json` holds the verdicts before the texture-scale oracle was narrowed.

Per-trial FreeCAD profile folders were left out of the published copy. Paths inside the JSON files are those of the test computer.
