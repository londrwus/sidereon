// Runs the WebAssembly engine under Node for the parity test and benchmarks.
//   node tests/wasm_run.mjs cases.json [pkgDir]   -> prints [{raw, sim}] per case (simulateRaw + simulate)
//   node tests/wasm_run.mjs --bench [pkgDir]      -> median ms of simulate() at 20k / 100k paths (synthetic 10 x 8)
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const bench = args[0] === "--bench";
const pkg = resolve(args[1] ?? resolve(here, "../../frontend/src/wasm/sidereon_engine"));
const mod = await import(pathToFileURL(resolve(pkg, "sidereon_engine.js")).href);
mod.initSync({ module: readFileSync(resolve(pkg, "sidereon_engine_bg.wasm")) });

function synthetic(paths) {
  const n = 10, k = 8;
  const vols = Array.from({ length: n }, (_, i) => 0.15 + 0.05 * i);
  return {
    values: vols.map((_, i) => 5000 + 1000 * i),
    mu: vols.map(() => 0.05),
    cov: vols.map((a, i) => vols.map((b, j) => (i === j ? a * a : 0.3 * a * b))),
    event_probs: Array.from({ length: k }, (_, e) => 0.15 + 0.1 * e),
    event_deltas: Array.from({ length: k }, (_, e) =>
      Array.from({ length: n }, (_, i) => ((i + e) % 3 === 0 ? -1 : 1) * 0.02 * (1 + ((i * 7 + e * 3) % 5)))),
    event_corr: 0.3, horizon_days: 90, paths, seed: 1, student_t_df: 5,
  };
}

if (bench) {
  const out = { version: mod.version() };
  for (const paths of [20000, 100000]) {
    const inp = synthetic(paths);
    mod.simulate(inp);
    const times = [];
    for (let r = 0; r < 15; r++) {
      const t0 = performance.now();
      mod.simulate(inp);
      times.push(performance.now() - t0);
    }
    times.sort((a, b) => a - b);
    out[`simulate_${paths}_median_ms`] = +times[times.length >> 1].toFixed(2);
    out[`simulate_${paths}_min_ms`] = +times[0].toFixed(2);
  }
  out.engine_benchmark_20000_ms = +mod.benchmark(20000).toFixed(2);
  console.log(JSON.stringify(out));
} else {
  const cases = JSON.parse(readFileSync(args[0], "utf8"));
  const res = cases.map((c) => (c.model ? { inputs: mod.buildInputs(c.model, c.what_if ?? null),
                                            sim: mod.simulateModel(c.model, c.what_if ?? null) }
                                         : { raw: mod.simulateRaw(c), sim: mod.simulate(c) }));
  console.log(JSON.stringify(res));
}
