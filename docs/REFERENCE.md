# Commands, files and API: where to look

| what | where |
|---|---|
| `bin/mccore`: commands, exit codes, decision rule | [core/README.md](../core/README.md) |
| input `motioncheck.core/1`, result and replay records | [core/docs/DATA_MODEL.md](../core/docs/DATA_MODEL.md) |
| how the core fits together | [core/docs/ARCHITECTURE.md](../core/docs/ARCHITECTURE.md) |
| `bin/motioncheck`: projects, rules, exit codes | [workbench/app/README.md](../workbench/app/README.md); `bin/motioncheck --help` |
| project files | written by the Workbench; `workbench/app/examples/**/*.toml` are commented examples |
| the Workbench, screen by screen | [workbench/app/docs/WORKBENCH.md](../workbench/app/docs/WORKBENCH.md) |
| AutoScan, ECAD, Printability | `workbench/modules/baseline/*/README.md` and `docs/` |

## Environment variables

| variable | used by | meaning |
|---|---|---|
| `MOTIONCHECK_PYTHON` | Workbench, checker, modules | the Python to run; wins over the remembered one |
| `MOTIONCHECK_APP_HOME` | Workbench, installer | its own folder; default `~/.motioncheck-workbench-preview` |
| `MC_READONLY_ROOTS` | Workbench | further folders that are never written into, separated by `:` |
| `MCCORE_PYTHON` | core | the Python to run; there is no default |

## The Workbench's HTTP interface

The server is made for its own web client. It listens on 127.0.0.1, wants the token of the current start in the header `X-MC-Token`, and refuses
other `Host` names. The routes and their records are not a stable interface; they are in `workbench/app/workbench/server/app.py` and
`workbench/app/workbench/web/src/contract.ts`. For scripts use the two command lines.
