#!/bin/sh
# Cold-install gate for a motioncheck-core release zip (POSIX sh). Not part of the unit tests.
#
#   MC_BASE_PYTHON=/path/to/cpython3.13 [MC_WRONG_PYTHON=...] [MC_ALT_PYTHON=...] \
#     sh tests/install/cold_install.sh ZIP WORKDIR
#
# WORKDIR must not exist; every path the gate creates inside it contains spaces. Three clean runs:
#   run A  extract the zip; a NEW venv from MC_BASE_PYTHON (--without-scm-ignore-files when available); an EMPTY HOME,
#          an EMPTY pip cache inside WORKDIR, PYTHONPATH/PYTHONHOME unset, PYTHONNOUSERSITE=1, no pip config;
#          `pip install --require-hashes --only-binary=:all: -r requirements-lock.txt` from MC_INDEX_URL only
#          (default https://pypi.org/simple); then, from a neutral cwd outside the extraction: version, selftest
#          (native artifacts == mccore/RUNTIME_PIN.json, checked by mccore and independently), quickstart check +
#          replay (loaded native modules are pinned artifacts), the cartridge example when present, the core unit
#          tests, and the negative cases with their documented exit status (wrong Python 5, other OCP provider 5,
#          missing locked dependency 5 (numpy and anytree), tampered file 5,
#          extra file 5 (a Finder .DS_Store is tolerated), malformed input 2, existing --json 2).
#   run B  a second clean extraction into a new path, a new venv, a new empty cache, install, version, selftest and
#          the examples.
#   run C  a third clean extraction: the README Quick Start block (<!-- quickstart:begin/end -->) executed verbatim
#          under a new empty HOME (cwd = the extracted folder); each command's exit is compared with the documented
#          one ("exit N" in its trailing comment, else 0). MC_SKIP_RUN_C=1 skips it.
# Every step is one row in WORKDIR/logs/steps.tsv: n, step, expected exit, exit, seconds, verdict, command. Verdicts:
# ok, ENGINEERING-FAIL, NETWORK-FAIL (download failure, recorded separately), SKIPPED (a prerequisite failed),
# recorded (no documented expectation: a cartridge input whose header comments state no "exit N"), INFO-DIFFERS
# (an informational probe differs from the ideal; reported, not counted as a gate failure).
# Exit: 0 every step ok; 3 only network failures (gate UNTESTED); 1 any engineering failure; 2 usage.
# Optional: MC_MISSING_DEP (default numpy; must be a package mccore's runtime qualification checks),
# MC_PROBE_DEP (default anytree; a locked import-time dependency of build123d outside the three directly checked
# packages: also refused with 5, "locked dependency NAME==VER is not installed"), MC_SKIP_UNITTEST=1,
# MC_SKIP_RUN_B=1, MC_SKIP_RUN_C=1, MC_KEEP=1 (keep the auxiliary venvs and each run's venv and cache; by default they
# are removed once their steps are recorded, to bound disk use).
set -u

