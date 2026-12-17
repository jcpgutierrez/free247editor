#!/usr/bin/env node
// One-time setup: checks tools, installs the editing engine (Herk Edit Kit) into kit/,
// renders a test video into outbox/, and reports what is ready. Safe to re-run.
//
//   node setup.mjs                       picks graphics by RAM: under 16 GB light (Pillow), else HyperFrames
//   node setup.mjs --graphics pillow     or --graphics hyperframes, to choose yourself
import { spawnSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { totalmem } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = dirname(fileURLToPath(import.meta.url));
const kit = join(root, 'kit');
const KIT_REPO = 'https://github.com/nateherkai/herk-edit-kit.git';
// Pinned so an upstream change cannot break a working setup. Bump deliberately.
const KIT_COMMIT = '10511e5af86fc47756ea89803b397422e2d89284';
// The kit's showcase and teaching-project media is about 380 MB and is not needed to edit.
const SPARSE = ['/*', '!/examples/showcase/', '!/video-projects/**/*.mp4', '!/video-projects/**/*.mov',
  '!/video-projects/**/*.webm', '!/video-projects/**/*.mp3', '!/video-projects/**/*.wav'];

const win = process.platform === 'win32';
const step = (msg) => console.log(`\n== ${msg}`);
const run = (cmd, args, cwd = root, quiet = false) => {
  const opts = { cwd, stdio: quiet ? 'pipe' : 'inherit', encoding: 'utf8' };
  // npm and npx are .cmd shims on Windows and need a shell; every argument here is a fixed constant.
  const r = win && (cmd === 'npm' || cmd === 'npx')
    ? spawnSync([cmd, ...args].join(' '), { ...opts, shell: true })
    : spawnSync(cmd, args, opts);
  return !r.error && r.status === 0;
};
const fail = (msg) => { console.error(`\nSETUP STOPPED: ${msg}`); process.exit(1); };

step('Checking tools');
const missing = [];
if (Number(process.versions.node.split('.')[0]) < 22) missing.push('Node.js 22 or newer');
for (const [tool, flag, label] of [['git', '--version', 'Git'], ['ffmpeg', '-version', 'FFmpeg'], ['ffprobe', '-version', 'FFmpeg']]) {
  if (!run(tool, [flag], root, true)) missing.push(label);
}
if (missing.length) {
  const hint = win
    ? 'winget install OpenJS.NodeJS.LTS Git.Git Gyan.FFmpeg   (then open a new terminal)'
    : process.platform === 'darwin' ? 'brew install node git ffmpeg' : 'Use your package manager: node (22+), git, ffmpeg';
  fail(`missing ${[...new Set(missing)].join(', ')}.\nInstall with: ${hint}`);
}
console.log(`Node ${process.versions.node}, Git, FFmpeg: OK`);

step('Choosing the graphics engine');
const settingsPath = join(root, 'editor-settings.json');
let settings = {};
try { settings = JSON.parse(readFileSync(settingsPath, 'utf8')); } catch {}
const ramGb = Math.round(totalmem() / 2 ** 30);
const argIdx = process.argv.indexOf('--graphics');
const asked = argIdx > 0 ? String(process.argv[argIdx + 1] || '').toLowerCase() : '';
// 16 GB computers report a little under 16 GiB, so 15 counts as 16.
const graphics = ['pillow', 'hyperframes'].includes(asked) ? asked
  : (settings.graphics && !asked ? settings.graphics : (ramGb >= 15 ? 'hyperframes' : 'pillow'));
console.log(`${ramGb} GB RAM: ${graphics === 'pillow' ? 'light graphics (Pillow)' : 'full motion graphics (HyperFrames)'}`);

step('Python and Pillow (light graphics engine)');
const venvPy = win ? join(root, '.venv', 'Scripts', 'python.exe') : join(root, '.venv', 'bin', 'python');
// A .venv made from a Python that was later removed no longer runs: make it again.
if (existsSync(join(root, '.venv')) && !run(venvPy, ['-c', 'pass'], root, true)) rmSync(join(root, '.venv'), { recursive: true, force: true });
if (!existsSync(venvPy)) {
  const tries = [...(process.env.DROPCUT_PYTHON ? [[process.env.DROPCUT_PYTHON, []]] : []), ['python3', []], ['python', []], ['py', ['-3']]];
  const base = tries.find(([c, a]) => run(c, [...a, '-c', 'import sys; assert sys.version_info >= (3, 9)'], root, true));
  if (!base) fail(`Python 3.9 or newer is missing.\nInstall with: ${win ? 'winget install Python.Python.3.12' : 'brew install python'}`);
  if (!run(base[0], [...base[1], '-m', 'venv', join(root, '.venv')])) fail('could not create the Python environment in .venv.');
}
if (!run(venvPy, ['-c', 'import PIL'], root, true) && !run(venvPy, ['-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', 'Pillow'])) {
  fail('could not install Pillow. Check your internet connection and run setup again.');
}
console.log('Python + Pillow: OK');
settings = { ...settings, graphics, ram_gb: ramGb, python: win ? '.venv\\Scripts\\python.exe' : '.venv/bin/python' };
writeFileSync(settingsPath, JSON.stringify(settings, null, 2) + '\n');

step('Installing the editing engine (Herk Edit Kit) into kit/');
if (!existsSync(join(kit, '.git'))) {
  if (!run('git', ['clone', '--quiet', '--no-checkout', '--depth', '1', '--filter=blob:limit=1m', KIT_REPO, kit])) {
    fail('could not download Herk Edit Kit. Check your internet connection and run setup again.');
  }
  run('git', ['-C', kit, 'fetch', '--quiet', '--depth', '1', '--filter=blob:limit=1m', 'origin', KIT_COMMIT]);
  run('git', ['-C', kit, 'sparse-checkout', 'set', '--no-cone', ...SPARSE]);
  if (!run('git', ['-C', kit, '-c', 'advice.detachedHead=false', 'checkout', '--quiet', KIT_COMMIT])) {
    fail(`could not check out kit commit ${KIT_COMMIT}.`);
  }
} else {
  console.log('kit/ already installed.');
}

step('Installing kit packages (npm ci)');
if (!existsSync(join(kit, 'node_modules', 'hyperframes')) && !run('npm', ['ci', '--no-audit', '--no-fund'], kit)) {
  fail('npm ci failed in kit/. Read the error above.');
}
run('npm', ['run', 'setup', '--silent'], kit);

step('Rendering a test video');
const testVideo = join(root, 'outbox', 'setup-test.mp4');
for (const dir of ['inbox', 'outbox', 'my-sounds', 'projects']) mkdirSync(join(root, dir), { recursive: true });
if (graphics === 'pillow') {
  if (!run(venvPy, [join(root, 'tools', 'light', 'light.py'), 'selftest', testVideo])) {
    fail('the light graphics test render failed. Read the error above.');
  }
} else {
  const demo = join(kit, 'video-projects', 'demo');
  if (!existsSync(demo)) run('npm', ['run', 'demo', '--silent'], kit);
  const rendered = join(demo, 'renders', 'demo.mp4');
  if (!existsSync(rendered) && !run('npx', ['hyperframes', 'render', '--quality', 'draft', '--output', 'renders/demo.mp4'], demo)) {
    fail('the test render failed. Run `npx hyperframes doctor` inside kit/video-projects/demo to see why (usually Chrome).');
  }
  copyFileSync(rendered, testVideo);
}
console.log(`Test video: ${testVideo}`);

step('Transcription');
if (!existsSync(join(root, '.env'))) copyFileSync(join(root, '.env.example'), join(root, '.env'));
try { process.loadEnvFile(join(root, '.env')); } catch {}
const groq = Boolean(process.env.GROQ_API_KEY);
const localWhisper = Boolean(run(venvPy, ['-c', 'import faster_whisper'], root, true));
console.log(`Groq key in .env: ${groq ? 'yes' : 'no'}`);
console.log(`Local faster-whisper: ${localWhisper ? 'yes' : 'no'}`);

console.log(`Graphics: ${graphics === 'pillow' ? 'light (Pillow)' : 'HyperFrames'} (saved in editor-settings.json)`);
console.log(`\nSETUP COMPLETE${groq || localWhisper ? '' : ' (transcription not configured yet)'}`);
console.log(`Drop raw videos in ${resolve(root, 'inbox')} or drag one into your agent's chat and say "edit this".`);
