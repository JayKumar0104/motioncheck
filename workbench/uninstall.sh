#!/bin/sh
# Removes what install.sh made for the MotionCheck Workbench: its private Python environment and the note that names it. By default it
# only shows what it would remove. In Finder: double-click "Uninstall MotionCheck Workbench.command" beside this file. In Terminal:
#
#   sh uninstall.sh [--yes] [--prefix FOLDER]
#
# Projects, imported files, results, reports and settings are never removed; they are listed with their place. Delete them yourself in
# Finder if you no longer want them. This folder itself is not touched either.
# Exit: 0 shown or removed; 2 usage; 4 something could not be removed.
# ---- this product
PRODUCT="motioncheck-workbench"
PREFIX="${MOTIONCHECK_APP_HOME:-$HOME/.motioncheck-workbench-preview}"
MINE="python"
KEEP="projects imports runs modules recent.json read_only_folders.txt provenance.key"
AFTER="The program itself is this folder. Move it to the Trash when you no longer want it."
# ---- the same in both products from here on (tools/tests/test_install.py compares them)
set -u
here="$(cd "$(dirname "$0")" && pwd)" || exit 4
usage() { sed -n '2,/^# ----/p' "$here/$(basename "$0")" | sed -e '/^# ----/d' -e 's/^# \{0,1\}//'; }
yes=0
while [ $# -gt 0 ]; do
  case "$1" in
    --yes) yes=1; shift ;;
    --prefix) [ $# -ge 2 ] || { echo "$PRODUCT: --prefix needs a folder" >&2; exit 2; }; PREFIX="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "$PRODUCT: unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done
case "$PREFIX" in /*) ;; *) PREFIX="$(pwd)/$PREFIX" ;; esac
size() { du -sh "$1" 2>/dev/null | awk '{ print $1 }'; }
env="$PREFIX/venv" list=""
if [ -L "$env" ]; then echo "Left alone: $env (a link)"
elif [ -f "$env/.made-by-$PRODUCT" ]; then list="venv"
elif [ -e "$env" ]; then echo "Left alone: $env (not made by install.sh)"; fi
for f in $MINE; do
  [ -f "$PREFIX/$f" ] && [ ! -L "$PREFIX/$f" ] || continue
  # only when it names the environment that goes: another Python that you chose yourself stays remembered
  if [ "$list" != "" ] && grep -qF "$env/" "$PREFIX/$f"; then list="$list $f"; else echo "Left alone: $PREFIX/$f (names another Python)"; fi
done
if [ -z "$list" ]; then echo "$PRODUCT: nothing to remove in $PREFIX"; else
  echo "To remove (in $PREFIX):"
  for x in $list; do echo "  $x   $(size "$PREFIX/$x")"; done
fi
kept=""
for k in $KEEP; do [ -e "$PREFIX/$k" ] && kept="$kept
  $PREFIX/$k   $(size "$PREFIX/$k")"; done
[ -z "$kept" ] || echo "Kept, because it is your work:$kept"
[ -n "$list" ] || { echo "$AFTER"; exit 0; }
if [ $yes = 0 ]; then
  if [ -t 0 ]; then
    printf 'Type yes to remove the first list; anything else removes nothing: '
    read -r answer
    [ "$answer" = yes ] && yes=1
  else echo "Nothing was removed. To remove the first list: sh \"$here/$(basename "$0")\" --yes"; fi
fi
[ $yes = 1 ] || { echo "Nothing was removed."; exit 0; }
bad=0
for x in $list; do rm -rf "${PREFIX:?}/$x" || bad=1; done
rmdir "$PREFIX" 2>/dev/null
[ $bad = 0 ] && echo "Removed." || { echo "$PRODUCT: not everything could be removed (see above)" >&2; exit 4; }
echo "$AFTER"
