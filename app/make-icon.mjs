// Draws app/icon.svg with Chrome into icon.png (the window's icon) and icon.ico (the shortcut's). Run after changing
// the SVG: node app/make-icon.mjs
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const here = import.meta.dirname;
const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const tmp = mkdtempSync(path.join(tmpdir(), 'opensing-icon-'));
const svg = readFileSync(path.join(here, 'icon.svg'), 'utf8');

const png = (size) => {
  const page = path.join(tmp, `${size}.html`), out = path.join(tmp, `${size}.png`);
  writeFileSync(page, `<style>html,body{margin:0;background:transparent}svg{display:block;width:${size}px;height:${size}px}</style>${svg}`);
  execFileSync(CHROME, ['--headless=new', '--disable-gpu', '--hide-scrollbars', `--user-data-dir=${path.join(tmp, 'profile')}`,
    '--default-background-color=00000000', `--window-size=${size},${size}`, `--screenshot=${out}`, `file:///${page.replaceAll('\\', '/')}`], { stdio: 'ignore' });
  return readFileSync(out);
};

const sizes = [16, 24, 32, 48, 64, 256];
const images = sizes.map(png);
writeFileSync(path.join(here, 'icon.png'), png(512));

// An .ico file is a small header, one entry per size, then the PNGs themselves.
const head = Buffer.alloc(6 + 16 * sizes.length);
head.writeUInt16LE(1, 2);
head.writeUInt16LE(sizes.length, 4);
let offset = head.length;
sizes.forEach((size, i) => {
  const e = 6 + 16 * i;
  head.writeUInt8(size % 256, e); // 0 means 256
  head.writeUInt8(size % 256, e + 1);
  head.writeUInt16LE(1, e + 4); // colour planes
  head.writeUInt16LE(32, e + 6); // bits per pixel
  head.writeUInt32LE(images[i].length, e + 8);
  head.writeUInt32LE(offset, e + 12);
  offset += images[i].length;
});
writeFileSync(path.join(here, 'icon.ico'), Buffer.concat([head, ...images]));
rmSync(tmp, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 });
console.log('Made app/icon.png and app/icon.ico');
