# Security

The Workbench is a program for one person on one Mac. Its server listens on 127.0.0.1, wants a token that is made at each start, refuses other host
names, and sends nothing to the network. It opens STEP files with the Open CASCADE kernel, a large native library: a file made to harm can crash it
or worse. **Open only files that you trust**, and do not make the port reachable for others.

The hashes in `MANIFEST.json` and the signed run records show accidental and careless changes. They do not protect against someone who can write to your
files.

Only the newest state of the repository is maintained; it is experimental.

**Reporting.** Use *Security > Report a vulnerability* on the repository's page if it is there, otherwise open an issue that says only that you found
something, without details. Please do not attach private designs. There is no promised time for an answer.
