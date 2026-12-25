"""Sensor-cartridge example for motioncheck-core: a removable sensor cartridge in a keyed enclosure.

Original example geometry (declared test values, not a product). Every dimension is in the table below; nothing else
in this file is a dimension. Frame: X is the extraction direction (+X leaves the bay through its open front), Y is
across the bay, Z is up; the bay floor's top face is Z = 2.

Solids (labels in the STEP file):
  housing     the bay: floor, rear wall and two side walls in one solid, open at the front (+X) and at the top
  bezel       the top cover over the bay, with the sensor aperture; it rests on the walls
  latch_boss  a rectangular boss pressed into the bezel, hanging down over the cartridge's right-hand lane
  key_rail    the keying rail on the floor, off-centre, running in the sled's keyway (the cartridge rides on it)
  sled        the cartridge body, with the keyway cut along its underside
  sensor      the sensor module on the sled (centre lane)
  window      the sensor's optical window, on top of the sensor, under the bezel aperture
  connector   a low connector on the sled (right-hand lane, just behind the boss)
  shield_can  a taller shield can on the sled (right-hand lane, behind the connector)

Revisions (the only difference between the two files is LATCH_BOSS_HEIGHT):
  cartridge_revA.step  latch_boss height 3.20 mm: its tip is 0.20 mm above the connector and 0.30 mm BELOW the shield
                       can's top, so the extraction stroke runs the shield can into the boss mid-stroke
  cartridge_revB.step  latch_boss height 2.40 mm: tip 0.80 mm higher, 1.00 mm above the connector, 0.50 mm above the
                       shield can

Run: <qualified python> examples/cartridge/make_cartridge.py [--out DIR]
Writes cartridge_revA.step, cartridge_revB.step and the three core inputs (cartridge_revA.core.toml,
cartridge_revB.core.toml, cartridge_borderline.core.toml) with the SHA-256 of the STEP bytes. Never overwrites.
"""
import hashlib
import os
import sys

import build123d as bd

HERE = os.path.dirname(os.path.abspath(__file__))

# ---- dimension table (mm) -------------------------------------------------------------------------------------------
FLOOR_TOP_Z = 2.0             # housing: floor Z 0..2
FRONT_X = 46.0                # housing, bezel: the open front of the bay (front faces of floor, walls and bezel)
REAR_GAP = 0.503              # housing: drawn gap between the cartridge's rear face (X 0) and the rear wall
REAR_WALL_T = 2.0             # housing: rear wall thickness (X -2.503..-0.503)
SIDE_GAP = 0.80               # housing: gap between each side of the sled and its side wall
WALL_T = 2.0                  # housing: side wall thickness
WALL_TOP_Z = 13.5             # housing: top of the rear and side walls = underside of the bezel
BEZEL_T = 2.0                 # bezel: plate thickness (Z 13.5..15.5)
APERTURE_X = (10.0, 16.0)     # bezel: sensor aperture, X extent
APERTURE_Y = (-4.0, 4.0)      # bezel: sensor aperture, Y extent
SLED_X = (0.0, 40.0)          # sled: length (rear face at X 0 in the drawn, installed pose)
SLED_HALF_W = 11.5            # sled: half width (Y -11.5..11.5)
SLED_Z = (3.0, 5.0)           # sled: 1.0 mm above the floor, resting on the key rail
KEYWAY_Y = (-7.6, -2.4)       # sled: keyway slot along the whole underside (X 0..40), 0.6 mm deep
KEYWAY_TOP_Z = 3.6            # sled: roof of the keyway
KEY_RAIL_X = (2.0, 44.0)      # key_rail: length on the floor
KEY_RAIL_Y = (-7.0, -3.0)     # key_rail: off-centre (keys the cartridge's orientation); 0.6 mm from each keyway side
KEY_RAIL_TOP_Z = 3.6          # key_rail: its top carries the cartridge (touches the keyway roof)
SENSOR_X = (8.0, 18.0)        # sensor: footprint X
SENSOR_Y = (-5.0, 5.0)        # sensor: footprint Y (centre lane)
SENSOR_TOP_Z = 12.0           # sensor: top face (it stands on the sled, Z 5..12)
WINDOW_T = 0.5                # window: thickness, same footprint as the sensor (Z 12.0..12.5)
# window top 12.5 -> bezel underside 13.5: 1.00 mm (the keep-out the static check asks about)
LANE_Y = (6.5, 10.5)          # connector and shield_can: right-hand lane on the sled
CONNECTOR_X = (28.0, 32.0)    # connector: footprint X (front face 2.0 mm behind the boss)
CONNECTOR_TOP_Z = 10.10       # connector: top face
SHIELD_CAN_X = (18.0, 24.0)   # shield_can: footprint X (front face 10.0 mm behind the boss)
SHIELD_CAN_TOP_Z = 10.60      # shield_can: top face
LATCH_BOSS_X = (34.0, 36.0)   # latch_boss: footprint X
LATCH_BOSS_Y = (7.0, 10.0)    # latch_boss: footprint Y (inside the right-hand lane)
LATCH_BOSS_HEIGHT = {"A": 3.20, "B": 2.40}   # latch_boss: hangs from the bezel underside (Z 13.5) down by this much
STROKE_MM = (0.0, 50.0)       # extraction: straight +X translation of the whole cartridge, 50 mm (fully out at the end)
EXTRACT_FLOOR_MM = 0.30       # extraction: required clearance to every obstacle along the stroke
KEEPOUT_FLOOR_MM = 0.50       # static keep-out: window to bezel at the installed pose
REAR_KEEPOUT_FLOOR_MM = 0.50  # borderline check: cartridge rear face to the rear wall at the installed pose
BAND_MM = 0.005               # protected band of every check (the minimum the core accepts)
TIMESTAMP = "2026-01-01T00:00:00"   # fixed STEP header time so the export is byte-reproducible


