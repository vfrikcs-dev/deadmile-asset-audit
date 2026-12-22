# DEAD MILE Asset Audit

A small, dependency-free Python CLI for checking Wavefront OBJ exports before they enter a Blender → Unity (or other game-engine) asset pipeline. It is an independent utility inspired by the QA needs of the indie game DEAD MILE; it does not contain the game's source code, assets, or proprietary data.

## Why
Hand-authored and generated props can look fine in a viewport while carrying broken indices, missing materials, degenerate faces, or unexpectedly high polygon counts. A repeatable, machine-readable check makes it easier to triage batches during production.

## Quick start

Requires Python 3.10+. Clone or download this repository, then run:

```sh
python asset_audit.py path/to/export.obj
python asset_audit.py path/to/exports --max-triangles 20000 --require-uv
python asset_audit.py path/to/exports --json > audit.json
python -m unittest -v
```

The last command runs the automated tests. No external packages or Blender installation are required.

## Checks

- Invalid position, UV, and normal indices (including negative OBJ indices).
- Non-finite coordinates, empty meshes, repeated face vertices, zero-area polygons.
- Boundary and non-manifold edges based on shared vertex indices.
- Per-file vertex/face counts, estimated triangulated polygon count, and axis-aligned bounds.
- Optional UV and triangle-budget requirements.
- Local material libraries, assigned material names, and undefined materials.
- Recursive directory scans, JSON reports, and CI-friendly exit codes.

Use `--require-closed` to make boundary edges errors; leave it off for intentionally open geometry. `--skip-materials` skips local MTL validation. Use `--warnings-as-errors` to make warnings fail CI.

Exit codes: 0 for success, 1 for failing findings, and 2 for invalid arguments or missing inputs.

## Scope and limitations

Version 0.1.0 supports polygonal Wavefront OBJ geometry, not FBX, glTF, Unity prefabs, free-form OBJ curves, or Blender projects. Triangle counts are estimates (n−2 per polygon). Edge checks do not weld coincident vertices or test self-intersections. UV checking verifies references, not UV overlap. Material checks verify MTL definitions, not texture contents. Bounds are in exported coordinates, not automatically converted units. The tool never modifies assets. It is a practical preflight check, not a substitute for visual review or engine import testing.

## Contributing

Bug reports, test fixtures containing original or freely licensed geometry, and pull requests are welcome. Please include a minimal reproduction with expected and actual behavior. Ideas for future versions include glTF support, configurable asset budgets, texture reference checks, CSV reports, and Blender integration.

## License

MIT. See LICENSE.
