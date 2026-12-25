# Removing MotionCheck

```sh
sh workbench/uninstall.sh              # shows what would be removed and what is kept; removes nothing
sh workbench/uninstall.sh --yes        # removes the first list
sh core/uninstall.sh [--yes]
```

Or double-click **Uninstall MotionCheck Workbench.command** and answer `yes`.

| removed | never removed |
|---|---|
| `~/.motioncheck-workbench-preview/venv` and the note `python` that names it | `projects/` (working copies and your projects there), `imports/`, `runs/`, `modules/`, reports |
| `~/.motioncheck-core/venv` and `env.sh` | `recent.json`, `read_only_folders.txt`, `provenance.key` |
| | an environment that the installer did not make, and a remembered Python that you chose yourself |
| | anything outside these two folders |

`provenance.key` is what lets the Workbench recognise the results of its own runs. Without it they are shown as recorded, not as current.

Afterwards move the program folder to the Trash. To delete your work as well, look into `~/.motioncheck-workbench-preview` in Finder (Go > Go to
Folder) and decide there; no script does that. If you installed with `--prefix` or `MOTIONCHECK_APP_HOME`, give the same folder to
`uninstall.sh --prefix`.
