# Installing OceanX

## Install the desktop app

On an Apple silicon Mac, open the DMG, drag **OceanX** into **Applications** and launch it from there. In **Settings**, enter your model endpoint, model name and API key. Open a project folder, create a task and attach your data.

The installer includes a private Python 3.11 environment, scientific libraries, Natural Earth map data and Noto Sans SC plotting fonts. You can skip the source installation steps.

Local macOS builds use ad hoc signing and have not been notarized by Apple. The [Windows x64 preview](docs/release/desktop-installers.md) disables scientific code execution pending validation of the native sandbox.

## Rebuild the installers

From the repository root on a Mac, choose one command. The script saves installers and their SHA-256 checksums in `dist/`.

```bash
./package.sh                  # Rebuild the DMG with the current backend, Python runtime and UI
./package.sh dmg --ui-only    # Rebuild the UI and reuse the previously built Python and backend
./package.sh exe              # Build the Windows x64 preview on GitHub Actions and download it
./package.sh all              # Start the Windows build and build the full DMG locally
```

Use a full build the first time and after changing the backend or dependencies. A Mac build requires Xcode command line tools, Node.js 24, npm and either uv or Python 3.11. If you already have the `oceanx` environment, run `conda activate oceanx` first. The script prepares build dependencies in `.build-env/`. Full builds require an internet connection.

For Windows, the [preview workflow](.github/workflows/desktop-windows-preview.yml) must be on the default branch. Sign in with `gh auth login` using an account with Actions access. Commit and push the current branch before running `exe` or `all`. The script checks that the remote commit matches your checkout, waits for the requested build and verifies the download. It never pushes commits or publishes a release.

## Install from source

Run the following commands from the repository root. The [Conda environment](environment.yml) includes Python 3.11, Node.js 24, OceanX and the scientific dependencies listed in [requirements.txt](requirements.txt).

For a new environment, run

```bash
conda env create -f environment.yml
conda activate oceanx
```

To update an existing environment, run

```bash
conda env update -n oceanx -f environment.yml
conda activate oceanx
```

The `oceanx` environment runs both Python and Node.js. You do not need a separate `ocean` environment or an additional `pip install -e .` step. The `oceanx-bench` environment is reserved for benchmarking.

### Prepare maps and fonts

Run these commands once in each environment that executes scientific code. The desktop app, web workspace and Demo can share the same environment. The sandbox may lack network access, so download the assets before starting an analysis.

```bash
python -m oceanx.natural_earth
python -m oceanx.plot_fonts
```

- Natural Earth supplies coastlines, land, lakes, rivers and national borders. The download takes about 18 MB and goes into `share/cartopy` under the environment prefix.
- The font installer downloads and verifies a pinned version of Noto Sans SC from Google Fonts. It stores regular and bold weights and the OFL licence in `share/oceanx/fonts`. Plotting works offline without changing system fonts.

Both commands skip existing files. Use `--prefix` to target a different scientific environment.

### Check PDF support and the Python interpreter

OceanX uses `pypdf>=6.0` to read PDFs and `pypdfium2>=4.30` to render pages with tables and equations. Both are core dependencies. If you created the environment before 26 October 2026, run the environment update above. Check the installed versions in the active `oceanx` environment.

```bash
python -c "import pypdf, pypdfium2; print(pypdf.__version__, pypdfium2.version.PYPDFIUM_INFO)"
```

If your shell still points to an older scientific environment, clear the overrides to use the default `oceanx` environment.

```bash
unset OCEAN_SANDBOX_PYTHON OCEAN_CONDA_ENV
```

## Linux sandbox prerequisites

Linux requires bubblewrap, libseccomp and enabled unprivileged user namespaces. macOS uses its native sandbox and can skip this section.

Without administrator access, install [bubblewrap](https://github.com/conda-forge/bubblewrap-feedstock) and libseccomp in the active Conda environment.

```bash
conda install -c conda-forge bubblewrap libseccomp -y
command -v bwrap
```

Alternatively, a Debian or Ubuntu administrator can install the system packages.

```bash
sudo apt-get install bubblewrap libseccomp2
```

On other distributions, install the equivalent packages. The host must allow user namespaces with either installation method. Run both checks before starting a research task.

```bash
ocean doctor
ocean sandbox-self-check
```

Look for `passed: true`. If a check fails, resolve the reported issue before starting a task.

## Configure and launch from source

Activate `oceanx` and run the commands below from the repository root. Copy the example configuration once for the interface you use. Fill in your model credentials and keep the private TOML file out of Git. The CARTO browser key is optional. Leave it empty to use the bundled offline map.

### Desktop

Check that Node.js comes from the active Conda environment. On Apple silicon, the architecture should be `arm64`.

```bash
command -v node
node -p 'process.version + " " + process.arch'
npm --prefix frontend/ocean-desktop ci
cp -n desktop.example.toml desktop.toml
chmod 600 desktop.toml
# Enter your model settings in desktop.toml before launching.
bash scripts/run_desktop.sh
```

If a Homebrew or Codex Node installation takes precedence, remove any conflicting `PATH` override, reopen the terminal and reactivate `oceanx`. Use Conda to manage Node.js. After switching architectures, repeat `npm ci` in the desktop directory to reinstall native dependencies such as esbuild and Electron. This preserves the lockfile, research data and backend bundle.

### Single-user web workspace

```bash
cp -n web.example.toml web.toml
chmod 600 web.toml
# Configure the model, workspace and allowed data directories in web.toml.
npm --prefix frontend/ocean-web ci
npm --prefix frontend/ocean-web run build
bash scripts/run_web.sh
```

For subsequent launches, run only the relevant launcher after activating the environment. The launchers generate the backend configuration from the corresponding TOML file. Persistent API changes go into that file. The existing Settings interface, desktop `npm start` and `ocean configure-models` remain available.

See the [desktop guide](docs/desktop/launcher.md) and [web deployment guide](docs/web/server.md) for details. For headless runs, use [ocean run or ocean batch](docs/evals/headless-benchmark.md). Each benchmark project manages its own data bindings and experiment configuration.
