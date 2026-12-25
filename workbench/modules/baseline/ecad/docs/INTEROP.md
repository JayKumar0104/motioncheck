# Circuitique interoperability

**Principle.** The two tools exchange one versioned JSON document and never import each other. Circuitique is not
needed for any motioncheck-ecad command, and motioncheck-ecad is not needed by Circuitique. The interchange code
(`mcecad/interop/`) needs no OpenCASCADE: it runs in Circuitique's own Python too.

## The document: `mcecad.ecad_interchange`, schema 1

Schema: `mcecad/interop/schema/ecad_interchange.schema.json`. Sections:

| Section | Content | Who writes it |
|---|---|---|
| `design` | `files` entries `{path, sha256, bytes, role}` (the same shape as Circuitique's identity manifest), title block, KiCad version, **mechanical fingerprint** and its categories (outline, holes, placements, models, courtyards, keepouts, thickness) | `mcecad interchange export` |
| `frame` | `kicad_board_v1`: X = KiCad x, Y = -KiCad y, Z up from the bottom face, mm | both |
| `board` | thickness and basis, exact outline primitives, holes with kinds | export |
| `components` | reference, footprint, value, side, placement, attributes (DNP, board-only, BOM/position exclusions), 3D model references, courtyards, **inferred** `mechanical_role` (`external_connector`, `connector`, `user_control`, `mounting`, `generic`) with the rule that produced it | export |
| `requirements` | mechanical intent: `external_access` (ref, axis, profile, plug), `not_populated`, `body_outline`, `faces`, `keepout`, `max_height`, `mounting`; each with its `source` | either side (Circuitique's YAML through the adapter, or hand-written) |
| `findings` | mechanical findings keyed to ECAD identities: references, holes, KiCad coordinates, verdict, reason codes, evidence class, what is missing, what to change | `mcecad interchange findings RESULT.json` |

**Identity.** Two documents are about the same board when their `role: board` SHA-256 values are equal
(`same_design`). The mechanical fingerprint says whether a changed board file changed anything mechanical (a routing
change keeps it; a moved part or hole changes the `placements` or `holes` category). A result is never applied to a
different board: `revision` and `mcecad pin` use the same fingerprint.

## Using Circuitique information without depending on it

`mcecad/interop/circuitique.py` reads, when PyYAML is available (Circuitique's environment has it):

| Circuitique (`requirements.yaml`) | interchange requirement | used by motioncheck-ecad as |
|---|---|---|
| `manufacturing.parts.<refs>.populated: false` | `not_populated` | `[components.<ref>] no_body = true` (a DNP part has no body) |
| `manufacturing.bodies.<ref>` rects with `max_overhang` on one edge | `body_outline` + `external_access` (axis of that edge) | a `[[connector]]` candidate and a cross-check of the model's extent |
| `manufacturing.orientation.<ref>.body_direction` | `faces` | the connector axis |
| `mfg.keepout` areas stated as polygons | `keepout` | `[checks.keepouts] regions` |
| identity manifest `files[role=board].sha256` | (pairing) | `same_design` |

`interchange.to_project` turns requirements into a draft project file; every generated item keeps its source and values
the requirements do not state are left commented for the engineer.

## Example

```sh
bin/mcecad interchange export examples/original_node/node.kicad_pcb --out node.ecad.json
bin/mcecad check examples/original_node/node.toml --out node.result.json
bin/mcecad interchange findings node.result.json --out node.findings.json
```

The electrical and the mechanical result belong together when both name the same board file by SHA-256. They are shown side by side and never
combined into one verdict (as MotionCheck's `pair`).
