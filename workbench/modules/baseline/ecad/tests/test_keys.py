"""A key that nothing reads must not pass unseen: `min_mmm = 0.3` left the requirement at 0 mm, and a part 0.01 mm beside a wall passed. The known keys stand in one place (project.KEYS); here they are held
against what the readers read, both ways, against the documentation, and against every project file in the repository."""
import ast
import os
import re
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcecad import project  # noqa: E402
from mcecad.errors import SetupError  # noqa: E402
from mcecad.interop import interchange  # noqa: E402
from tests.test_amounts import N, context, part, solid  # noqa: E402
from tests.test_astra import J, access, box, edge, plate, walls  # noqa: E402
from mcecad.checks import consistency, static  # noqa: E402

# Which table a variable of a function holds: {file: {(function, expression): table}}.
CHECKS = {"cc.get('%s', {})" % n: "checks." + n for n in ("components", "available_height", "underside")}
READERS = {
    "run.py": {("_register", "cfg"): "registration", ("prepare", "bcfg"): "board", ("prepare", "a"): "adjust", ("prepare", "p.checks()"): "checks", ("prepare", "p.data.get('inputs', {})"): "inputs", ("_run", "m"): "mate", ("_run", "u"): "checks.underside", ("_run", "sa"): "checks.screw_access",
               ("_run", "p.data"): "", ("_run", "cc"): "checks", **{("_run", k): v for k, v in CHECKS.items()}},
    "registration.py": {("register_board_solid", "cfg"): "registration", ("register_holes", "cfg"): "registration", ("register_points", "p"): "registration.pairs",
                        ("register_explicit", "spec"): "registration.transform"},
    "geometry.py": {("_envelope_shapes", "e"): "components.*.envelope", ("_component", "d"): "components.*", ("_placement", "p"): "components.*.placement"},
    "checks/static.py": {("board_interference", "cfg"): "checks.board_interference", ("perimeter", "cfg"): "checks.perimeter", ("component_clearance", "cfg"): "checks.components",
                         ("available_height", "cfg"): "checks.available_height", ("keepouts", "cfg"): "checks.keepouts", ("keepouts", "kd"): "checks.keepouts.regions", ("keepouts", "c"): "checks.keepouts.regions.circle"},
    "checks/mounting.py": {("_axes_near_holes", "cfg"): "checks.mounting", ("mounting", "cfg"): "checks.mounting", ("support", "cfg"): "checks.support", ("screw_access", "cfg"): "checks.screw_access"},
    "checks/motion.py": {("connector", "c"): "connector", ("connector", "prof"): "connector.profile", ("connector", "plug"): "connector.plug", ("_plug", "c"): "connector", ("_plug", "p"): "connector.plug",
                         ("_plug_sweep", "c"): "connector", ("install", "cfg"): "checks.install"},
    "checks/consistency.py": {("mates", "m"): "mate", ("mates", "bref"): "mate.board_ref", ("mates", "mref"): "mate.module_ref", ("mcad_board", "cfg"): "checks.mcad_board"},
    "project.py": {("load_project", "data"): "", ("load_project", "inp"): "inputs", ("load_project", "data.get('project', {})"): "project", ("load_project", "st"): "states.*", ("load_project", "d"): "components.*",
                   ("load_project", "c"): "connector", ("load_project", "a"): "adjust", ("load_project", "m"): "mate", ("checks", "self.data"): "", ("tolerances", "self.data"): "", ("component_declarations", "p.data"): ""},
}


def reads():
    """{table: {key}} that the source reads: x.get("k"), x["k"], "k" in x, of the variables above; and the variables that were never met."""
    out, met = {}, set()
    for file, where in READERS.items():
        for fn in ast.walk(ast.parse((ROOT / "mcecad" / file).read_text())):
            if not isinstance(fn, ast.FunctionDef):
                continue
            for n in ast.walk(fn):
                got = None
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and n.args and isinstance(n.args[0], ast.Constant):
                    got = n.func.value, n.args[0].value
                elif isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant) and isinstance(n.ctx, ast.Load):
                    got = n.value, n.slice.value
                elif isinstance(n, ast.Compare) and isinstance(n.left, ast.Constant) and isinstance(n.ops[0], (ast.In, ast.NotIn)):
                    got = n.comparators[0], n.left.value
                if got and isinstance(got[1], str) and (fn.name, ast.unparse(got[0])) in where:
                    met.add((file, fn.name, ast.unparse(got[0])))
                    out.setdefault(where[fn.name, ast.unparse(got[0])], set()).add(got[1])
    return out, {(f, *k) for f, w in READERS.items() for k in w} - met


