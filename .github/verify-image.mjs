import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync, readdirSync, realpathSync } from "node:fs";

function digest(bytes) {
  assert.ok(bytes.length, "Empty license file");
  return createHash("sha256").update(bytes).digest("hex");
}

// Run on the checkout, not in the container. The root MIT text is authoritative.
export function sources() {
  const root = digest(readFileSync("LICENSE"));
  const files = { "LICENSE.txt": root };
  assert.equal(digest(readFileSync("frontend/public/LICENSE.txt")), root);
  for (const name of readdirSync("frontend/public/licenses")) {
    assert.match(name, /^(index\.html|[a-zA-Z0-9._-]+\.txt)$/);
    files[`licenses/${name}`] = digest(readFileSync(`frontend/public/licenses/${name}`));
  }
  const index = readFileSync("frontend/public/licenses/index.html", "utf8");
  const links = new Set([...index.matchAll(/href="((?:\.\.\/)?[\w.-]+\.txt)"/g)]
    .map(([, href]) => new URL(href, "http://localhost/licenses/").pathname.slice(1)));
  assert.deepEqual(links, new Set(Object.keys(files).filter(name => name.endsWith(".txt"))));
  return files;
}

export async function verifyNotices(expected, app, origin) {
  assert.equal(digest(readFileSync(`${app}/LICENSE`)), expected["LICENSE.txt"], "/app/LICENSE");
  const publicDir = `${app}/server/public`;
  const names = readdirSync(`${publicDir}/licenses`).map(name => `licenses/${name}`);
  assert.deepEqual(["LICENSE.txt", ...names].sort(), Object.keys(expected).sort());
  for (const [file, hash] of Object.entries(expected)) {
    assert.equal(digest(readFileSync(`${publicDir}/${file}`)), hash, `File mismatch: ${file}`);
  }
  for (const [file, hash] of Object.entries({ ...expected, "licenses/": expected["licenses/index.html"] })) {
    const response = await fetch(`${origin}/${file}`, { redirect: "error", signal: AbortSignal.timeout(5000) });
    assert.equal(response.status, 200, `HTTP status: ${file}`);
    assert.equal(digest(Buffer.from(await response.arrayBuffer())), hash, `HTTP body: ${file}`);
    console.log(`Verified /${file} sha256=${hash}`);
  }
}

function run(command, ...args) {
  return execFileSync(command, args, { encoding: "utf8", timeout: 15000, maxBuffer: 1024 * 1024 }).trim();
}

function licenseFile(path) {
  try {
    return { path: realpathSync(path), sha256: digest(readFileSync(path)) };
  } catch (error) {
    if (error.code === "ENOENT") return null;
    throw error;
  }
}

// Only log selected public OS/package fields, never process environments or APT configuration.
export function inventory(log = console.log) {
  const os = readFileSync("/etc/os-release", "utf8").split("\n").filter(line => /^(ID|VERSION_ID)=/.test(line));
  assert.ok(os.includes("ID=ubuntu"));
  assert.equal(run("dpkg", "--print-architecture"), "amd64");
  log(`OS ${JSON.stringify(os)} amd64`);
  const format = "${db:Status-Status}\t${Package}\t${Architecture}\t${Version}\t${source:Package}\t${source:Version}\n";
  const rows = run("dpkg-query", "-W", `-f=${format}`).split("\n");
  let ffmpeg;
  for (const row of rows) {
    const [status, name, arch, version, source, sourceVersion] = row.split("\t");
    if (status !== "installed") continue;
    assert.ok(name && arch && version && source && sourceVersion);
    const copyright = licenseFile(`/usr/share/doc/${name}/copyright`);
    const pkg = { name, arch, version, source, sourceVersion, copyright };
    log(`Package ${JSON.stringify(pkg)}`);
    if (name === "ffmpeg" && arch === "amd64") ffmpeg = pkg;
  }
  const common = "/usr/share/common-licenses";
  for (const name of readdirSync(common)) {
    log(`Common license ${name}: ${JSON.stringify(licenseFile(`${common}/${name}`))}`);
  }
  assert.ok(ffmpeg?.copyright, "Missing amd64 FFmpeg package or copyright");
  const text = readFileSync(ffmpeg.copyright.path, "utf8");
  for (const match of text.matchAll(/\/usr\/share\/common-licenses\/[\w-]+(?:\.\d+)*/g)) {
    assert.ok(licenseFile(match[0]), `Missing FFmpeg license: ${match[0]}`);
  }
  const binary = "/usr/bin/ffmpeg";
  const version = run(binary, "-version").split("\n")[0];
  const license = run(binary, "-hide_banner", "-L");
  const build = run(binary, "-hide_banner", "-buildconf");
  log(`FFmpeg ${JSON.stringify({ version, license, build })}`);
  assert.match(version, /^ffmpeg version /);
  assert.match(license, /General Public License/);
  assert.match(build, /configuration:/);
}

// The workflow streams this module over stdin. No checkout mount or image modification.
if (process.argv[1] === "-") {
  if (process.argv[2] === "sources") {
    console.log(JSON.stringify(sources()));
  } else {
    await verifyNotices(JSON.parse(process.argv[2]), "/app", `http://127.0.0.1:${process.env.SERVER_PORT || 3001}`);
    inventory();
  }
}
