# Reproducible builds

Both products are zip files made from this tree by scripts that use only the Python standard library.

```sh
python3 tools/build_all.py ../build        # builds everything twice, compares, writes core.zip, workbench.zip, SHA256SUMS, BUILD.txt
```

| the same | when |
|---|---|
| build id (first 16 digits of the SHA-256 over the list of all files and their SHA-256) | the same tree, on any system |
| bytes of the zip | the same tree and the same zlib in the Python that builds; its version is printed |

What makes them the same: an explicit choice of files, sorted members, one fixed time stamp, fixed modes (755 for programs, 644 for the rest), no
folder entries, nothing of the machine in any file. The core's release also builds itself: `build_all.py` unpacks the zip, runs the builder
inside, and compares.

To verify a zip that you received: unpack it, compare `MANIFEST.json` with the tree (`files` holds the SHA-256 of every file), or build the same
commit and compare the build id with `python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["build_id"])' MANIFEST.json`.

## The web client

`workbench/app/workbench/web/dist` is committed so that nobody needs Node to use the Workbench. It is a build product:

```sh
python3 tools/web_build.py --check         # Node 22 or newer
```

installs the packages of `package-lock.json` (exact versions with integrity hashes) twice, builds twice, and compares the two builds and the
committed one. Verified with Node 24.19 on macOS arm64; whether another system gives the same bytes was not tried.

## What is not covered

The Python packages come from pypi.org as wheels with fixed SHA-256; they are not built from source here. The recorded results of the examples
contain times and run numbers and are not reproducible byte for byte; their numbers are (`tools/make_example_results.py`). The STEP files of the
examples are written by the `make_*.py` beside them, with fixed time stamps.