def load(text, folder=None):
    with tempfile.TemporaryDirectory() as d:
        p = Path(folder or d) / "p.toml"
        p.write_text(text if "[inputs]" in text else '[inputs]\nboard = "a.kicad_pcb"\nenclosure = "a.step"\n' + text)
        return project.load_project(str(p))


class Agree(unittest.TestCase):
    def test_the_list_and_the_readers(self):
        got, lost = reads()
        self.assertEqual(lost, set(), "a reader has moved: correct READERS")
        for same in ("checks.lid", "checks.underside"):                                             # (component_clearance reads all three)
            got[same] = got.get(same, set()) | got["checks.components"] - {"allow_contact"}
        got["registration.expect"] = got["registration.transform"]
        # read in a loop or handed on: the names stand in the source, not as keys of a variable
        run, static_, base = ((ROOT / "mcecad" / f).read_text() for f in ("run.py", "checks/static.py", "checks/base.py"))
        self.assertIn('("board", "board_parts", "modules", "fasteners", "ignore", "enclosure")', run)
        got["roles"] = {"board", "board_parts", "modules", "fasteners", "ignore", "enclosure"}
        self.assertIn('cc.get("components", {}).get("allow_contact", [])', run)
        got["checks.components"].add("allow_contact")
        got["tolerances"] = {k for k in project.KEYS["tolerances"] if any(f'"{k[:-3]}"' in t or f'"{k}"' in t for t in (base, static_, (ROOT / "mcecad/checks/mounting.py").read_text()))}
        got["checks"] |= set(re.findall(r'(?:want|timed)\("(\w+)"', run)) - {"module_mate"}
        got[""] |= {"registration", "roles", "adjust", "connector", "mate", "board"} & set(re.findall(r'p\.data(?:\.get\(|\[)"(\w+)"', run))
        wrong = {}
        for table, keys in project.KEYS.items():
            free = project.INFORMATIVE | {"_multi", "code"} | ({"kind"} if table == "connector" else set())      # (_multi: run.py's own; code: of a problem of the registration)
            if (got.get(table, set()) ^ set(keys)) - free:
                wrong[table] = {"read, not listed": got.get(table, set()) - keys - free, "listed, not read": keys - got.get(table, set()) - free}
        self.assertEqual(wrong, {})

    def test_the_documentation(self):
        """The table "All keys" of PROJECT_FORMAT.md is the list, and its example is a file that loads."""
        text = (ROOT / "docs/PROJECT_FORMAT.md").read_text()
        rows = {m[1]: set(re.findall(r"`(\w+)`", m[2])) for m in re.finditer(r"^\| `([^`]*)` \| (.*) \|$", text[text.index("## All keys"):], re.M)}
        self.assertEqual(rows, {k or "(top level)": set(v) for k, v in project.KEYS.items()})
        for k in project.INFORMATIVE:
            self.assertIn(f"`{k}`", text)
        example = text.split("```toml")[1].split("```")[0]
        used = set(re.findall(r"^(\w+) =|[{;,] *(\w+) =", example, re.M))
        known = set().union(*project.KEYS.values(), project.INFORMATIVE)
        self.assertEqual({a or b for a, b in used} - known - {"KICAD10_3DMODEL_DIR"}, set())

    def test_every_file_in_the_repository(self):
        n = 0
        for p in ROOT.rglob("*.toml"):
            text = p.read_text()
            if "[inputs]" in text:
                project.load_project(str(p))
                n += 1
        self.assertGreaterEqual(n, 3)

    def test_a_draft_that_the_program_writes(self):
        doc = {"requirements": [{"kind": "not_populated", "ref": "R4", "source": "s"}, {"kind": "keepout", "name": "k", "polygon": [[0, 0], [1, 0], [1, 1]], "max_height_mm": 3, "source": "s"},
                                {"kind": "external_access", "ref": "J1", "axis": "-x", "profile": {"kind": "rect", "width_mm": 9.0, "height_mm": 3.0, "center_height_mm": 1.6}, "source": "s"}]}
        load(interchange.to_project(doc, "a.kicad_pcb", "a.step"))


