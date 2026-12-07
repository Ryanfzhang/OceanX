import {spawnSync} from 'node:child_process';
import {existsSync} from 'node:fs';
import {dirname, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {developmentPython} from '../src/shared/python-environment.mjs';

import {assertReleaseTarget, sidecarArchitectures} from './release-target.mjs';
import {assertReleaseSigningEnvironment, signedElectronBuilderArguments} from './release-signing.mjs';

const desktopRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const executable = resolve(
  desktopRoot,
  'sidecar',
  'ocean-backend',
  process.platform === 'win32' ? 'ocean-backend.exe' : 'ocean-backend',
);

const target = process.argv[2];
const signed = process.argv.slice(3).includes('--signed');
const expectedPlatform = target === 'mac' ? 'darwin' : target === 'win' ? 'win32' : null;
if (!expectedPlatform || process.argv.slice(3).some((argument) => argument !== '--signed')) {
  throw new Error('Usage: node scripts/package-release.mjs <mac|win> [--signed]');
}
if (process.platform !== expectedPlatform) {
  throw new Error(`A ${target} release must be built on ${expectedPlatform}; current platform is ${process.platform}.`);
}
if (!existsSync(executable)) {
  throw new Error(`Frozen sidecar is missing: ${executable}. Run npm run build:sidecar with a native target Python first.`);
}
if (signed) assertReleaseSigningEnvironment(process.platform);

const release = assertReleaseTarget({
  platform: process.platform,
  nodeArchitecture: process.arch,
  sidecarArchitectures: sidecarArchitectures(process.platform, executable),
});

// Use Node directly. Windows does not execute .cmd shims via spawnSync.
const npmCli = process.env.npm_execpath;
if (!npmCli) throw new Error('Launch this script using npm run package:release:mac or package:release:win.');
const builder = resolve(desktopRoot, 'node_modules/electron-builder/cli.js');
const npmRun = (...args) => run(process.execPath, [npmCli, 'run', ...args]);
const pack = (...args) => run(process.execPath, [builder, ...args, '--publish', 'never']);
function run(command, args) {
  const result = spawnSync(command, args, {cwd: desktopRoot, stdio: 'inherit'});
  if (result.error) throw new Error(`Could not start ${command}: ${result.error.message}`);
  if (result.status !== 0) process.exit(result.status ?? 1);
}

const pythonFolder = resolve(desktopRoot, 'sidecar', 'python');
const pythonExe = resolve(pythonFolder, target === 'mac' ? 'bin/python3.11' : 'python.exe');
if (!existsSync(pythonExe)) throw new Error('Missing bundled Python. Run npm run build:python first.');
assertReleaseTarget({platform: process.platform, nodeArchitecture: process.arch,
  sidecarArchitectures: sidecarArchitectures(process.platform, pythonExe)});
const verifyPython = (prefix) => run(developmentPython(),
  [resolve(desktopRoot, '../../scripts/build_desktop_python.py'), '--verify', prefix]);
verifyPython(pythonFolder);
npmRun('build');
npmRun('verify:sidecar');
const arch = `--${release.architecture}`;
const macApp = resolve(desktopRoot, 'dist', release.architecture === 'arm64' ? 'mac-arm64' : 'mac', 'OceanX.app');
const signing = signed ? signedElectronBuilderArguments(process.platform) : [];
if (!signed) process.env.CSC_IDENTITY_AUTO_DISCOVERY = 'false';
if (target === 'mac' && !signed) {
  pack('--mac', 'dir', arch);
  run('codesign', ['--force', '--deep', '--sign', '-', '--timestamp=none', macApp]);
  run('codesign', ['--verify', '--deep', '--strict', macApp]);
  pack('--prepackaged', macApp, '--mac', 'dmg', arch);
} else if (target === 'mac') {
  pack('--mac', 'zip', 'dmg', arch, ...signing);
} else {
  pack('--win', 'nsis', arch, ...signing);
}
const resources = target === 'mac' ? resolve(macApp, 'Contents/Resources') : resolve(desktopRoot, 'dist/win-unpacked/resources');
verifyPython(resolve(resources, 'sidecar/python'));
npmRun('verify:package');
npmRun('verify:package-launch');
if (signed) npmRun('verify:signature', '--', target);
