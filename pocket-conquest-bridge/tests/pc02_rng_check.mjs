// PC-02 — runs the golden vectors through the page's own PRNG block.
//
// The page is a single 4.5 MB file with no build step, so this harness does not
// re-implement the generator: it lifts the marked PC-02 block out of
// index.html and evaluates it, which is exactly the code the browser runs.
// Exit 0 = every vector matched; 1 = a mismatch (printed).

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const pagePath = join(here, "..", "..", "pocket-conquest-page", "index.html");
const vectorsPath = join(here, "pc02_vectors.json");

const page = readFileSync(pagePath, "utf8");
const start = page.indexOf("function pcImul(");
const end = page.indexOf("function d6()");
if (start < 0 || end < 0 || end < start) {
  console.error("FAIL: could not locate the PC-02 block in index.html");
  process.exit(1);
}
const block = page.slice(start, end);

const factory = new Function(
  block +
    "\nreturn { pcBoardFingerprint: pcBoardFingerprint, pcDiceSeed: pcDiceSeed," +
    " pcRngNew: pcRngNew, pcRngNext: pcRngNext, pcRngRandom: pcRngRandom };\n"
);
const pc = factory();

const { cases } = JSON.parse(readFileSync(vectorsPath, "utf8"));
let failed = 0;

for (const c of cases) {
  const tiles = {};
  for (const [name, t] of Object.entries(c.tiles)) tiles[name] = { owner: t.owner, armies: t.armies };
  const fingerprint = pc.pcBoardFingerprint(tiles, c.side);
  const seed = pc.pcDiceSeed(c.move, tiles, c.side);
  const rng = pc.pcRngNew(seed);
  const draws = [];
  const d6 = [];
  for (let i = 0; i < 12; i++) draws.push(pc.pcRngNext(rng) >>> 0);
  const rng2 = pc.pcRngNew(seed);
  for (let i = 0; i < 12; i++) d6.push(1 + Math.floor(pc.pcRngRandom(rng2) * 6));

  const problems = [];
  if (fingerprint !== c.fingerprint) problems.push(`fingerprint ${fingerprint} != ${c.fingerprint}`);
  if (seed !== c.seed) problems.push(`seed ${seed} != ${c.seed}`);
  if (JSON.stringify(draws) !== JSON.stringify(c.draws_u32)) problems.push(`draws ${JSON.stringify(draws)}`);
  if (JSON.stringify(d6) !== JSON.stringify(c.d6)) problems.push(`d6 ${JSON.stringify(d6)}`);
  if (problems.length) {
    failed += 1;
    console.error(`FAIL ${c.move} side=${c.side}: ${problems.join("; ")}`);
  } else {
    console.log(`ok   ${c.move.padEnd(20)} side=${c.side} seed=${seed}`);
  }
}

console.log(failed ? `${failed}/${cases.length} vectors FAILED` : `all ${cases.length} vectors match`);
process.exit(failed ? 1 : 0);
