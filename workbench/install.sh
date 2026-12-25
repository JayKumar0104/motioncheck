#!/bin/sh
# Installs the Python environment of the MotionCheck Workbench. Nothing else on this Mac is changed.
# In Finder: double-click "Install MotionCheck Workbench.command" beside this file. In Terminal:
#
#   sh install.sh [--check] [--python PATH] [--prefix FOLDER] [--wheels FOLDER]
#
#   --check          only look whether this Mac and its Python are suitable; create nothing
#   --python PATH    the CPython 3.13 to make the environment with (else the usual places are searched)
#   --prefix FOLDER  the Workbench's own folder (default: MOTIONCHECK_APP_HOME, else ~/.motioncheck-workbench-preview)
#   --wheels FOLDER  install from a folder of downloaded wheels, without a network (the hashes are checked all the same)
#
# It makes FOLDER/venv, a private environment, from app/requirements-lock.txt: exact versions, every download checked against its
# SHA-256, from pypi.org only (about 220 MB to download, 0.8 GB on disk), and remembers it for the launcher (FOLDER/python). It can be
# run again at any time: a complete environment is kept, an incomplete one is made anew. It only ever replaces an environment that it
# made itself, and never touches projects, imports or results.
# Exit: 0 installed; 2 usage; 3 this Mac or its Python is not suitable; 4 the installation failed (what was there before is still there).
# ---- this product
PRODUCT="motioncheck-workbench"
PREFIX="${MOTIONCHECK_APP_HOME:-$HOME/.motioncheck-workbench-preview}"
LOCK="app/requirements-lock.txt"
UNINSTALL="uninstall.sh"
finish() {   # what is left to do once the environment is ready; $1 = its python
  before="$(head -n 1 "$PREFIX/python" 2>/dev/null)"
  [ -z "$before" ] || [ "$before" = "$1" ] || echo "The launcher used $before until now; that Python itself is unchanged."
  printf '%s\n' "$1" > "$PREFIX/python" || return 1
  echo
  echo "Installed. Start: double-click \"MotionCheck Workbench.command\" in"
  echo "  $here"
}
# ---- the same in both products from here on (tools/tests/test_install.py compares them)
set -u
here="$(cd "$(dirname "$0")" && pwd)" || exit 4
usage() { sed -n '2,/^# ----/p' "$here/$(basename "$0")" | sed -e '/^# ----/d' -e 's/^# \{0,1\}//'; }
say() { echo "$PRODUCT: $*"; }
fail() { code=$1; shift; echo "$PRODUCT: $*" >&2; exit "$code"; }
ask="" check=0 wheels=""
while [ $# -gt 0 ]; do
  case "$1" in
    --check) check=1; shift ;;
    --python) [ $# -ge 2 ] || fail 2 "--python needs a path"; ask="$2"; shift 2 ;;
    --prefix) [ $# -ge 2 ] || fail 2 "--prefix needs a folder"; PREFIX="$2"; shift 2 ;;
    --wheels) [ $# -ge 2 ] || fail 2 "--wheels needs a folder"; wheels="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "$PRODUCT: unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done
case "$PREFIX" in /*) ;; *) PREFIX="$(pwd)/$PREFIX" ;; esac
[ -f "$here/$LOCK" ] || fail 4 "$LOCK is missing beside this script: unpack the whole folder again"
unset PYTHONPATH PYTHONHOME PYTHONSTARTUP PIP_TARGET PIP_PREFIX PIP_USER PIP_REQUIREMENT PIP_CONSTRAINT PIP_EXTRA_INDEX_URL PIP_INDEX_URL PIP_FIND_LINKS
export PYTHONNOUSERSITE=1 PIP_CONFIG_FILE=/dev/null PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_INPUT=1

# 1. the Mac
system="$(uname -s)" machine="$(uname -m)"
[ "$(sysctl -n sysctl.proc_translated 2>/dev/null || echo 0)" = 1 ] && machine="arm64 under Rosetta"
[ "$system" = Darwin ] || fail 3 "this is $system. Only macOS on Apple silicon is supported: the geometry kernel is tested there and nowhere else."
[ "$machine" = arm64 ] || fail 3 "this Terminal runs as $machine. Only Apple silicon (arm64) without Rosetta is supported."

# 2. its Python
judge() {   # prints nothing when $1 is a CPython 3.13 for arm64 with venv and ensurepip, else what it is
  "$1" -I -c 'import importlib.util as u, platform as p, sys
why = [] if sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 13) else [p.python_implementation() + " " + p.python_version()]
why += [] if p.machine() == "arm64" else ["built for " + p.machine()]
why += ["without " + m for m in ("venv", "ensurepip") if u.find_spec(m) is None]
why += ["a pre-release"] if sys.version_info.releaselevel != "final" else []
print(", ".join(why))' 2>/dev/null || echo "not a Python that starts"
}
python=""
if [ -n "$ask" ]; then
  [ -x "$ask" ] && [ ! -d "$ask" ] || fail 3 "--python: $ask is not a program"
  why="$(judge "$ask")"; [ -z "$why" ] || fail 3 "--python: $ask is $why. CPython 3.13 for Apple silicon is needed (https://www.python.org/downloads/macos/)."
  python="$(cd "$(dirname "$ask")" && pwd)/$(basename "$ask")"
else
  seen=""
  for p in "$(command -v python3.13 2>/dev/null)" /Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13 /opt/homebrew/bin/python3.13 \
           /usr/local/bin/python3.13 "$(command -v python3 2>/dev/null)"; do
    [ -n "$p" ] && [ -x "$p" ] || continue
    why="$(judge "$p")"
    [ -z "$why" ] && { python="$p"; break; }
    seen="$seen
  $p is $why"
  done
  [ -n "$python" ] || fail 3 "no CPython 3.13 for Apple silicon was found.$seen
Install Python 3.13 from https://www.python.org/downloads/macos/ (or: brew install python@3.13), then run this again.
If you have one in another place: --python /path/to/python3.13"
fi
say "this Mac: $system $machine; Python: $python ($("$python" -I -c 'import platform; print(platform.python_version())'))"

# 3. the environment
env="$PREFIX/venv" mark="$PREFIX/venv/.made-by-$PRODUCT"
whole() {   # is the environment in $1 exactly the locked set, and does it load?
  [ -x "$1/bin/python" ] && "$1/bin/python" -I -B -c 'import importlib.metadata as md, re, sys
norm = lambda n: re.sub(r"[-_.]+", "-", n).lower()
want = {}
for line in open(sys.argv[1], encoding="utf-8").read().replace("\\\n", " ").splitlines():
    line = line.split("#", 1)[0].strip()
    if line:
        n, v = line.split()[0].split("==")
        want[norm(n)] = v
have = {norm(d.metadata["Name"]): d.version for d in md.distributions()}
bad = [f"{n} {have.get(n, "missing")} instead of {v}" for n, v in want.items() if have.get(n) != v]
bad += [f"{n} is not in the lock" for n in have if n not in want and n not in ("pip", "setuptools", "wheel")]
if bad:
    sys.exit("differs from the lock: " + "; ".join(bad[:5]))
import build123d, OCP' "$here/$LOCK"
}
if [ -e "$env" ] && [ ! -f "$mark" ]; then
  fail 4 "$env exists and was not made by this installer: it is left alone. Move it away, or choose another folder with --prefix."
fi
if [ "$check" = 1 ]; then
  if [ -e "$env" ]; then why="$(whole "$env" 2>&1)" && say "$env is complete" || say "$env is not complete ($why): run the installer without --check"
  else say "suitable; nothing is installed yet in $PREFIX"; fi
  exit 0
fi
if [ -e "$env" ] && whole "$env" > /dev/null 2>&1; then
  say "$env is complete: kept as it is"
else
  mkdir -p "$PREFIX" || fail 4 "$PREFIX cannot be made"
  free="$(df -Pk "$PREFIX" | awk 'NR == 2 { print int($4 / 1024) }')"
  [ "${free:-0}" -ge 1500 ] || fail 4 "only $free MB are free on the disk of $PREFIX; 1500 MB are needed"
  old=""
  back() { rm -rf "$env"; [ -z "$old" ] || mv "$old" "$env"; }
  if [ -e "$env" ]; then say "$env is not complete: it is made anew"; old="$PREFIX/venv.before"; rm -rf "$old"; mv "$env" "$old" || fail 4 "$env cannot be moved"; fi
  trap 'back; echo; fail 4 "stopped; nothing was changed"' INT TERM HUP
  say "making $env"
  "$python" -I -m venv "$env" && : > "$mark" || { back; fail 4 "the environment could not be made"; }
  say "installing the packages of $LOCK (a few minutes)"
  if [ -n "$wheels" ]; then set -- --no-index --find-links "$wheels"; else set -- --index-url https://pypi.org/simple; fi
  if ! "$env/bin/python" -I -m pip install --require-hashes --only-binary=:all: --no-cache-dir "$@" -r "$here/$LOCK"; then
    back; fail 4 "the packages could not be installed (see above). Without a network: --wheels. Nothing was changed."
  fi
  why="$(whole "$env" 2>&1)" || { back; fail 4 "the new environment does not work: $why. Nothing was changed."; }
  trap - INT TERM HUP
  [ -z "$old" ] || rm -rf "$old"
fi
finish "$env/bin/python" || fail 4 "the environment is ready, but the last step failed (see above)"
say "to remove it: sh \"$here/$UNINSTALL\""