def box(x0, y0, z0, x1, y1, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0)))


def solid(shape, label):
    s = shape if isinstance(shape, bd.Solid) else bd.Solid(shape.solids()[0].wrapped)
    assert len(shape.solids()) == 1, label
    s.label = label
    return s


def build(rev):
    wall_y = SLED_HALF_W + SIDE_GAP                       # 12.3: inner faces of the side walls
    x_rear = -REAR_GAP - REAR_WALL_T                      # -2.503: back of the housing
    housing = (box(x_rear, -wall_y - WALL_T, 0.0, FRONT_X, wall_y + WALL_T, FLOOR_TOP_Z)            # floor
               + box(x_rear, -wall_y - WALL_T, FLOOR_TOP_Z, -REAR_GAP, wall_y + WALL_T, WALL_TOP_Z)  # rear wall
               + box(x_rear, -wall_y - WALL_T, FLOOR_TOP_Z, FRONT_X, -wall_y, WALL_TOP_Z)           # left wall
               + box(x_rear, wall_y, FLOOR_TOP_Z, FRONT_X, wall_y + WALL_T, WALL_TOP_Z))            # right wall
    bezel = (box(x_rear, -wall_y - WALL_T, WALL_TOP_Z, FRONT_X, wall_y + WALL_T, WALL_TOP_Z + BEZEL_T)
             - box(APERTURE_X[0], APERTURE_Y[0], WALL_TOP_Z - 1, APERTURE_X[1], APERTURE_Y[1], WALL_TOP_Z + BEZEL_T + 1))
    tip_z = WALL_TOP_Z - LATCH_BOSS_HEIGHT[rev]
    latch_boss = box(LATCH_BOSS_X[0], LATCH_BOSS_Y[0], tip_z, LATCH_BOSS_X[1], LATCH_BOSS_Y[1], WALL_TOP_Z)
    key_rail = box(KEY_RAIL_X[0], KEY_RAIL_Y[0], FLOOR_TOP_Z, KEY_RAIL_X[1], KEY_RAIL_Y[1], KEY_RAIL_TOP_Z)
    sled = (box(SLED_X[0], -SLED_HALF_W, SLED_Z[0], SLED_X[1], SLED_HALF_W, SLED_Z[1])
            - box(SLED_X[0] - 1, KEYWAY_Y[0], SLED_Z[0] - 1, SLED_X[1] + 1, KEYWAY_Y[1], KEYWAY_TOP_Z))
    sensor = box(SENSOR_X[0], SENSOR_Y[0], SLED_Z[1], SENSOR_X[1], SENSOR_Y[1], SENSOR_TOP_Z)
    window = box(SENSOR_X[0], SENSOR_Y[0], SENSOR_TOP_Z, SENSOR_X[1], SENSOR_Y[1], SENSOR_TOP_Z + WINDOW_T)
    connector = box(CONNECTOR_X[0], LANE_Y[0], SLED_Z[1], CONNECTOR_X[1], LANE_Y[1], CONNECTOR_TOP_Z)
    shield_can = box(SHIELD_CAN_X[0], LANE_Y[0], SLED_Z[1], SHIELD_CAN_X[1], LANE_Y[1], SHIELD_CAN_TOP_Z)
    kids = [solid(housing, "housing"), solid(bezel, "bezel"), solid(latch_boss, "latch_boss"),
            solid(key_rail, "key_rail"), solid(sled, "sled"), solid(sensor, "sensor"), solid(window, "window"),
            solid(connector, "connector"), solid(shield_can, "shield_can")]
    root = bd.Compound(children=kids)
    root.label = f"cartridge_rev{rev}"
    return root


GENERATOR = ("generated by examples/cartridge/make_cartridge.py (motioncheck-core example, declared test geometry): "
             "solid label checked against the generator's dimension table")