usage() { sed -n "2,31p" "$0" >&2; exit 2; }
[ $# -eq 2 ] || usage
ZIP=$1
WORK=$2
[ -f "$ZIP" ] || { echo "cold_install: no zip at $ZIP" >&2; exit 2; }
[ -n "${MC_BASE_PYTHON:-}" ] && [ -x "$MC_BASE_PYTHON" ] || { echo "cold_install: set MC_BASE_PYTHON" >&2; exit 2; }
[ -e "$WORK" ] && { echo "cold_install: $WORK exists; use a new WORKDIR" >&2; exit 2; }
case "$ZIP" in /*) ;; *) ZIP="$(pwd)/$ZIP" ;; esac
case "$WORK" in /*) ;; *) WORK="$(pwd)/$WORK" ;; esac
INDEX=${MC_INDEX_URL:-https://pypi.org/simple}
MISSING=${MC_MISSING_DEP:-numpy}
PROBE=${MC_PROBE_DEP:-anytree}
mkdir -p "$WORK/logs" || exit 2
LOGS="$WORK/logs"
TSV="$LOGS/steps.tsv"
printf 'n\tstep\texpected\texit\tseconds\tverdict\tcommand\n' > "$TSV"
N=0
FAILS=0
NETFAILS=0

now() { /usr/bin/perl -MTime::HiRes=time -e 'printf "%.3f", time' 2>/dev/null || date +%s; }
q() { case "$1" in *[!A-Za-z0-9_./=:,+-]*|'') printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")" ;; *) printf '%s' "$1" ;; esac; }
qall() { s=""; for a in "$@"; do s="$s $(q "$a")"; done; printf '%s' "${s# }"; }

# step NAME EXPECTED KIND CMD...   (KIND: net = may fail by download, eng = engineering, info = probe only)
step() {
  name=$1; want=$2; kind=$3; shift 3
  N=$((N + 1))
  log="$LOGS/$(printf '%02d' "$N")-$name.log"
  cmd=$(qall "$@" | tr '\n\t' '  ')
  t0=$(now)
  "$@" > "$log" 2>&1
  rc=$?
  t1=$(now)
  secs=$(awk -v a="$t0" -v b="$t1" 'BEGIN { printf "%.2f", b - a }')
  if [ "$want" = any ]; then
    verdict=recorded
  elif [ "$rc" = "$want" ]; then
    verdict=ok
  elif [ "$kind" = info ]; then
    verdict=INFO-DIFFERS
  elif [ "$kind" = net ] && grep -Eq 'NewConnectionError|ConnectTimeout|ReadTimeout|Max retries exceeded|Temporary failure in name resolution|nodename nor servname|Network is unreachable|Connection (reset|refused|aborted)|SSLError|ProxyError|HTTP error 5[0-9][0-9]|IncompleteRead' "$log"; then
    verdict=NETWORK-FAIL; NETFAILS=$((NETFAILS + 1))
  else
    verdict=ENGINEERING-FAIL; FAILS=$((FAILS + 1))
  fi
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$N" "$name" "$want" "$rc" "$secs" "$verdict" "$cmd" >> "$TSV"
  printf '%-3s %-34s want %-3s got %-3s %7ss  %s\n' "$N" "$name" "$want" "$rc" "$secs" "$verdict"
  [ "$verdict" = ok ]
}
skip() {
  N=$((N + 1))
  printf '%s\t%s\t%s\t-\t-\tSKIPPED\t(prerequisite failed: %s)\n' "$N" "$1" "$2" "$3" >> "$TSV"
  printf '%-3s %-34s SKIPPED (%s)\n' "$N" "$1" "$3"
}

# clean environment: nothing inherited but what is listed (PYTHONPATH/PYTHONHOME unset, no pip config, no user site)
cleanenv() {  # cleanenv HOME TMP CACHE CMD...
  h=$1; t=$2; c=$3; shift 3
  env -i PATH=/usr/bin:/bin HOME="$h" TMPDIR="$t" PIP_CACHE_DIR="$c" PIP_CONFIG_FILE=/dev/null \
    PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_INPUT=1 PYTHONNOUSERSITE=1 LANG=en_US.UTF-8 "$@"
}

# python snippets (run with -I by the venv interpreter; arguments only, no source tree on sys.path)
PY_NATIVE='import hashlib, json, sys, importlib.metadata as md
from pathlib import Path
pin = json.loads(Path(sys.argv[1]).read_text())["native"]
bad, n = [], 0
for dist, files in pin.items():
    d = md.distribution(dist)
    got = {Path(f).name: hashlib.sha256(Path(d.locate_file(f)).read_bytes()).hexdigest()
           for f in d.files if str(f).endswith((".so", ".dylib"))}
    n += len(files)
    bad += [f"{dist}:{k}" for k in files if got.get(k) != files[k]] + [f"{dist}:+{k}" for k in set(got) - set(files)]
print(f"installed native artifacts equal to RUNTIME_PIN: {n - len(bad)}/{n}; mismatches: {bad[:5]}")
sys.exit(1 if bad else 0)'
PY_SET='import re, sys, importlib.metadata as md
from pathlib import Path
want = {}
for line in Path(sys.argv[1]).read_text().replace("\\\n", " ").splitlines():
    line = line.split("#", 1)[0].strip()
    if line:
        n, v = line.split()[0].split("==")
        want[re.sub(r"[-_.]+", "-", n).lower()] = v
skip = set(sys.argv[2:])
have = {re.sub(r"[-_.]+", "-", d.metadata["Name"]).lower(): d.version for d in md.distributions()}
have.pop("pip", None)
want = {k: v for k, v in want.items() if k not in skip}
diff = sorted(set(want.items()) ^ set(have.items()))
print(f"installed {len(have)} distributions (pip excluded); lock {len(want)}; differences: {diff[:8]}")
sys.exit(1 if diff else 0)'
PY_LOADED='import json, sys
from pathlib import Path
r = json.loads(Path(sys.argv[1]).read_text())["runtime"]
pinned = set(r["native_pinned"].values())
loaded = {k: v for k, v in r["native_loaded"].items() if k.split(".")[0] in ("OCP", "numpy")}
bad = [k for k, v in loaded.items() if v["sha256"] not in pinned or not v["sha256"]]
print(f"loaded OCP/numpy native modules: {len(loaded)}, all pinned artifacts: {not bad and bool(loaded)}; bad {bad[:5]}")
sys.exit(1 if bad or not loaded else 0)'
PY_MANIFEST='import hashlib, json, sys
from pathlib import Path
d = Path(sys.argv[1]); m = json.loads((d / "MANIFEST.json").read_text())
bad = [r for r, h in m["files"].items() if not (d / r).is_file() or hashlib.sha256((d / r).read_bytes()).hexdigest() != h]
have = {p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file() and "__pycache__" not in p.parts}
extra = sorted(have - set(m["files"]) - {"MANIFEST.json"})
bid, nf = m["build_id"], len(m["files"])
print(f"build {bid}: {nf} files, changed/missing {bad[:5]}, extra {extra[:5]}")
sys.exit(1 if bad or extra else 0)'
PY_PATH='import sys; bad = [p for p in sys.path if p and not p.startswith((sys.prefix, sys.base_prefix))]
print("sys.path outside the venv and its base interpreter:", bad); sys.exit(1 if bad else 0)'

# one clean run: extract, venv, install (sets DIST, VPY, H, T, C, NEUTRAL, OUT for the caller)
cold_run() {  # cold_run TAG "run dir name"
  tag=$1; R="$WORK/$2"
  mkdir -p "$R/extract here" "$R/home (empty)" "$R/tmp dir" "$R/pip cache (empty)" "$R/neutral cwd" "$R/out files"
  H="$R/home (empty)"; T="$R/tmp dir"; C="$R/pip cache (empty)"; NEUTRAL="$R/neutral cwd"; OUT="$R/out files"
  VENV="$R/venv $tag"; VPY="$VENV/bin/python"
  step "$tag-extract" 0 eng /usr/bin/unzip -q "$ZIP" -d "$R/extract here" || return 1
  top=$(ls "$R/extract here")
  DIST="$R/extract here/$top"
  step "$tag-single-top-folder-exec-bit" 0 eng sh -c '[ "$(ls "$1" | wc -l | tr -d " ")" = 1 ] && [ -x "$2/bin/mccore" ]' \
    sh "$R/extract here" "$DIST" || return 1
  vflag=""
  "$MC_BASE_PYTHON" -I -m venv --help 2>/dev/null | grep -q without-scm-ignore-files && vflag=--without-scm-ignore-files
  step "$tag-venv-create" 0 eng cleanenv "$H" "$T" "$C" "$MC_BASE_PYTHON" -I -m venv $vflag "$VENV" || return 1
  step "$tag-cache-and-home-empty" 0 eng sh -c '[ -z "$(ls -A "$1")" ] && [ -z "$(ls -A "$2")" ]' sh "$C" "$H"
  step "$tag-pip-install-require-hashes" 0 net cleanenv "$H" "$T" "$C" "$VPY" -I -m pip install --require-hashes \
    --only-binary=:all: --index-url "$INDEX" -r "$DIST/requirements-lock.txt" || return 1
  step "$tag-pip-check" 0 eng cleanenv "$H" "$T" "$C" "$VPY" -I -m pip check
  step "$tag-installed-set-equals-lock" 0 eng cleanenv "$H" "$T" "$C" "$VPY" -I -c "$PY_SET" "$DIST/requirements-lock.txt"
  step "$tag-no-checkout-reference" 0 eng sh -c 'cd "$1" && env -i PATH=/usr/bin:/bin HOME="$2" "$3" -I -c "$4" && \
    ! env -i PATH=/usr/bin:/bin HOME="$2" "$3" -I -c "import mccore" 2>/dev/null' sh "$NEUTRAL" "$H" "$VPY" "$PY_PATH"
  return 0
}

disk() { echo "disk: $(du -sk "$WORK" | cut -f1) KiB in WORKDIR ($1)" >> "$LOGS/environment.txt"; }

mc() {  # mc PYTHON ARGS...  : bin/mccore from the neutral cwd in a clean environment
  p=$1; shift
  (cd "$NEUTRAL" && cleanenv "$H" "$T" "$C" env MCCORE_PYTHON="$p" "$DIST/bin/mccore" "$@")
}

examples() {  # examples TAG
  tag=$1
  bid=$(sed -n 's/^ "build_id": "\([0-9a-f]*\)",*$/\1/p' "$DIST/MANIFEST.json")
  step "$tag-version" 0 eng mc "$VPY" version
  step "$tag-version-names-build-$bid" 0 eng grep -q "build $bid" "$LOGS/$(printf '%02d' "$N")-$tag-version.log"
  step "$tag-selftest" 0 eng mc "$VPY" selftest
  npin=$("$VPY" -I -c 'import json,sys; print(sum(len(v) for v in json.load(open(sys.argv[1]))["native"].values()))' \
    "$DIST/mccore/RUNTIME_PIN.json")
  step "$tag-selftest-reports-$npin-pinned" 0 eng grep -q "native artifacts pinned: $npin;" \
    "$LOGS/$(printf '%02d' "$N")-$tag-selftest.log"
  step "$tag-native-equal-RUNTIME_PIN" 0 eng cleanenv "$H" "$T" "$C" "$VPY" -I -c "$PY_NATIVE" \
    "$DIST/mccore/RUNTIME_PIN.json"
  step "$tag-quickstart-check-FAIL" 1 eng mc "$VPY" check "$DIST/examples/quickstart/quickstart.core.toml" \
    --json "$OUT/quickstart.json" --quiet
  if [ -f "$OUT/quickstart.json" ]; then
    step "$tag-loaded-native-pinned" 0 eng cleanenv "$H" "$T" "$C" "$VPY" -I -c "$PY_LOADED" "$OUT/quickstart.json"
    step "$tag-quickstart-replay" 0 eng mc "$VPY" replay "$OUT/quickstart.json"
  else
    skip "$tag-quickstart-replay" 0 "no quickstart.json"
  fi
  if [ -d "$DIST/examples/cartridge" ]; then
    for f in "$DIST"/examples/cartridge/*.core.toml; do
      [ -f "$f" ] || continue
      b=$(basename "$f" .core.toml)
      want=$(sed -n '/^#/s/.*[( ]exit:\{0,1\} *\([0-9]\).*/\1/p' "$f" | head -1)
      step "$tag-cartridge-$b-check" "${want:-any}" eng mc "$VPY" check "$f" --json "$OUT/cartridge-$b.json" --quiet
      if [ -f "$OUT/cartridge-$b.json" ]; then
        step "$tag-cartridge-$b-replay" 0 eng mc "$VPY" replay "$OUT/cartridge-$b.json"
      fi
    done
  fi
}

