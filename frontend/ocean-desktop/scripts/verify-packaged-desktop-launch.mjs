import {execFileSync} from 'node:child_process';
import {existsSync, readFileSync} from 'node:fs';
import {mkdtemp, realpath, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {dirname, join, resolve} from 'node:path';

import {_electron as electron} from '@playwright/test';

import {writeEvidenceOnce} from './package-verification-attestation.mjs';

const desktopRoot = process.cwd();
const metadata = JSON.parse(readFileSync(join(desktopRoot, 'package.json'), 'utf8'));
const productName = metadata.build?.productName;
const timeoutMs = 120_000;

function argumentValue(name) {
  const index = process.argv.indexOf(name);
  return index === -1 ? null : process.argv[index + 1] ?? null;
}

function assertKnownArguments() {
  const allowed = new Set(['--app', '--output']);
  const seen = new Set();
  for (let index = 2; index < process.argv.length; index += 1) {
    const argument = process.argv[index];
    if (!argument?.startsWith('--') || !allowed.has(argument) || seen.has(argument) || !process.argv[index + 1] || process.argv[index + 1]?.startsWith('--')) {
      throw new Error('Usage: node scripts/verify-packaged-desktop-launch.mjs [--app APP_PATH] [--output REPORT_PATH]');
    }
    seen.add(argument);
    index += 1;
  }
}

function defaultAppPath() {
  if (process.platform === 'darwin') return join(desktopRoot, 'dist', process.arch === 'arm64' ? 'mac-arm64' : 'mac', `${productName}.app`);
  if (process.platform === 'win32') return join(desktopRoot, 'dist', 'win-unpacked');
  throw new Error('Packaged Desktop launch verification currently supports macOS and Windows bundles only.');
}

function appExecutable(appPath) {
  if (process.platform === 'darwin') return join(appPath, 'Contents', 'MacOS', productName);
  return join(appPath, `${productName}.exe`);
}

function isolatedEnvironment() {
  const environment = {...process.env};
  for (const name of [
    'ELECTRON_RUN_AS_NODE',
    'CONDA_DEFAULT_ENV',
    'CONDA_PREFIX',
    'NVM_BIN',
    'NVM_PATH',
    'NODE_PATH',
    'NODE_OPTIONS',
    'OCEAN_PYTHON',
    'OCEAN_SANDBOX_PYTHON',
    'OCEAN_CONDA_ENV',
    'OCEANMIND_CONFIG_DIR',
    'OCEAN_DESKTOP_TEST_MODE',
    'OCEAN_DESKTOP_TEST_BACKEND_SCRIPT',
    'OCEAN_DESKTOP_TEST_ISOLATED_PROFILE',
    'PYTHONHOME',
    'PYTHONPATH',
    'PYTHONUSERBASE',
    'VIRTUAL_ENV',
    'VOLTA_HOME',
    'Path',
  ]) delete environment[name];
  const systemRoot = environment.SystemRoot ?? environment.WINDIR ?? 'C:\\Windows';
  environment.PATH = process.platform === 'win32'
    ? `${systemRoot}\\System32;${systemRoot}`
    : '/usr/bin:/bin:/usr/sbin:/sbin';
  return environment;
}

assertKnownArguments();
const appPath = resolve(argumentValue('--app') ?? defaultAppPath());
const executable = appExecutable(appPath);
if (!existsSync(executable)) throw new Error(`Packaged Ocean Desktop executable is missing: ${executable}`);

const workspace = await mkdtemp(join(tmpdir(), 'ocean-packaged-launch-'));
const userDataProfile = await mkdtemp(join(tmpdir(), 'ocean-packaged-profile-'));
let app;
try {
  app = await electron.launch({
    executablePath: executable,
    args: [`--user-data-dir=${userDataProfile}`],
    env: isolatedEnvironment(),
    timeout: timeoutMs,
  });
  const page = await app.firstWindow({timeout: timeoutMs});
  await page.locator('.add-project').waitFor({timeout: timeoutMs});
  const packaged = await app.evaluate(({app: electronApp}) => electronApp.isPackaged);
  if (packaged !== true) throw new Error('Desktop launch verification did not start a packaged Electron app.');
  const activeProfile = await app.evaluate(({app: electronApp}) => electronApp.getPath('userData'));
  if (await realpath(activeProfile) !== await realpath(userDataProfile)) {
    throw new Error('Packaged desktop launch verification did not use its isolated user-data profile.');
  }
  // Simulate only the native folder picker. Create a task using the actual
  // welcome screen and let the renderer open the workspace and handshake.
  await app.evaluate(({dialog}, folder) => {
    dialog.showOpenDialog = async () => ({canceled: false, filePaths: [folder]});
  }, workspace);
  page.setDefaultTimeout(timeoutMs);
  await page.locator('.add-project').click();
  await page.locator('.project-row').waitFor();
  await page.locator('#welcome-task-title').fill('Packaged runtime smoke task');
  await page.locator('#welcome-task-title').press('Enter');
  await page.locator('.task-row button[title="Packaged runtime smoke task"]').waitFor();
  const status = await page.evaluate(() => window.oceanDesktop.getBackendStatus());
  const readyPayload = status.readyEvent?.payload;
  const backendSchema = readyPayload && typeof readyPayload === 'object'
    ? readyPayload.backend_schema
    : null;
  // Agent Server uses the bundled CPython. Only the frozen gateway can
  // attest its PyInstaller manifest, so check both processes independently.
  const connections = readyPayload?.runtime_capabilities?.connections;
  const science = connections?.find(c => c.id === 'expert_code_execution');
  if (science?.available !== (process.platform === 'darwin')) {
    throw new Error('The running Agent Server reported an unexpected sandbox capability.');
  }
  const gateway = join(appPath, ...(process.platform === 'darwin' ? ['Contents', 'Resources'] : ['resources']),
    'sidecar', 'ocean-backend', process.platform === 'win32' ? 'ocean-backend.exe' : 'ocean-backend');
  const frozenScientificRuntime = JSON.parse(execFileSync(gateway, ['doctor'], {
    encoding: 'utf8', timeout: timeoutMs, env: isolatedEnvironment(), windowsHide: true,
  })).frozen_scientific_runtime;
  if (status.running !== true || backendSchema !== 'ocean-desktop-backend/v1') {
    throw new Error('Packaged desktop did not keep a ready frozen sidecar after creating a task.');
  }
  if (
    !frozenScientificRuntime
    || frozenScientificRuntime.available !== true
    || frozenScientificRuntime.schema_version !== 'ocean-frozen-scientific-runtime/v1'
    || typeof frozenScientificRuntime.fingerprint_sha256 !== 'string'
    || !/^[a-f0-9]{64}$/.test(frozenScientificRuntime.fingerprint_sha256)
    || !Number.isInteger(frozenScientificRuntime.dependency_count)
  ) {
    throw new Error('Packaged desktop did not expose a verified frozen scientific runtime baseline.');
  }
  const report = {
    schema_version: 'ocean-desktop-packaged-launch/v1',
    platform: process.platform,
    architecture: process.arch,
    backend_schema: backendSchema,
    packaged: packaged === true,
    task_created: true,
    inherited_runtime_paths_cleared: true,
    isolated_user_data_profile: true,
    scientific_runtime_fingerprint_sha256: frozenScientificRuntime.fingerprint_sha256,
  };
  const requestedOutput = argumentValue('--output');
  if (requestedOutput) writeEvidenceOnce(requestedOutput, report);
  process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
} finally {
  try {
    await app?.close();
  } finally {
    await Promise.all([
      rm(userDataProfile, {recursive: true, force: true}),
      rm(workspace, {recursive: true, force: true}),
    ]);
  }
}
