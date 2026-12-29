import { readdirSync } from "node:fs";
import { expect, test } from "vitest";
import schema from "../../../../schemas/replay.schema.json";
import { golden, live } from "./fixture";
import { compileTimeline } from "./timeline";
import { effects } from "./types";
import { validateFile } from "./validate";

const samples = readdirSync("../tests/engine/golden")
  .filter((name) => name.endsWith(".json.gz"))
  .map((name) => name.slice(0, -8));

test.each(samples)("%s preserves events, final HP and deterministic snapshots", (name) => {
  const file = golden(name);
  const { scenes, total } = compileTimeline(file);
  expect(scenes).toHaveLength(total + 1);
  expect(scenes.at(-1)?.state.gladiators.map((g) => g.hp)).toEqual(file.result.hp);
  expect(
    scenes.flatMap((scene) => scene.cues.flatMap((cue) => ("event" in cue ? [cue.event] : []))),
  ).toEqual(file.turns.flatMap((turn) => turn.events));
  expect(compileTimeline(golden(name)).scenes).toEqual(scenes);
});

test("every engine event has a cue, including events outside the golden set", () => {
  expect(Object.keys(effects).sort()).toEqual([...schema.$defs.event.properties.kind.enum].sort());
  const input = live(1);
  const turn = input.turns[0];
  if (!turn) throw new Error("Missing turn");
  turn.events = [
    { kind: "riposte", side: "A", turn: 1 },
    { kind: "helmet_absorbed", side: "B", turn: 1 },
    { kind: "pushed", side: "A", turn: 1 },
    { kind: "push_blocked", side: "B", turn: 1 },
  ];
  expect(compileTimeline(input).scenes[1]?.cues.map((c) => c.effect)).toEqual([
    "counter",
    "absorb",
    "knockback",
    "impact",
  ]);
});

test("live batches match full playback and reject bad batches atomically", () => {
  const input = live(100);
  const stream = compileTimeline({ ...input, turns: [] });
  expect(stream.scenes[0]?.facing).toEqual({ A: "down", B: "up" });
  expect(() => {
    stream.append([input.turns[0], input.turns[2]]);
  }).toThrow(/Expected turn/);
  expect(stream.scenes).toHaveLength(1);
  stream.append(input.turns.slice(0, 80));
  expect(stream.scenes[80]?.rings).toBe(1);
  stream.append(input.turns.slice(80));
  expect(stream.scenes).toEqual(compileTimeline(input).scenes);
  expect(() => {
    stream.append(input.turns);
  }).toThrow(/Too many/);
});

test("invalid completed and partial replays are rejected before rendering", () => {
  const input = live(1);
  expect(() => validateFile(input)).toThrow(/Invalid/);
  expect(() => compileTimeline({ ...input, result: {} })).toThrow();
  expect(() => compileTimeline({ ...input, turns: [{}] })).toThrow();
  expect(() => compileTimeline({ ...input, total: 0 })).toThrow();
  const file = golden();
  file.result.hp[0]++;
  expect(() => compileTimeline(file)).toThrow(/Final HP/);
  input.initial_state.gladiators[0].pos[0] = input.rules.board_size;
  expect(() => compileTimeline(input)).toThrow(/gladiator/);
});

test("unsafe event and rule values are rejected before drawing, including in a stream", () => {
  const input = live(1);
  const turn = input.turns[0];
  if (!turn) throw new Error("Missing first turn");
  const unsafe = { toString: null };
  const timeline = compileTimeline({ ...input, turns: [] });
  turn.events = [{ kind: "attack_hit", turn: 1, side: "A", damage: unsafe }];
  expect(() => {
    timeline.append([turn]);
  }).toThrow(/damage/);
  expect(timeline.scenes).toHaveLength(1);
  turn.events = [];
  input.rules.fire_start_turn = unsafe;
  expect(() => compileTimeline(input)).toThrow(/fire_start_turn/);
});
