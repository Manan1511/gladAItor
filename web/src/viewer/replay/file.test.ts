// @vitest-environment node
import { gzipSync } from "node:zlib";
import { expect, test } from "vitest";
import { loadReplay } from "..";
import { golden } from "./fixture";

test("opens both gzip and JSON already decoded by the web server", async () => {
  const file = golden("forfeit");
  const json = JSON.stringify(file);
  expect(await loadReplay(new Blob([json]))).toEqual(file);
  expect(await loadReplay(new Blob([new Uint8Array(gzipSync(json))]))).toEqual(file);
});

test("distinguishes corrupt gzip, invalid JSON and missing replay fields", async () => {
  await expect(loadReplay(new Blob([new Uint8Array([31, 139, 8])]))).rejects.toThrow(
    /damaged|incomplete/,
  );
  await expect(loadReplay(new Blob(["{"]))).rejects.toThrow(/invalid JSON/);
  await expect(loadReplay(new Blob(["{}"]))).rejects.toThrow(/replay.schema_version/);
});
