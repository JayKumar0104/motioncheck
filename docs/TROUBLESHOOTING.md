# Troubleshooting

## Installing

| message | meaning | what to do |
|---|---|---|
| `no CPython 3.13 for Apple silicon was found` | the list below it says what each Python is | install 3.13 from python.org or `brew install python@3.13`, or give `--python PATH` |
| `this Terminal runs as arm64 under Rosetta` | Terminal is set to run Intel programs | Finder > Terminal > Get Info > clear *Open using Rosetta* |
| `THESE PACKAGES DO NOT MATCH THE HASHES` | a downloaded file is not the tested one | do not work around it; try another network |
| `Max retries exceeded`, timeouts | pypi.org was not reached | try again; without a network use `--wheels FOLDER` |
| `was not made by this installer: it is left alone` | there is a folder `venv` of another origin | move it away, or use `--prefix` |
| macOS refuses to open a `.command` file | it was downloaded | right-click it, *Open*, once |
| `Permission denied` | the unpacking program dropped the file modes | `chmod +x workbench/*.command workbench/*.sh workbench/app/bin/*` |

## Starting the Workbench

| what you see | what to do |
|---|---|
| `no Python chosen yet`, exit 3 | run the installer, or start once with `--python PATH` |
| `cannot import build123d and OCP` | that Python lacks the packages: `sh workbench/install.sh` repairs its own environment |
| the first start takes half a minute | normal: the geometry kernel is loaded for the first time |
| the browser did not open | open the address that the window prints |
| `VIEWER-ONLY` | checks cannot run on this host; the line gives the reason. `app/tools/host_check.py` tests a Mac step by step |
| *This browser shows no 3D view* | the browser has no WebGL 2; use another one, or switch graphics acceleration on. Checks, findings, the gap plot and reports work without it |
| *The 3D view stopped* | the browser took the graphics away: *Start the 3D view again*. Nothing of the project is lost |
| *The Workbench server is not answering* | the server stopped: start it again; the page comes back by itself. Until then every result reads *as recorded* and nothing counts as proven |
| `READ-ONLY FOLDERS, please correct` | a line of `read_only_folders.txt` names no absolute folder (workbench/app/docs/WORKBENCH.md, "Read-only folders") |
| `Cannot save: ...` | the folder is read-only: open a working copy, or save elsewhere |

## Results

| what you see | meaning |
|---|---|
| *as recorded*, not *current* | the result was not written by this Workbench for these files, or one of them has changed: run the check again |
| INCONCLUSIVE / UNDECIDED | nothing is proven either way; the reason and a next step are beside it. It is not a PASS |
| `near_threshold` | the clearance lies within the band around your limit: decide in CAD, not by changing the limit |
| a part is missing or ambiguous | the export renamed or doubled it: `workbench/app/docs/EXPORT_INSTRUCTIONS.md` |
| a run ends as ERROR and names a file | the file changed while the check ran: run it again |

## The core

Exit 5 means that the runtime or the folder is not the tested one; the message names what. Every message: `core/docs/INSTALL.md`.
Exit 2 means refused input; nothing was evaluated.

## Reporting

A bug report needs the version, the message and, if geometry matters, a small synthetic STEP file. Never attach confidential designs:
[CONTRIBUTING.md](../CONTRIBUTING.md).
