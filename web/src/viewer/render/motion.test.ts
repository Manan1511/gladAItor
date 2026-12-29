import { readdirSync } from "node:fs";
import { expect, test } from "vitest";
import { BEAT_MS } from "../player/playback";
import { golden } from "../replay/fixture";
import { compileTimeline, type Scene } from "../replay/timeline";
import { planMotion, restingPose, sampleMotion } from "./motion";

function beat(scenes: Scene[], turn: number) {
  const before = scenes[turn - 1],
    after = scenes[turn];
  if (!before || !after) throw new Error("Missing test scene");
  return planMotion(before, after);
}

const hostile = compileTimeline(golden("hostile-bots")).scenes;

test("walk and missed axe strike play concurrently without a false impact", () => {
  const { A, B } = beat(compileTimeline(golden()).scenes, 1);
  expect(sampleMotion(A, 0, 300)).toMatchObject({ animation: "attack", frame: 6 });
  const mover = sampleMotion(B, 0, 300);
  expect(mover).toMatchObject({ animation: "walk", facing: "up", pos: [6, 9.5] });
  expect(mover.impact).toBeUndefined();
});

test("a diagonal lunge turns into the strike and the victim recoils at contact", () => {
  const { A, B } = beat(hostile, 53);
  expect(sampleMotion(A, 52, 165)).toMatchObject({ animation: "lunge", facing: "down" });
  expect(sampleMotion(A, 52, 165).trail).toBeDefined();
  expect(sampleMotion(A, 52, 300)).toMatchObject({ facing: "right", frame: 6, pos: [7, 7] });
  expect(sampleMotion(B, 52, 299).impact).toBeUndefined();
  expect(sampleMotion(B, 52, 300)).toMatchObject({ animation: "hurt", impact: { kind: "hit" } });
  const reduced = sampleMotion(A, 52, 165, true);
  expect(reduced.trail).toBeUndefined();
  expect(reduced.pos).toEqual(A.from);
  expect(sampleMotion(B, 52, 300, true).impact).toBeUndefined();
});

test("brace reverses an attempted move even though both snapshots agree", () => {
  const { A, B } = beat(hostile, 57);
  expect(A.from).toEqual(A.to);
  expect(sampleMotion(A, 56, 210)).toMatchObject({
    pos: [7, 8],
    animation: "hurt",
    impact: { kind: "brace" },
  });
  expect(sampleMotion(B, 56, 210)).toMatchObject({ animation: "brace", frame: 6 });
  expect(sampleMotion(A, 56, 400).pos).toEqual([7, 9]);
});

test("blocked lunges still strike but never occupy the opponent's tile", () => {
  const { A } = beat(hostile, 93);
  expect(sampleMotion(A, 92, 145).pos[0]).toBeGreaterThan(8);
  expect(sampleMotion(A, 92, 300)).toMatchObject({ animation: "lunge", pos: [8, 12] });
  const guard = beat(hostile, 94).B;
  expect(sampleMotion(guard, 93, 300)).toMatchObject({
    animation: "block",
    impact: { kind: "block" },
  });
});

test("parma riposte follows the block and precedes a spear push", () => {
  const file = golden("spear-v-gladius");
  const turn = file.turns[0];
  if (!turn) throw new Error("Missing test turn");
  file.initial_state.gladiators[1].pos = [6, 3];
  turn.moves.B = { type: "guard" };
  turn.state.gladiators[1].pos = [6, 4];
  turn.events = [
    { kind: "attack_hit", turn: 1, side: "A", target: "B", strike: "attack" },
    { kind: "blocked", turn: 1, side: "B" },
    { kind: "riposte", turn: 1, side: "B" },
    { kind: "pushed", turn: 1, side: "B", origin: [6, 3], dest: [6, 4] },
  ];
  const { A, B } = beat(compileTimeline(file).scenes, 1);
  expect(sampleMotion(B, 0, 300)).toMatchObject({ animation: "block", pos: [6, 3] });
  expect(sampleMotion(B, 0, 432)).toMatchObject({ animation: "attack", frame: 6, pos: [6, 3] });
  expect(sampleMotion(A, 0, 432)).toMatchObject({ animation: "hurt", impact: { kind: "riposte" } });
  expect(sampleMotion(B, 0, 520).animation).toBe("knockback");
  expect(sampleMotion(B, 0, 520).pos[1]).toBeGreaterThan(3);
  expect(sampleMotion(B, 0, 590).pos).toEqual([6, 4]);
});

test("a moving target finishes its step before the spear push, or recoils in place at a wall", () => {
  const file = golden("spear-v-gladius");
  const turn = file.turns[0];
  if (!turn) throw new Error("Missing test turn");
  file.initial_state.gladiators[0].pos = [6, 11];
  file.initial_state.gladiators[1].pos = [6, 12];
  turn.moves.B = { type: "move", dir: "E" };
  turn.state.gladiators[0].pos = [6, 11];
  turn.state.gladiators[1].pos = [7, 12];
  turn.events = [
    { kind: "moved", turn: 1, side: "B", dest: [7, 12] },
    { kind: "attack_hit", turn: 1, side: "A", target: "B" },
    { kind: "push_blocked", turn: 1, side: "B", direction: "S" },
  ];
  const wall = beat(compileTimeline(file).scenes, 1).B;
  expect(sampleMotion(wall, 0, 400)).toMatchObject({
    pos: [7, 12],
    animation: "knockback",
    impact: { kind: "wall" },
  });
  file.initial_state.gladiators[0].pos = [6, 10];
  file.initial_state.gladiators[1].pos = [6, 11];
  turn.state.gladiators[0].pos = [6, 10];
  turn.events[0] = { kind: "moved", turn: 1, side: "B", dest: [7, 11] };
  turn.events[2] = { kind: "pushed", turn: 1, side: "B", origin: [7, 11], dest: [7, 12] };
  const pushed = beat(compileTimeline(file).scenes, 1).B;
  expect(sampleMotion(pushed, 0, 300).pos).toEqual([7, 11]);
  expect(sampleMotion(pushed, 0, 400).pos).toEqual([7, 11.5]);
  expect(sampleMotion(pushed, 0, 590).pos).toEqual([7, 12]);
});

test("a knockout stops on the fallen pose and never plays recovery", () => {
  const { B } = beat(hostile, 97);
  expect(sampleMotion(B, 96, 405).animation).toBe("knockback");
  expect(sampleMotion(B, 96, 560).animation).toBe("knockout");
  const last = hostile.at(-1);
  if (!last) throw new Error("Missing final snapshot");
  expect(restingPose(last, 1, false).animation).toBe("knockout");
});

test("every golden animation reaches its recorded tile and samples deterministically", () => {
  for (const name of readdirSync("../tests/engine/golden").filter((n) => n.endsWith(".json.gz"))) {
    const { scenes } = compileTimeline(golden(name.slice(0, -8)));
    for (let turn = 1; turn < scenes.length; turn++) {
      const { A, B } = beat(scenes, turn);
      for (const track of [A, B]) {
        const pose = sampleMotion(track, turn - 1, 303);
        const end = sampleMotion(track, turn - 1, BEAT_MS);
        expect(end.pos).toEqual(track.to);
        expect(sampleMotion(track, turn - 1, 303)).toEqual(pose);
      }
    }
  }
});
