# Windows Compatibility Audit

Windows support is deferred. The current template KVP declares `Meta.OS=Linux`, selects `/usr/bin/python3`, launches `ArcaneMPServer`, relies on ELF validation, `LD_LIBRARY_PATH`, Unix mode bits, `geteuid`, `/proc` process detection, `fcntl` locking and POSIX atomic rename behavior. AMP's Generic Module supports platform-specific executables and arguments, but that alone does not make this helper or its recovery process Windows-safe.

ArcaneMP publishes Windows `server/` files in the full release ZIP, but the current helper intentionally imports only the Linux `server-linux/` tree and reports wrong platform content as unsupported. It never executes Windows files. No Windows AMP instance or CI runner has validated process signals, console input, shutdown behavior, file lock races, replacement semantics, ACLs, database backup client discovery, symlink/junction handling, framework download, or rollback.

Safe path to a separate Windows template:

1. Create a platform-specific KVP using official AMP Generic Module Windows executable/argument fields and a Windows-capable supported Python runtime (or a separately tested native helper).
2. Split the helper's platform operations behind explicit interfaces for locks, process detection, graceful shutdown, atomic swaps, permissions and database utilities; retain strict Linux behavior.
3. Add PE/AMD64 validation and select only the `server/` subtree from a complete official archive on Windows. Reject Linux ELF files. Keep runtime files together and preserve full staged rollback.
4. Replace `LD_LIBRARY_PATH`, `/proc`, Unix ownership/chmod, `geteuid`, `fcntl` and `mysqldump` assumptions with documented Windows equivalents; do not run as Administrator.
5. Add Windows CI for archive/path/rollback tests and run on a real Windows AMP installation before any compatibility claim.

Until all five are done and tested, use the Linux x86-64 template only. Python unit tests on Linux are not evidence of Windows compatibility.

