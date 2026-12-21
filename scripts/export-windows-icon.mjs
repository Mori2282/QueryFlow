import { spawnSync } from "node:child_process";
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmdirSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const frontend = join(root, "frontend");
const icons = join(frontend, "src-tauri", "icons");
const output = join(icons, "png");
const cli = join(frontend, "node_modules", "@tauri-apps", "cli", "tauri.js");
const small = [16, 20, 24, 32];
const full = [40, 48, 64, 128, 256, 1024];
const check = process.argv[2] === "--check";
const name = (size) => `${size}x${size}.png`;
const temporaryParent = join(root, "dist", "windows");
mkdirSync(temporaryParent, { recursive: true });
const temporary = mkdtempSync(join(temporaryParent, "icon-"));

function render(source, sizes) {
  const result = spawnSync(
    process.execPath,
    [cli, "icon", join(icons, source), "--output", temporary, ...sizes.flatMap((size) => ["--png", String(size)])],
    { cwd: frontend, stdio: "inherit" },
  );
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`Tauri could not render ${source}`);
}

function packIco(frames) {
  const header = Buffer.alloc(6 + frames.length * 16);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(frames.length, 4);
  let offset = header.length;
  frames.forEach(({ size, png }, index) => {
    const entry = 6 + index * 16;
    header[entry] = header[entry + 1] = size % 256;
    header.writeUInt16LE(1, entry + 4);
    header.writeUInt16LE(32, entry + 6);
    header.writeUInt32LE(png.length, entry + 8);
    header.writeUInt32LE(offset, entry + 12);
    offset += png.length;
  });
  return Buffer.concat([header, ...frames.map(({ png }) => png)]);
}

function publish(destination, bytes) {
  if (check) {
    if (!readFileSync(destination).equals(bytes)) {
      throw new Error(`Stale icon export: ${destination}`);
    }
  } else {
    writeFileSync(destination, bytes);
  }
}

try {
  render("queryflow-small.svg", small);
  render("queryflow.svg", full);
  if (!check) mkdirSync(output, { recursive: true });
  const frames = [...small, ...full].map((size) => {
    const png = readFileSync(join(temporary, name(size)));
    if (png.readUInt32BE(16) !== size || png.readUInt32BE(20) !== size) {
      throw new Error(`Invalid dimensions for ${name(size)}`);
    }
    publish(join(output, name(size)), png);
    return { size, png };
  });
  publish(join(icons, "icon.ico"), packIco(frames.filter(({ size }) => size <= 256)));
} finally {
  for (const size of [...small, ...full]) {
    try {
      unlinkSync(join(temporary, name(size)));
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
    }
  }
  rmdirSync(temporary);
}
