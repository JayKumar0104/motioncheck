"""Write the recorded checker results of this folder again: synthetic projects of the checker's own tests, run by the checker beside this file.

    bin/py workbench/tests/fixtures/results/make_results.py NEW_FOLDER

They give the tests of the evidence reader (test_evidence.py) every kind of result, requirement and operation; the shipped examples give
the rest. The folder a result was recorded in is replaced by the neutral one below; nothing else is changed. The results of the slide
(jam, repaired, side_omitted, tilted, jam_to_repaired, jam.replay) were recorded with an earlier build of the same checker version and are kept as they are.
"""
import os
import shutil
import subprocess
import sys

NEUTRAL = "/opt/motioncheck/fixtures"
APP = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
CLEARANCE = """
[[procedure.operation]]
id = "gate_stays_clear"
state = "closed"
kind = "clearance"
parts = "g"
against = "*"
min_clearance_mm = 0.25
"""


def main(out):
    out = os.path.realpath(out)
    os.makedirs(out)
    os.chdir(out)
    sys.path[:0] = [APP, os.path.join(APP, "tests"), os.path.join(APP, "tests", "usb_fixtures")]
    from make_usb_case import make_case
    import test_procedure6 as P
    import test_project as TP
    logger = os.path.join(APP, "examples", "phase13", "field_logger")
    for f in ("field_logger_revA.step", "field_logger.toml"):
        shutil.copy(os.path.join(logger, f), f)
    make_case(out)
    pcb = os.path.join(APP, "tests", "fixtures", "pcbfit")
    for f in ("nominal.step", "shifted.step", "shifted.toml"):
        shutil.copy(os.path.join(pcb, f), f)
    for f in ("near_contact.step", "near_contact__a.toml"):
        shutil.copy(os.path.join(APP, "tests", "fixtures", "near_contact", f), f)
    with open("usb_board.toml", "w") as fh:
        fh.write(TP.BASE.format(pcb="nominal.step", rec_wall_min=0.5))
    P.setUpModule()                                  # the cubes of the procedure tests: lift, then slide from where the lift ended
    shutil.copy(os.path.join(P._DIR, "l_shape.step"), "l_shape.step")
    body = P.removal('["lift", "slide"]', P.move("lift", "closed", "m", [0, 0, 1], 0.0, 2.0)
                     + P.move("slide", "closed", "m", [-1, 0, 0], 0.0, 6.0, "origin_mm = [0, 0, 2]") + CLEARANCE)
    with open("l_shape.toml", "w") as fh:
        fh.write(P.HEAD.format(name="lift, then slide", step="l_shape.step", parts='b = { input = "a", select = "blocker" }\n') + body)
    mc = os.path.join(APP, "bin", "motioncheck")
    for argv, name, code in ((["project", "check", "field_logger.toml"], "field_logger", 1), (["project", "check", "usb_board.toml"], "usb_board", 0),
                             (["project", "check", "l_shape.toml"], "l_shape", 0), (["check", "near_contact__a.toml", "--quiet"], "rule_check", 3),
                             (["holes", "check", "shifted.toml", "--quiet"], "holes_check", 1)):
        r = subprocess.run([mc, *argv, "--out", name + ".json"], capture_output=True, text=True)
        if r.returncode != code:
            sys.exit(f"{name}: exit {r.returncode} instead of {code}\n{r.stdout}{r.stderr}")
        with open(name + ".json") as fh:
            text = fh.read()
        with open(name + ".json", "w") as fh:
            fh.write(text.replace(out, NEUTRAL))
        print(f"{name}: exit {code}")


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.path.exists(sys.argv[1]):
        sys.exit(__doc__)
    main(sys.argv[1])
