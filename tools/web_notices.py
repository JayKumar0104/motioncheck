"""The text of workbench/THIRD_PARTY_NOTICES.md. Used by web_build.py, which has the installed npm packages with their license files.

What is listed: the npm packages that end up in the built web client (every package of package-lock.json that is not marked `dev`), with their
full license texts; the files of others that lie in the module folders, with the place of their license; and, for information, the Python
packages that the installer downloads."""
from __future__ import annotations

import json
import re
from pathlib import Path

HEAD = """# Third-party notices of the MotionCheck Workbench

This file is written by `tools/web_build.py` of the repository. MotionCheck itself is under the MIT license (`LICENSE`); the parts below keep the
licenses of their authors.

## 1. In the built web client (`app/workbench/web/dist`)

Bundled and minified by Vite. The full texts are in section 4.

| package | version | license |
|---|---|---|
"""
FILES = """
## 2. Files of others in the module folders

| files | what | license | text |
|---|---|---|---|
| `modules/baseline/printability/web/lib/three.core.js`, `three.module.js`, `OrbitControls.js` | three.js | MIT | `modules/baseline/printability/web/lib/THREE-LICENSE` |
| `modules/baseline/printability/web/lib/inter.woff2` | Inter | OFL-1.1 | `modules/baseline/printability/web/lib/inter-LICENSE` |
| `modules/baseline/printability/web/lib/jetbrains-mono.woff2` | JetBrains Mono | OFL-1.1 | `modules/baseline/printability/web/lib/jetbrains-mono-LICENSE` |
| `modules/baseline/ecad/mcecad/kicad/sexpr.py` | the S-expression parser of Circuitique, unchanged below its header | MIT | `modules/baseline/ecad/mcecad/kicad/CIRCUITIQUE_LICENSE.txt` |
| `modules/baseline/ecad/examples/original_node/node.kicad_pcb`, `node_kicad_export.step`, `qualification/fixtures/D05_missing_model/node.kicad_pcb`, `tests/fixtures/**/*.kicad_pcb` | boards drawn for these examples with footprints of the KiCad libraries, and KiCad's export of one with its 3D models | CC-BY-SA-4.0 with the KiCad library exception, for the library parts in them | <https://www.kicad.org/libraries/license/> |

"""
PYTHON = """## 3. Python packages (not included)

`install.sh` downloads them from pypi.org. The license column repeats what each package's metadata states; it is not a legal review.

| package | version | license (as stated by the metadata) |
|---|---|---|
"""
OCP = """
`cadquery-ocp-novtk` states Apache-2.0 for the bindings and ships no license files, while its wheel carries the libraries of Open CASCADE
Technology (published by its authors under the LGPL 2.1 with an exception) and others. Whoever redistributes the wheels or a built environment
has to collect the notices of these libraries.
"""


def runtime_packages(web):
    lock = json.loads((Path(web) / "package-lock.json").read_text("utf-8"))["packages"]
    return sorted((k.split("node_modules/")[-1], v["version"], v.get("license") or "not stated", k) for k, v in lock.items()
                  if k and not v.get("dev") and not v.get("devOptional") and not v.get("optional") and not v.get("peer"))


def license_text(folder):
    for p in sorted(folder.iterdir()):
        if re.match(r"(?i)^(licen[sc]e|copying|ofl)(\.|$|-)", p.name) and p.is_file():
            return p.read_text("utf-8", "replace").strip()
    return None


def text(web, workbench):
    """`web`: a copy of the web sources with node_modules; `workbench`: the folder workbench/ of the repository."""
    out, texts = [HEAD], []
    for name, version, lic, key in runtime_packages(web):
        out.append(f"| {name} | {version} | {lic} |\n")
        t = license_text(Path(web) / key)
        if t is None:
            raise SystemExit(f"{name} ships no license file: add its text by hand")
        texts.append(f"### {name} {version}\n\n```\n{t}\n```\n")
    out += [FILES, PYTHON]
    for line in (Path(workbench).parent / "core" / "THIRD_PARTY_NOTICES.md").read_text("utf-8").splitlines():
        m = re.match(r"\| (\S+)(?: \*\*\(direct\)\*\*)? \| (\d\S*) \| (.*?) \| ", line)
        if m:
            out.append(f"| {m[1]} | {m[2]} | {m[3]} |\n")
    out += [OCP, "\n## 4. License texts of the bundled npm packages\n\n", "\n".join(texts)]
    return "".join(out)
