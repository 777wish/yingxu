#!/usr/bin/env node
'use strict';
const { spawnSync } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');
const { createHash } = require('node:crypto');
const url = 'https://github.com/777wish/yingxu/releases/download/v5.7.0/Yingxu-Setup-5.7.0.exe';
const digest = '19145f34785b31ddbdeb67bc102c9e9a9da13b850d92df8d0aef12a5b43da4f7';
if (process.platform !== 'win32') {
  console.error('Yingxu requires Windows x64.');
  process.exit(2);
}
const opts = [];
const args = process.argv.slice(2);
for (let i = 0; i < args.length; i += 2) {
  const flag = args[i];
  if (!['--archive', '--sandbox'].includes(flag) || !args[i + 1]) {
    console.error('Usage: yingxu-install [--archive FILE.zip] [--sandbox DIRECTORY]');
    process.exit(2);
  }
  opts.push(flag, path.resolve(args[i + 1]));
}
const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'yingxu-setup-'));
const setup = path.join(folder, 'Yingxu-Setup-5.7.0.exe');
const curl = path.join(process.env.SystemRoot, 'System32', 'curl.exe');
const options = { stdio: 'inherit', windowsHide: true, shell: false };
try {
  const download = spawnSync(curl, ['-q', '--proto', '=https', '--proto-redir', '=https',
    '--fail', '--show-error', '--silent', '--location', '--retry', '2',
    '--max-time', '180', '--output', setup, url], options);
  if (download.error) throw download.error;
  if (download.status !== 0) throw new Error('Could not download the official setup from GitHub.');
  if (createHash('sha256').update(fs.readFileSync(setup)).digest('hex') !== digest) {
    throw new Error('Setup SHA256 mismatch. Nothing has been installed.');
  }
  const child = spawnSync(setup, opts, options);
  if (child.error) throw child.error;
  process.exitCode = child.status ?? 1;
} catch (e) {
  console.error(e.message);
  process.exitCode = 1;
} finally {
  if (fs.existsSync(setup)) fs.unlinkSync(setup);
  fs.rmdirSync(folder);
}