T_START=$(now)
ZSHA=$(shasum -a 256 "$ZIP" | cut -d' ' -f1)
{
  echo "zip: $ZIP"
  echo "zip sha256: $ZSHA"
  echo "zip bytes: $(wc -c < "$ZIP" | tr -d ' ')"
  echo "base python: $MC_BASE_PYTHON ($("$MC_BASE_PYTHON" -I -c 'import platform,sys; print(platform.python_implementation(), platform.python_version(), platform.machine())'))"
  echo "index: $INDEX"
  echo "host: $(uname -s) $(uname -r) $(uname -m)"
  echo "started: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$LOGS/environment.txt"
cat "$LOGS/environment.txt"

# ---------------- run A ----------------
if cold_run A "run A (first extraction)"; then
  examples A
  if [ "${MC_SKIP_UNITTEST:-0}" != 1 ]; then
    wp=${MC_WRONG_PYTHON:-}
    step A-unittest-core 0 eng sh -c 'cd "$1" && shift && "$@"' sh "$NEUTRAL" env -i PATH=/usr/bin:/bin HOME="$H" \
      TMPDIR="$T" PYTHONNOUSERSITE=1 LANG=en_US.UTF-8 MCCORE_PYTHON="$VPY" MCCORE_WRONG_PYTHON="$wp" \
      "$VPY" -m unittest discover -s "$DIST/tests"
  fi
  # ---- negative cases (documented exit status) ----
  if [ -n "${MC_WRONG_PYTHON:-}" ]; then
    step A-neg-wrong-python-version 5 eng mc "$MC_WRONG_PYTHON" version
    step A-neg-wrong-python-check 5 eng mc "$MC_WRONG_PYTHON" check "$DIST/examples/quickstart/quickstart.core.toml"
  else
    skip A-neg-wrong-python 5 "MC_WRONG_PYTHON not set"
  fi
  if [ -n "${MC_ALT_PYTHON:-}" ]; then
    step A-neg-other-ocp-provider-version 5 eng mc "$MC_ALT_PYTHON" version
    step A-neg-other-ocp-provider-check 5 eng mc "$MC_ALT_PYTHON" check "$DIST/examples/quickstart/quickstart.core.toml"
  else
    skip A-neg-other-ocp-provider 5 "MC_ALT_PYTHON not set"
  fi
  # missing locked dependency: a second venv with the lock minus one package the runtime qualification checks
  MV="$WORK/run A (first extraction)/venv without $MISSING"
  awk -v n="$MISSING" '{ if (tolower($0) ~ "^" tolower(n) "==") { drop=1; next }
       if (drop && $0 ~ /^[ \t]+--hash/) next; drop=0; print }' "$DIST/requirements-lock.txt" > "$OUT/lock-without-$MISSING.txt"
  step A-missing-dep-venv-create 0 eng cleanenv "$H" "$T" "$C" "$MC_BASE_PYTHON" -I -m venv "$MV" &&
  step "A-missing-dep-install-without-$MISSING" 0 net cleanenv "$H" "$T" "$C" "$MV/bin/python" -I -m pip install \
    --require-hashes --only-binary=:all: --no-deps --index-url "$INDEX" -r "$OUT/lock-without-$MISSING.txt" &&
  step "A-missing-dep-$MISSING-absent" 0 eng cleanenv "$H" "$T" "$C" "$MV/bin/python" -I -c "$PY_SET" \
    "$DIST/requirements-lock.txt" "$MISSING" &&
  { step "A-neg-missing-$MISSING-version" 5 eng mc "$MV/bin/python" version
    step "A-neg-missing-$MISSING-selftest" 5 eng mc "$MV/bin/python" selftest
    step "A-neg-missing-$MISSING-check" 5 eng mc "$MV/bin/python" check "$DIST/examples/quickstart/quickstart.core.toml"
    step "A-neg-missing-$MISSING-message" 0 eng grep -q "locked dependency $MISSING==.* is not installed" \
      "$LOGS/$(printf '%02d' "$N")-A-neg-missing-$MISSING-check.log"; }
  disk "after the missing-dependency venv"
  [ "${MC_KEEP:-0}" = 1 ] || rm -rf "$MV"
  # a locked dependency outside the three directly checked packages (import-time dependency of build123d): also 5
  PV="$WORK/run A (first extraction)/venv without $PROBE"
  awk -v n="$PROBE" '{ if (tolower($0) ~ "^" tolower(n) "==") { drop=1; next }
       if (drop && $0 ~ /^[ \t]+--hash/) next; drop=0; print }' "$DIST/requirements-lock.txt" > "$OUT/lock-without-$PROBE.txt"
  step A-probe-venv-create 0 eng cleanenv "$H" "$T" "$C" "$MC_BASE_PYTHON" -I -m venv "$PV" &&
  step "A-probe-install-without-$PROBE" 0 net cleanenv "$H" "$T" "$C" "$PV/bin/python" -I -m pip install \
    --require-hashes --only-binary=:all: --no-deps --index-url "$INDEX" -r "$OUT/lock-without-$PROBE.txt" &&
  { step "A-neg-missing-$PROBE-selftest" 5 eng mc "$PV/bin/python" selftest
    step "A-neg-missing-$PROBE-check" 5 eng mc "$PV/bin/python" check \
      "$DIST/examples/quickstart/quickstart.core.toml" --quiet
    step "A-neg-missing-$PROBE-message" 0 eng grep -q "locked dependency $PROBE==.* is not installed" \
      "$LOGS/$(printf '%02d' "$N")-A-neg-missing-$PROBE-check.log"; }
  [ "${MC_KEEP:-0}" = 1 ] || rm -rf "$PV"
  # tampered shipped file, then restored byte-exact
  victim="$DIST/mccore/policy.py"
  cp "$victim" "$OUT/policy.py.orig"
  printf '\n# tampered by the install gate\n' >> "$victim"
  step A-neg-tampered-file-version 5 eng mc "$VPY" version
  step A-neg-tampered-file-check 5 eng mc "$VPY" check "$DIST/examples/quickstart/quickstart.core.toml"
  cat "$OUT/policy.py.orig" > "$victim"
  # extra file, then removed
  printf 'print("extra")\n' > "$DIST/mccore/extra_module.py"
  step A-neg-extra-file-version 5 eng mc "$VPY" version
  rm -f "$DIST/mccore/extra_module.py"
  printf 'notes\n' > "$DIST/NOTES.txt"
  step A-neg-extra-top-file-selftest 5 eng mc "$VPY" selftest
  rm -f "$DIST/NOTES.txt"
  # a Finder .DS_Store is metadata, not an extra file (lead disposition, Phase 15): accepted, then removed
  printf 'x' > "$DIST/examples/.DS_Store"
  step A-finder-ds-store-tolerated 0 eng mc "$VPY" version
  rm -f "$DIST/examples/.DS_Store"
  step A-manifest-intact-after-restore 0 eng cleanenv "$H" "$T" "$C" "$VPY" -I -c "$PY_MANIFEST" "$DIST"
  # malformed schema input
  printf 'schema = "motioncheck.core/1"\n[project]\nname = 3\nunits = "inch"\nbogus = true\n' > "$OUT/malformed.core.toml"
  step A-neg-malformed-schema 2 eng mc "$VPY" check "$OUT/malformed.core.toml"
  printf 'schema = "motioncheck.core/1"\n[[[ not toml\n' > "$OUT/broken.core.toml"
  step A-neg-malformed-toml 2 eng mc "$VPY" check "$OUT/broken.core.toml"
  # destination conflict: --json to an existing file; refused before evaluation, file untouched
  printf 'keep me\n' > "$OUT/exists.json"
  step A-neg-destination-conflict-check 2 eng mc "$VPY" check "$DIST/examples/quickstart/quickstart.core.toml" \
    --json "$OUT/exists.json"
  if [ -f "$OUT/quickstart.json" ]; then
    step A-neg-destination-conflict-replay 2 eng mc "$VPY" replay "$OUT/quickstart.json" --json "$OUT/exists.json"
  fi
  step A-destination-untouched 0 eng sh -c '[ "$(cat "$1")" = "keep me" ]' sh "$OUT/exists.json"
  step A-manifest-intact-at-end 0 eng cleanenv "$H" "$T" "$C" "$VPY" -I -c "$PY_MANIFEST" "$DIST"
