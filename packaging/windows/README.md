# Build the Windows ZIP

From the repository root on Windows, use Python 3.12, uv, Node and the
pnpm version specified in `web/package.json`.

```powershell
$packageOutput = Join-Path $env:TEMP inkstage-package
uv run --no-project --python 3.12.16 python packaging/windows/build.py --output $packageOutput
$packageZip = Get-Item -Path (Join-Path $packageOutput 'Inkstage-*-Windows-x64.zip')
uv run --no-project --python 3.12.16 python packaging/windows/acceptance.py $packageZip.FullName
```

The build verifies the pinned CPython archive before extraction. Wheels require
SHA-256 hashes from `server/uv.lock`, and pnpm installs from its frozen lockfile.
The package keeps CPython's upstream licence notices and collects the installed
Python and bundled frontend dependency licences under `Licenses`.

For a first release with no prior ZIP, the upgrade test uses a second unpacked
folder at the previous schema revision and checks the automatic pre-upgrade
backup. Test homes and browser records live in temporary folders. CI installs a
test-only audit hook in the unpacked test copies to reject non-loopback Python
socket operations and fail on attempted outbound traffic. The ZIP stays intact.