def core_input(rev, step_name, sha, *, borderline=False):
    """The motioncheck.core/1 input text for one revision (or the separate borderline input)."""
    L = ['schema = "motioncheck.core/1"', ""]
    if borderline:
        L = ["# Borderline check (kept out of the revision inputs so that revision B's headline stays a clear PASS):",
             "# the cartridge's rear face is drawn 0.503 mm from the rear wall against a 0.5 mm keep-out. That is inside",
             "# the protected band (a PASS needs >= 0.50601 mm, a FAIL needs < 0.494 mm): expected UNDECIDED, exit 3.",
             "# The rear gap is the same in revisions A and B; this input reads revision B."] + L
    else:
        L = [f"# Sensor cartridge, revision {rev} (examples/cartridge/README.md). Generated by make_cartridge.py.",
             "# Expected (sealed before the first run in tests/analytic/answers.json, section cartridge): "
             + ("keepout PASS, extract FAIL (exit 1)." if rev == "A" else "keepout PASS, extract PASS (exit 0).")] + L
    L += ["[project]", f'name = "Sensor cartridge rev {rev}{" - borderline rear gap" if borderline else ""}"',
          'units = "mm"', "", "[inputs.a]", f'file = "{step_name}"', f'sha256 = "{sha}"', ""]
    names = (["sled", "housing"] if borderline else
             ["housing", "bezel", "latch_boss", "key_rail", "sled", "sensor", "window", "connector", "shield_can"])
    for n in names:
        L += [f"[parts.{n}]", 'input = "a"', f'select = "{n}"', f'confirmed_by = "{GENERATOR}"', ""]
    if borderline:
        L += ["[ignore]"]
        for n in ("bezel", "latch_boss", "key_rail", "sensor", "window", "connector", "shield_can"):
            L.append(f'{n} = "not part of the rear-gap question (this input checks only sled to housing at the drawn '
                     'pose; the revision inputs check every part)"')
        L += ["", "[[clearance]]", 'id = "rear_gap"', 'parts = ["sled"]', 'against = ["housing"]',
              f"min_clearance_mm = {REAR_KEEPOUT_FLOOR_MM}", f"band_mm = {BAND_MM}",
              'basis = "declared test value: the cartridge must stop at least 0.5 mm short of the rear wall '
              '(over-travel keep-out); drawn 0.503 mm"', ""]
        return "\n".join(L)
    L += ["[groups.cartridge]", 'members = ["sled", "sensor", "window", "connector", "shield_can"]',
          'confirmed_by = "' + GENERATOR.replace("solid label", "membership") + '"', ""]
    L += ["[[clearance]]", 'id = "keepout"', 'parts = ["window"]', 'against = ["bezel"]',
          f"min_clearance_mm = {KEEPOUT_FLOOR_MM}", f"band_mm = {BAND_MM}",
          'basis = "declared test value: the sensor window keeps 0.5 mm from the bezel at the installed pose"', ""]
    L += ["[[move]]", 'id = "extract"', 'moving = "cartridge"', "direction = [1.0, 0.0, 0.0]",
          f"from_mm = {STROKE_MM[0]}", f"to_mm = {STROKE_MM[1]}", f"min_clearance_mm = {EXTRACT_FLOOR_MM}",
          f"band_mm = {BAND_MM}", 'obstacles = ["housing", "bezel", "latch_boss"]',
          'excluded = { key_rail = "the cartridge rides on this rail by design: its keyway roof rests on the rail top '
          '(sliding contact is outside the first cut); the rail runs inside the keyway for the whole stroke with 0.6 mm '
          'at each side, which the drawing controls, not this check" }',
          'basis = "declared test value: the whole cartridge pulled straight out along +X, 50 mm, from the installed '
          'pose until it is clear of the bay; 0.3 mm floor"', ""]
    return "\n".join(L)


def main(argv):
    out = os.path.abspath(argv[argv.index("--out") + 1]) if "--out" in argv else HERE
    os.makedirs(out, exist_ok=True)
    files = {f"cartridge_rev{r}.step": r for r in ("A", "B")}
    tomls = ["cartridge_revA.core.toml", "cartridge_revB.core.toml", "cartridge_borderline.core.toml"]
    for name in list(files) + tomls:
        if os.path.exists(os.path.join(out, name)):
            sys.exit(f"{os.path.join(out, name)} exists: rerun with --out SCRATCH_DIR (never overwrites)")
    sha = {}
    for name, rev in files.items():
        path = os.path.join(out, name)
        assert bd.export_step(build(rev), path, timestamp=TIMESTAMP), path
        sha[rev] = hashlib.sha256(open(path, "rb").read()).hexdigest()
        print(f"wrote {path}  sha256 {sha[rev]}")
    texts = {"cartridge_revA.core.toml": core_input("A", "cartridge_revA.step", sha["A"]),
             "cartridge_revB.core.toml": core_input("B", "cartridge_revB.step", sha["B"]),
             "cartridge_borderline.core.toml": core_input("B", "cartridge_revB.step", sha["B"], borderline=True)}
    for name, text in texts.items():
        with open(os.path.join(out, name), "x") as fh:
            fh.write(text)
        print(f"wrote {os.path.join(out, name)}")


if __name__ == "__main__":
    main(sys.argv)
