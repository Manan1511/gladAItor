/** Test-only replay input, using real engine snapshots. */
import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { validateFile } from "./validate";

export function golden(name = "axe-v-gladius") {
  return validateFile(
    JSON.parse(gunzipSync(readFileSync(`../tests/engine/golden/${name}.json.gz`)).toString()),
  );
}
export function live(total: number) {
  const {
    schema_version,
    engine_version,
    rules_hash,
    seed,
    rules,
    loadouts,
    initial_state,
    turns,
  } = golden();
  return {
    schema_version,
    engine_version,
    rules_hash,
    seed,
    rules,
    loadouts,
    initial_state,
    total,
    turns: turns.slice(0, total),
  };
}
