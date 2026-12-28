import { render } from "preact";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Stage, StageMatch } from "../api";
import { BEAT_MS } from "../viewer";
import { project } from "./clock";
import { StageReplay } from "./StageReplay";

vi.mock("./replays", () => ({
  getReplay: () =>
    Promise.resolve({
      loadouts: { A: { weapon: "axe" }, B: { weapon: "spear" } },
      turns: Array.from({ length: 50 }, () => null),
    }),
}));

const match = { id: "m", A: "red", B: "blue", has_replay: true } as StageMatch;
const base: Stage = {
  scene: "match",
  match,
  turns: 50,
  turn: 10.25,
  match_seconds: 32,
  playing: true,
  speed: 1,
  ends_in: 25,
  next: null,
};

let place: HTMLElement;
beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  place = document.createElement("div");
});
afterEach(() => {
  render(null, place);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

async function show(stage: Stage) {
  const heard = performance.now();
  const now = () => project(stage, (performance.now() - heard) / 1000);
  await act(() => {
    render(<StageReplay match={match} stage={stage} now={now} />, place);
  });
  await wait(0);
}
const wait = (beats: number) =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(beats * BEAT_MS);
  });
const text = () => place.textContent;

test("a screen that opens in mid-match joins on the beat", async () => {
  await show(base);
  expect(text()).toContain("Turn 11 of 50");
  await wait(1.7); // the clock says 11.95
  expect(text()).toContain("Turn 11 of 50");
  await wait(0.1); // 12.05
  expect(text()).toContain("Turn 12 of 50");
});

test("it follows a pause, a new speed and a restart", async () => {
  await show(base);
  await show({ ...base, turn: 20.6, playing: false, ends_in: null });
  await wait(30);
  expect(text()).toContain("Turn 20 of 50");
  await show({ ...base, turn: 20.6, speed: 2 });
  await wait(5);
  expect(text()).toContain("Turn 30 of 50");
  await show({ ...base, turn: 0 });
  expect(text()).toContain("Turn 0 of 50");
});

test("an answer that changes nothing does not make it jump", async () => {
  await show(base);
  await wait(1.8);
  await show({ ...base, turn: 12.05 });
  expect(text()).toContain("Turn 12 of 50");
});
