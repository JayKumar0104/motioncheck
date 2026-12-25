#!/bin/sh
# Double-click in Finder: runs uninstall.sh beside this file and keeps the window open. Options: sh uninstall.sh --help
here="$(cd "$(dirname "$0")" && pwd)" || exit 4
sh "$here/uninstall.sh" "$@"
code=$?
if [ -t 0 ]; then printf '%s' "Press Return to close."; read -r _; fi
exit $code
