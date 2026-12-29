import { expect, test } from "vitest";
import type { Stage } from "../api";
import { BEAT_MS } from "../viewer";
import { project } from "./clock";

const BEAT = BEAT_MS / 1000;
const stage: Stage = {
  scene: "match",
  match: null,
  turns: 100,
  turn: 10,
  match_seconds: 100 * BEAT + 2,
  playing: true,
  speed: 2,
  ends_in: (90 * BEAT + 2) / 2,
  next: null,
  streamed: false,
};

test("a match goes on without the server, up to its result", () => {
  expect(project(stage, 5 * BEAT).turn).toBeCloseTo(20);
  expect(project(stage, 45 * BEAT + 0.5)).toEqual({ scene: "match", turn: 100 });
  expect(project(stage, 999)).toEqual({ scene: "result", turn: 100 });
});

test("a paused match stays where it is", () => {
  const paused = { ...stage, playing: false, ends_in: null };
  expect(project(paused, 999)).toEqual({ scene: "match", turn: 10 });
});

test("the match starts after its introduction even if the line is down", () => {
  const intro: Stage = { ...stage, scene: "intro", turn: 0, ends_in: 6 };
  expect(project(intro, 5)).toEqual({ scene: "intro", turn: 0 });
  expect(project(intro, 6 + 10 * BEAT).scene).toBe("match");
  expect(project(intro, 6 + 10 * BEAT).turn).toBeCloseTo(20);
  expect(project(intro, 999).scene).toBe("result");
});

test("nothing moves on from a scene without an end", () => {
  const standings: Stage = { ...stage, scene: "standings", turn: 0, ends_in: null };
  expect(project(standings, 999)).toEqual({ scene: "standings", turn: 0 });
});
