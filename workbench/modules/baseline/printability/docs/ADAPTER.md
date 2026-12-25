# Isolated Workbench adapter

The independent service adopts the graphite surfaces, blue focus, amber warnings, Inter and JetBrains Mono, face witnesses and read-only evidence boundary. The analysis uses its own mesh and ray methods. It imports no checker, DFMA or Workbench modules and sends no messages to those applications.

## Inputs

`printability.adapter.review_bundle` accepts the decoded `MeshBundle` dictionary and one exact solid key. Float32 positions and UInt32 indices are little-endian base64. FaceRange.start and count refer to indices, in ascending one-based face order. The adapter refuses ambiguous keys, missing ranges, zero-triangle faces, invalid indices and partial mappings. This narrows the supported display contract deliberately. It cannot supply a spatial review of missing triangles.

```python
from printability.adapter import review_bundle, focus

event = review_bundle(bundle, solid_key, priorities={"contact": 5}, cosmetic=[17])
witness = focus(event, current_model_id, "+Z", 0)
```

Use a real face number in place of 17. Inspect the selected pose's findings before requesting one by index. The return channel is `printability.advisories`. The consumer can use `key`, `face_index`, `point_mm` and `build_rows` for a local view. A missing face denotes a process or whole-part issue. A changed model ID raises an error. Discard reports after any change to geometry, placement, profile, cosmetic marks, priorities or analysis settings. Binding hashes identify the submitted combination, with no signature or authorization semantics. The adapter is tested with a synthetic wire bundle. It has no live hooks.

## Correspondence

The standalone report schema is `motioncheck.printability/1`. Part identity combines file SHA-256, zero-based selected item, source units and the mesh hash. An adapter source instead uses the submitted triangle stream and model ID plus solid key. The displayed mesh carries no CAD cylinder parameters, so adapter findings use mesh estimators. Standalone STEP uses TopExp exploration order on the selected solid. Independently loaded STEP face order need not match a separate Workbench import. Use the bundle path for exact display identity.

| Field | Representation |
|---|---|
| display.triangles, display.cells | Non-indexed xyz triples, nine little-endian Float32 values per triangle or cell |
| display.face | UInt32 source face per triangle. One-based CAD explorer index or original mesh triangle number |
| display.source | Zero-based UInt32 source triangle per cell |
| display.thickness, display.edge | Float32 normal depth or −1 for unknown, and local sampling edge in mm |
| poses[].support | UInt8 per cell. 0 ordinary, 1 exposed, 2 two bearings, 3 bed |
| findings[].ids, optional cells | UInt32 implicated source triangles and optional exact sample indices |
| findings[].point, probe, line | Source-frame mm witness, thickness metadata and optional bridge measurement endpoints |
| frame, low, size | Rows map source column vectors to build space. Subtract low and half the XY size to centre on the plate. The viewer additionally centres Z for orbiting. |

Typed buffers are base64. Normal JSON downloads omit the heavy display buffers. The loopback HTTP interface accepts a single raw file in a POST to `/inspect` with the URL-encoded JSON header `X-Review` containing name, units for STL, optional index, pitch, profile, weights and cosmetic array. The service accepts only local Host and same-origin browser requests. Use the CLI for batch work. Applications should display advisory results separately from verification, comparison credit, approval and any roll-up.