class Refused(unittest.TestCase):
    def test_every_table(self):
        """In every table a key with a letter too many is refused, with the table and the key that is meant."""
        for table, keys in project.KEYS.items():
            for key in sorted(keys):
                if f"{table}.{key}" in project.KEYS or not table:
                    continue
                wrong = key + key[-1]
                data = {wrong: 1}
                for step in reversed(table.split(".")):
                    path = table[:table.rindex(step) + len(step)]
                    data = {"X1" if step == "*" else step: [data] if path in project.LISTS_OF_TABLES else data}
                with self.assertRaises(SetupError, msg=(table, wrong)) as e:
                    project._known(data, "", "")
                self.assertIn(repr(wrong), str(e.exception))
                self.assertIn(table.split(".")[0], str(e.exception))
                self.assertIn("do you mean", str(e.exception))

    def test_the_words(self):
        for text, said in (("[checks.components]\nmin_mmm = 0.3", "unknown key 'min_mmm' in [checks.components]: do you mean 'min_mm'?"),
                           ('[[connector]]\nref = "J1"\nminMm = 0.3', "unknown key 'minMm' in [[connector]] J1: do you mean 'min_mm'?"),
                           ('[[connector]]\nref = "J1"\nplug = {kind = "rect", min_m = 0.3}', "unknown key 'min_m' in [[connector]] J1 plug: do you mean 'min_mm'?"),
                           ("[checks.component]\nmin_mm = 0.3", "unknown table 'component' in [checks]: do you mean 'components'?"),
                           ("[tolerance]\nenclosure_profile_mm = 0.1", "unknown table 'tolerance' at the top level of the project file: do you mean 'tolerances'?"),
                           ("[checks.lid]\nxyzzy = 1", "unknown key 'xyzzy' in [checks.lid]; known there: min_mm, parts, state"),
                           ('[states.service]\nabsnt = ["lid"]', "unknown key 'absnt' in [states.service]: do you mean 'absent'?"),
                           ("[components.U1]\nheigth_mm = 3", "unknown key 'heigth_mm' in [components.U1]: do you mean 'height_mm'?")):
            with self.assertRaises(SetupError) as e:
                load(text + "\n")
            self.assertEqual((str(e.exception), e.exception.code), (said, "unknown_key"))

    def test_shapes_choices_and_states(self):
        for text in ('[connector]\nref = "J1"', "[checks]\ncomponents = 3", '[checks.keepouts]\nregions = [{side = "botom", polygon = [[0, 0], [1, 0], [1, 1]]}]', '[checks.screw_access]\nentry = "Bottom"',
                     '[checks.components]\nmin_mm = 0.2\nstate = "servce"\n[states.service]\nabsent = []', '[checks.screw_access]\nstates = ["open"]', '[[mate]]\nboard = "J5"'):
            with self.assertRaises(SetupError, msg=text):
                load(text + "\n")

    def test_notes_stay_allowed(self):
        load('[checks.components]\nmin_mm = 0.2\n' + "".join(f'{k} = "x"\n' for k in sorted(project.INFORMATIVE)) + '[[connector]]\nref = "J1"\nkind = "usb_c"\nnote = "x"\n[components.notes]\nno_body = true\n')


class NoMinimum(unittest.TestCase):
    """0.01 mm beside a wall. Nothing asks for more than 0: that is a PASS, and the finding says why."""

    def codes(self, f):
        return [r["code"] for r in f.reasons]

    def test_it_is_said(self):
        ctx = context(walls({"wall": (2.01, -1, 0, 4, 3, 5)}), {"J1": part(box(J))}, tol={})
        for cfg, told in (({}, True), ({"min_mm": 0.0}, False), ({"min_mm": .2}, False)):
            r = static.component_clearance(ctx, cfg, static.component_pairs(ctx, 3.))
            self.assertEqual("no_minimum" in self.codes(r.findings[0]), told, cfg)
            self.assertEqual(r.requirement["basis"], "not declared (default)" if told else "declared")
        self.assertEqual(r.verdict, "FAIL")
        f = static.component_clearance(ctx, {}, static.component_pairs(ctx, 3.)).findings[0]
        self.assertEqual((f.verdict, f.reasons[-1]["message"]), ("PASS", "no min_mm is declared, so the requirement is 0 mm: what passes only does not overlap"))

    def test_the_others(self):
        ctx = context(walls({"lip": (10.5, 0, 0, 12, 10, 2)}), tol={}, board=plate())
        self.assertTrue(all("no_minimum" in self.codes(f) for f in static.perimeter(ctx, {}).findings))
        self.assertNotIn("no_minimum", self.codes(edge({"lip": (10.5, 0, 0, 12, 10, 2)})))
        self.assertNotIn("no_minimum", self.codes(access({"stop": (10, 1.5, 3, 11, 2, 5)}, (4, -1, 3, 9, 1, 5))))

    def test_a_mate_without_limits(self):
        fp = N(x=0., y=0., rot=0., side="top", pads=[N(x=-1., y=0.), N(x=1., y=0.)])
        m = solid("mod", box((-2, -1, 1, 2, 1, 5)))
        ctx = context([m], board=N(thickness=1.6, footprints={"J5": fp}))
        ctx.asm.select_all = lambda names: ([m], [])
        f, = consistency.mates(ctx, [{"board": "J5", "module": ["mod"]}]).findings
        self.assertIn("no_minimum", self.codes(f))


if __name__ == "__main__":
    unittest.main()
