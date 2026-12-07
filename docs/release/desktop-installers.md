# OceanX desktop installers

The desktop installer ships Electron, a frozen gateway and an independent CPython 3.11 distribution. The gateway starts the local Agent Server with that interpreter. Scientific code uses the same interpreter inside the platform sandbox. Installation copies these files with the app. No Conda environment, Node installation, system font changes or first-run package download is required on the user's machine.

The build fetches public dependencies, 18 Natural Earth layers and the Noto Sans SC fonts with their OFL licence. Users provide their own data and model credentials. Do not put private TOML files, research workspaces or credentials in the application bundle.

## Rebuild from a Mac

Run [package.sh](../../package.sh) from the repository root. Choose one command per build.

```sh
./package.sh                 # Full local DMG, including Python and backend changes
./package.sh dmg --ui-only   # UI changes only, reuse the last staged runtime and backend
./package.sh exe             # Dispatch the Windows preview and download the verified EXE
./package.sh all             # Start Windows on Actions and build the DMG locally
```

The script copies verified installers and SHA-256 files to the repository's `dist/` directory. Full local builds use Xcode command line tools, Node.js 24, npm and either uv or Python 3.11. Build dependencies go in `.build-env/`. Use the full build after changing dependencies, Python or the gateway.

For Windows, put the preview workflow on the default branch, authenticate GitHub CLI with Actions access, then commit and push the branch to build. The script requires a clean working tree and matching remote commit. It never pushes or publishes a release. Windows scientific execution remains disabled in the preview.

## Build on the target OS

Use Python 3.11, Node.js 24, npm and uv. Use a native Python and Node pair matching the target architecture. The build scripts require an internet connection. Run the following from the repository root in a clean checkout. Use a short checkout path on Windows to avoid path length limits.

### macOS

Install the Xcode command line tools, then run the following from a terminal.

```sh
uv venv --python 3.11 .build-env
uv pip install --python .build-env/bin/python ".[ocean-runtime,desktop-build]"
export OCEAN_PYTHON="$PWD/.build-env/bin/python"
npm --prefix frontend/ocean-desktop ci
npm --prefix frontend/ocean-desktop run installer:mac
```

The DMG is in `frontend/ocean-desktop/dist/`. The local build is ad hoc signed. For distribution outside a controlled test environment, use the protected signed release workflow with an Apple Developer ID certificate and notarization credentials. The Apple silicon build uses `dist/mac-arm64/OceanX.app`. The Intel target uses `dist/mac/OceanX.app` and needs its own native build and tests.

### Windows x64 preview

Use an x64 Windows machine with Visual Studio C++ Build Tools, Windows SDK and Rust with the MSVC toolchain. Run in PowerShell.

```powershell
uv venv --python 3.11 .build-env
$env:OCEAN_PYTHON = (Resolve-Path .build-env\Scripts\python.exe).Path
uv pip install --python "$env:OCEAN_PYTHON" ".[ocean-runtime,desktop-build]"
npm --prefix frontend/ocean-desktop ci
npm --prefix frontend/ocean-desktop run installer:win
```

The target is an NSIS installer in `frontend/ocean-desktop/dist/`. The [Windows preview workflow](../../.github/workflows/desktop-windows-preview.yml) runs these steps on a native GitHub Actions runner. Once the workflow is on the default branch, select **Actions → OceanX Windows x64 preview → Run workflow**. A successful run stores a build artifact under the repository’s Actions access rules and SHA-256 checksum for 14 days. It does not publish a release.

**Windows scientific execution is blocked.** The native broker currently reports failed self-checks. The preview tests require code execution to stay disabled. A signed binary alone cannot enable it. See the [Windows broker design](../adr/0017-windows-trusted-execution-broker.md) and [platform support policy](desktop-support-policy.md) before planning a Windows release.

## Verification

The build checks the bundled interpreter, OceanX SQL schema, scientific imports, map layers and fonts before and after packaging. It checks the gateway handshake, manifest and platform sandbox, then opens a new desktop profile and creates a local research task without making a model request.

To repeat the packaged checks from the desktop directory, run the following.

```sh
npm run verify:package
npm run verify:package-launch
```

For a macOS release candidate, also run `hdiutil verify` on the DMG and test a copy of the app on a Mac without a development environment. A one-question test with the intended model provider is needed to validate the full research workflow.
