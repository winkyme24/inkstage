# Build the Windows ZIP

From the repository root on Windows, use Python 3.12, uv, Node and the
pnpm version specified in `web/package.json`.

```powershell
$packageOutput = Join-Path $env:TEMP ('inkstage-package-' + [guid]::NewGuid().ToString('N'))
uv run --no-project --python 3.12.16 python packaging/windows/build.py --output $packageOutput
$packageZip = Get-Item -Path (Join-Path $packageOutput 'Inkstage-*-Windows-x64.zip')
pnpm --dir web exec playwright install --only-shell chromium
uv run --no-project --python 3.12.16 python packaging/windows/acceptance.py $packageZip.FullName --block-outbound
```

The build verifies the pinned CPython archive and the matching full archive
that supplies the native runtime's licence texts. Wheels require
SHA-256 hashes from `server/uv.lock`, and pnpm installs from its frozen lockfile.
The package keeps CPython's upstream licence notices and collects the installed
Python and bundled frontend dependency licences under `Licenses`. The native
binary inventory names the licence texts for every DLL and PYD. An unlisted
runtime binary or a native wheel file with no named licence fails the build.
The build also includes the [bundled wheel component inventory](wheel-licenses/README.md)
and adds the supplemental notices to each affected DLL or PYD's entry.

The ZIP allows up to 2,700 files. This leaves room for a year of small migrations,
dependency updates and resources while keeping the limit below its previous 3,000.
Python imports the standard library, pure Python wheel modules and server modules
from three internal ZIPs. The archives keep source and compiled bytecode.
Alembic's environment and revisions, configuration, prompts, locale resources,
and native extensions stay on disk. The package drops test and provisioning
modules, build sources and headers, dependency command wrappers, Tcl/Tk demos,
and message catalogs outside English and Chinese. Alembic's imported dialect
implementations and Tcl's encodings and time-zone data stay available.
Each entry checks for an incomplete or mixed folder before starting.
CI logs the ZIP size, file count by package, Explorer extraction time, and cold start.

For a first release with no prior ZIP, the upgrade test uses a second unpacked
folder at the previous schema revision and checks the automatic pre-upgrade
backup. Windows Explorer extracts the main test copy into a path with Chinese
characters and spaces. Chromium submits the first-run form using the URL
received from the launcher. Test homes and browser records live in temporary
folders. CI installs a
test-only audit hook in the unpacked test copies to reject non-loopback Python
socket operations and fail on attempted outbound traffic. The ZIP stays intact.

Acceptance starts the real Tk runtime and substitutes the native dialog result
to exercise both cancellation and choosing a Unicode folder while Inkstage is
running. To check the dialog itself, start Inkstage, double-click
“备份作品 (Back up).cmd”, cancel once, then select an existing folder with a
space and Chinese characters in its name. Check the chosen folder for the
backup and use “恢复墨台 (Restore Inkstage).cmd” to list it after closing Inkstage.