else
  skip A-examples-and-negatives - "run A install failed"
fi

disk "end of run A"
# run A's venv and cache are not reused by run B; remove them to bound disk use (MC_KEEP=1 keeps them)
[ "${MC_KEEP:-0}" = 1 ] || rm -rf "$WORK/run A (first extraction)/venv A" "$WORK/run A (first extraction)/pip cache (empty)"
# ---------------- run B: a second clean extraction, venv, cache and install ----------------
if [ "${MC_SKIP_RUN_B:-0}" != 1 ]; then
  if cold_run B "run B (second extraction)"; then
    examples B
    step B-manifest-intact-at-end 0 eng cleanenv "$H" "$T" "$C" "$VPY" -I -c "$PY_MANIFEST" "$DIST"
  else
    skip B-examples - "run B install failed"
  fi
fi

disk "end of run B"
[ "${MC_KEEP:-0}" = 1 ] || rm -rf "$WORK/run B (second extraction)/venv B" "$WORK/run B (second extraction)/pip cache (empty)"

# ---------------- run C: the README Quick Start, extracted and executed verbatim ----------------
# The fenced sh block between <!-- quickstart:begin --> and <!-- quickstart:end --> in the extracted README.md is run
# as written (one shell, cwd = the extracted folder) under a new empty HOME, an empty pip cache and a PATH whose
# python3.13 / python3 / python run MC_BASE_PYTHON. After each logical command its exit status is recorded; the
# documented status is the "exit N" in the command's trailing comment, else 0. Rows: WORKDIR/logs/readme_commands.tsv.
readme_gen() {  # readme_gen README SCRIPT_OUT COMMANDS_TSV_OUT
  awk -v cmds="$3" '
    /<!-- quickstart:begin -->/ { inb = 1; next }
    /<!-- quickstart:end -->/ { inb = 0; next }
    !inb { next }
    /^[ \t]*```/ { next }
    {
      line = (cont != "") ? cont "\n" $0 : $0
      if ($0 ~ /\\$/) { cont = line; next }
      cont = ""
      t = line; sub(/^[ \t]+/, "", t)
      if (t == "" || t ~ /^#/) next
      n++; want = 0
      i = index(line, " #")
      if (i > 0) { c = substr(line, i); if (match(c, /exit [0-9]/)) want = substr(c, RSTART + 5, 1) }
      print line
      printf "rc=$?; printf \"README-CMD\\t%d\\t%s\\t%%s\\n\" \"$rc\"\n", n, want
      one = line; gsub(/\n/, " ", one); gsub(/\t/, " ", one)
      printf "%d\t%s\t%s\n", n, want, one > cmds
    }
    END { if (inb) print "# quickstart:end marker missing" > "/dev/stderr" }' "$1" > "$2"
}
if [ "${MC_SKIP_RUN_C:-0}" != 1 ]; then
  R="$WORK/run C (README quick start)"
  mkdir -p "$R/extract here" "$R/home (empty)" "$R/tmp dir" "$R/pip cache (empty)" "$R/path bin" "$R/out files"
  H="$R/home (empty)"; T="$R/tmp dir"; C="$R/pip cache (empty)"
  for n in python3.13 python3 python; do
    printf '#!/bin/sh\nexec "%s" "$@"\n' "$MC_BASE_PYTHON" > "$R/path bin/$n"
    chmod 755 "$R/path bin/$n"
  done
  if step C-extract 0 eng /usr/bin/unzip -q "$ZIP" -d "$R/extract here"; then
    DIST="$R/extract here/$(ls "$R/extract here")"
    readme_gen "$DIST/README.md" "$R/out files/readme_quickstart.sh" "$LOGS/readme_commands_src.tsv"
    cp "$R/out files/readme_quickstart.sh" "$LOGS/readme_quickstart_as_run.sh"
    if step C-readme-quickstart-block-found 0 eng sh -c '[ -s "$1" ] && grep -q "mccore" "$1"' sh \
        "$LOGS/readme_commands_src.tsv"; then
      step C-cache-and-home-empty 0 eng sh -c '[ -z "$(ls -A "$1")" ] && [ -z "$(ls -A "$2")" ]' sh "$C" "$H"
      step C-readme-quickstart-verbatim 0 net sh -c 'cd "$1" && exec env -i PATH="$2:/usr/bin:/bin" HOME="$3" \
        TMPDIR="$4" PIP_CACHE_DIR="$5" PIP_CONFIG_FILE=/dev/null PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_INPUT=1 \
        PYTHONNOUSERSITE=1 LANG=en_US.UTF-8 sh "$6"' sh "$DIST" "$R/path bin" "$H" "$T" "$C" \
        "$R/out files/readme_quickstart.sh"
      rlog="$LOGS/$(printf '%02d' "$N")-C-readme-quickstart-verbatim.log"
      printf 'n\tdocumented_exit\texit\tverdict\tcommand\n' > "$LOGS/readme_commands.tsv"
      awk -F'\t' 'NR == FNR { cmd[$1] = $3; next }
        $1 == "README-CMD" { v = ($3 == $4) ? "ok" : "FAILS-AS-DOCUMENTED"; printf "%s\t%s\t%s\t%s\t%s\n", $2, $3, $4, v, cmd[$2] }' \
        "$LOGS/readme_commands_src.tsv" "$rlog" >> "$LOGS/readme_commands.tsv"
      step C-readme-every-command-as-documented 0 eng awk -F'\t' 'NR > 1 { n++; if ($4 != "ok") bad++ }
        END { printf "%d README commands run, %d not as documented\n", n, bad; exit (n > 0 && bad == 0) ? 0 : 1 }' \
        "$LOGS/readme_commands.tsv"
      step C-readme-ran-all-commands 0 eng sh -c '[ "$(awk "NR>1" "$1" | wc -l)" -eq "$(wc -l < "$2")" ]' sh \
        "$LOGS/readme_commands.tsv" "$LOGS/readme_commands_src.tsv"
      step C-manifest-intact-at-end 0 eng env -i PATH=/usr/bin:/bin "$MC_BASE_PYTHON" -I -c "$PY_MANIFEST" "$DIST"
      disk "end of run C"
      [ "${MC_KEEP:-0}" = 1 ] || rm -rf "$H" "$C"
    fi
  fi
fi
T_END=$(now)
total=$(awk -v a="$T_START" -v b="$T_END" 'BEGIN { printf "%.1f", b - a }')
ok=$(awk -F'\t' 'NR > 1 && $6 == "ok"' "$TSV" | wc -l | tr -d ' ')
sk=$(awk -F'\t' 'NR > 1 && $6 == "SKIPPED"' "$TSV" | wc -l | tr -d ' ')
{
  echo "finished: $(date -u +%Y-%m-%dT%H:%M:%SZ) after ${total}s"
  echo "steps: $N; ok $ok; engineering failures $FAILS; network failures $NETFAILS; skipped $sk"
} >> "$LOGS/environment.txt"
tail -2 "$LOGS/environment.txt"
if [ "$FAILS" -gt 0 ]; then exit 1; fi
if [ "$NETFAILS" -gt 0 ]; then echo "cold install gate: UNTESTED (download failures only)"; exit 3; fi
[ "$sk" -gt 0 ] && exit 1
exit 0
