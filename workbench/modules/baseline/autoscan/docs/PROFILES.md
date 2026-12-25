# Review profiles

A profile is the set of screening values AutoScan compares measurements against. **No profile value is an
engineering requirement**: every finding that uses one names the profile, the value and its basis, and the active
profile is printed at the top of the text summary, the HTML page and the JSON (`profile`). The default is `screening`.

```
bin/autoscan profiles                      # list
bin/autoscan profiles --show fdm-printed   # every value with its basis (JSON)
bin/autoscan scan model.step --profile electronics-enclosure
bin/autoscan scan model.step --profile ./my_profile.toml
```

| value | meaning | screening | geometry-only | precision-machined | fdm-printed | electronics-enclosure |
|---|---|---|---|---|---|---|
| `static_clearance_mm` | gap below which a pair is a C05 review finding (0 = no clearance findings) | 0.30 | 0 | 0.10 | 0.40 | 0.50 |
| `near_band_mm` | parallel faces this close without touching (C06), or overlapping this little (C04 shallow overlap) | 0.05 | 0.01 | 0.02 | 0.10 | 0.05 |
| `alignment_tol_mm` | hole axes offset more than this are misaligned (C08) | 0.01 | 0.01 | 0.005 | 0.10 | 0.05 |
| `tool_margin_mm` | tool corridor = head diameter + 2 x margin (C09) | 0.25 | 0.25 | 0.25 | 0.50 | 0.50 |
| `tool_length_mm` | tool corridor length (C09) | 40 | 40 | 40 | 40 | 60 |
| `corridor_length_mm` | opening corridor length (C07) | 40 | 40 | 40 | 40 | 60 |
| `mouth_zone_mm` | material this close to a mouth covers it (C07) | 1.0 | 1.0 | 1.0 | 1.5 | 1.0 |
| `near_miss_mm` | a direction blocked only by an intrusion this small is worth a look (C10) | 2.0 | 2.0 | 1.0 | 2.0 | 2.0 |

Common to every profile (overridable in a profile file): contact tolerance 1e-4 mm and interference volume 1e-3 mm^3
(the checker's), press-fit band 0.0015 D + 0.02 mm, thread ratio 0.70-0.95, coaxial 0.01 mm / 0.5 deg, parallel
0.5 deg (faces) and 1 deg (hole axes), stack gap 1 mm, duplicate 99 %, coincident 90 % of the larger volume,
near-identical volume 2 %, at most 14 removal directions, 400 distance evaluations per relation, witness step 0.05 mm,
sliver below 1e-6 mm^3 or 0.01 mm, shape tolerance above 0.01 mm reported.

## A profile file

```toml
[profile]
name = "my-product"
title = "My product's packaging rules"
description = "From drawing DWG-1234 rev C"

[values]                     # every one of the eight values is required: none is defaulted silently
static_clearance_mm = 0.4
near_band_mm = 0.05
alignment_tol_mm = 0.05
tool_margin_mm = 0.5
tool_length_mm = 50.0
corridor_length_mm = 50.0
mouth_zone_mm = 1.0
near_miss_mm = 2.0

[basis]                      # every value needs a basis line (SPEC A4)
static_clearance_mm = "DWG-1234 note 7: 0.4 mm between boards and housing"
near_band_mm = "..."
# ...
```

Unknown keys, missing values, missing basis lines and non-finite or negative numbers are errors. A clearance value
that should become a real requirement for a pair is confirmed per pair (`autoscan confirm`, proposal kind
`clearance`); the checker then verifies it with proof on every revision.
