"""A page that is made to be mailed names no folder of the computer it was written on (Phase 19, second cold user: "the full local folder path is in the hidden header of
the file"). For the Workbench's export (server/report.py) and for the pages of the command line (report, --archive, compare --html, pair --html): a file inside the
project's folder is named by its way from there, any other by its name alone. JSON results and signed records stay as they are: they belong to this computer.
Standard library only: the Workbench's server reads this file by its text, as it does enough.py."""
from __future__ import annotations

import html
import os
import re
import shlex


# What follows a folder in a page. A path ends at its file: "liste.pdf" of "<folder>/liste.pdf; page 3, and/or 3/4". A folder may be called "Meyer, Huber & Co (alt)", so a comma
# ends a path only where no such file follows. " + /" begins the next one of "/a/b.step + /c/d.step".
_FILE = (r"\.(?:step|stp|iges|igs|stl|brep|json|toml|html?|pdf|txt|md|csv|xlsx?|docx?|pptx?|png|jpe?g|svg|dxf|dwg|zip|log|py|lock|sha256|sldprt|sldasm|ipt|iam|prt|asm|f3d|kicad_pcb)"
         r"(?![\w/]|\.\w)")
_ON = rf"(?:/(?:(?:&(?:amp|#x27);|(?! \+ /)[^<>\"'\n;|&])*?{_FILE}|(?:&(?:amp|#x27);|(?! \+ /)[^<>\"'\n;,|)&])*))"
_ROOTS = "Users|home|root|private|Volumes|tmp|var|opt|mnt|media|srv"
# messages of the checker and the Workbench that end with a path: all of it is one, whatever its folders are called
_ENDS = r"(?:(?:not found|no such [A-Za-z ]+|does not exist|not a file|must be an absolute path): |cannot read [A-Za-z ]*file (?:&#x27;)?)"
_ALL = r"/(?:(?!&quot;)[^<>\"\n])*"


def _e(x):
    return html.escape(str(x), quote=True)


def rel(p, base):
    """How a page names a file: inside the project's folder by its way from there, else by its name alone. A page is made to be mailed: it names no folder of the computer
    that it was written on (Phase 19, second cold user)."""
    try:
        way = os.path.relpath(p, base) if base not in ("", os.sep) else os.pardir
    except ValueError:
        way = os.pardir
    return way if way.split(os.sep, 1)[0] != os.pardir else os.path.basename(str(p).rstrip(os.sep))


def paths_in(x):
    """Every absolute path that a result or a claim holds as a value of its own; and each one of "/a/b.step + /c/d.step", which is how the loader names an assembly of several files."""
    if isinstance(x, dict):
        return [p for v in x.values() for p in paths_in(v)]
    if isinstance(x, (list, tuple)):
        return [p for v in x for p in paths_in(v)]
    return [p for p in re.split(r" \+ (?=/)", x) if os.path.isabs(p)] if isinstance(x, str) and len(x) < 4096 and "\n" not in x and os.path.isabs(x) else []


def _folders(p):
    """The folder of a path and those above it, without the topmost ("/Users", "/Volumes"), which tell nothing."""
    out = []
    while (up := os.path.dirname(p.rstrip(os.sep))) != p and up.count(os.sep) > 1:
        out.append(up)
        p = up
    return out


def _last(m):
    return m[0].rstrip("/").rsplit("/", 1)[-1]


def private(text, paths, base, resolve=os.path.realpath):
    """The text of a page without the folders of this computer: every known path as `rel` names it, and whatever is left of a home folder or of the project's own folder (in a message
    of the checker, or in a reason that a user typed) by its last name; so is any other path that begins as one of a computer does. `resolve`: where a path leads. The Workbench's
    export answers that from its snapshot, because nothing is read between that and the publication."""
    known = sorted({p for p in paths if isinstance(p, str) and os.path.isabs(p) and len(p) > 1}, key=len, reverse=True)
    forms = sorted({f for p in known for f in (p, resolve(p))}, key=len, reverse=True)
    for form in forms:
        text = text.replace(_e(form), _e(rel(form, base)))
    text = re.sub(rf"({_ENDS})({_ALL}?{_FILE}|{_ALL})", lambda m: m[1] + m[2].rstrip("/").rsplit("/", 1)[-1], text)
    # the folders of these files are known as well, and theirs: a reason may name another file there ("see <folder>/notes.pdf, page 3"), or the folder itself
    above = {f for p in forms for f in _folders(p)}
    for folder in sorted(above, key=len, reverse=True):
        text = re.sub(re.escape(_e(folder)) + _ON, _last, text)
        text = re.sub(re.escape(_e(folder)) + r"(?![\w-])(?![^<>\"'\n;,|)]*/)", "the folder", text)
    inside = {rel(p, base) for p in known}
    for p in known:                                          # and as a reason names it: "Downloads/tray.step" (ownership._label); but "cad/tray.step" of the project keeps its name
        label = f"{os.path.basename(os.path.dirname(p))}/{os.path.basename(p)}"
        if not re.search(_FILE + "$", label, re.I):          # a program is no file that a page speaks of: "bin/motioncheck project check ..." has to run when it is copied
            continue
        if not any(n == label or n.endswith("/" + label) for n in inside):
            text = text.replace(_e(label), _e(rel(p, base)))
    home = os.path.expanduser("~")
    for folder in {home, resolve(home), base, resolve(base)}:
        if len(folder) > 1:
            text = re.sub(re.escape(_e(folder)) + _ON + "?", lambda m: _last(m) if m[0].rstrip("/") != _e(folder) else "the folder", text)
    user = re.escape(_e(os.path.basename(home)))
    if len(user) > 1:
        text = re.sub(rf"/(?:Users|home)/{user}{_ON}?", lambda m: _last(m) if m[0].count("/") > 2 else "the home folder", re.sub(rf"(?<![\w/]){user}/(?=[^\s<>/]+\.\w)", "", text))
    return re.sub(rf"(?<![\w<.])/(?:{_ROOTS}){_ON}", _last, re.sub(rf"(?<![\w/.])\.\.{_ON}", _last, text))


def page(text, *holders, base=None):
    """The same for a page that was made from these results: every path that they hold. `base`: the folder of their project."""
    if base is None:
        files = [(x.get("project") or {}).get("file") for x in holders if isinstance(x, dict) and isinstance(x.get("project"), dict)]
        base = next((os.path.dirname(f) for f in files if isinstance(f, str) and os.path.isabs(f)), "")
    # (a file that is named otherwise than the result holds it is no longer that field of the result: words.html)
    return re.sub(r'<span data-mc-field="[^"]*\bfile" data-mc-value="[^"]*">', "<span>", private(text, [p for x in holders for p in paths_in(x)], base or os.sep))


_PIN = re.compile(r"`motioncheck project pin (?!PROJECT\.toml`|['\"])([^`]+)`")


def runs(text):
    """A text in which the checker prints a command with a path, as it can be typed: the path in quotes (review of rc4, W4: it broke at the first space of a folder)."""
    return _PIN.sub(lambda m: f"`motioncheck project pin {shlex.quote(m[1])}`", text) if isinstance(text, str) else text
