import { render } from "preact";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Stage, StageMatch } from "../api";
import { BEAT_MS } from "../viewer";
import { project } from "./clock";
import { api } from "../api";
import { StageReplay } from "./StageReplay";

import { live } from "../viewer/replay/fixture";
vi.mock("../viewer/render/arena", () => ({ createArena: () => vi.fn() }));
const sample = live(50);
vi.mock("./replays", () => ({ getReplay: () => Promise.resolve(sample) }));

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
  streamed: false,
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
  vi.restoreAllMocks();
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

test("a device that streams gets the match in pieces and stays on the beat", async () => {
  let played = 14; // what the server has given out
  const ask = vi.spyOn(api, "stageTurns").mockImplementation((_match, after) =>
    Promise.resolve({
      ...(after === 0 && { start: sample }),
      turns: sample.turns.slice(after, played),
    }),
  );
  await show({ ...base, streamed: true });
  await wait(1.8);
  expect(text()).toContain("Turn 12 of 50");
  await wait(4); // the line is slow: it waits at the last turn it has
  expect(text()).toContain("Turn 14 of 50");
  played = 30;
  await wait(6); // the clock says 22.05
  expect(text()).toContain("Turn 22 of 50");
  render(null, place);
  const asked = ask.mock.calls.length;
  await wait(20);
  expect(ask).toHaveBeenCalledTimes(asked);
});

test.each([true, false])(
  "a late stream catches up after a rejected batch (playing %s)",
  async (playing) => {
    const ask = vi
      .spyOn(api, "stageTurns")
      .mockResolvedValueOnce({ start: sample, turns: sample.turns.slice(0, 2) })
      .mockResolvedValueOnce({ turns: [sample.turns[4]] })
      .mockResolvedValue({ turns: sample.turns.slice(2, 30) });
    await show({ ...base, streamed: true, playing });
    expect(text()).toContain("Turn 2 of 50");
    await wait(3);
    expect(text()).toContain("Turn 2 of 50");
    await wait(3);
    expect(ask.mock.calls).toEqual([
      ["m", 0],
      ["m", 2],
      ["m", 2],
    ]);
    expect(text()).toContain(playing ? "Turn 16 of 50" : "Turn 10 of 50");
    await wait(2);
    expect(text()).toContain(playing ? "Turn 18 of 50" : "Turn 10 of 50");
  },
);

test("live fights animate new turns without showing a final turn count", async () => {
  vi.spyOn(Math, "random").mockReturnValue(0.999);
  const ask = vi
    .spyOn(api, "stageTurns")
    .mockResolvedValueOnce({ start: sample, turns: sample.turns.slice(0, 2) })
    .mockResolvedValueOnce({ turns: sample.turns.slice(2, 3) })
    .mockResolvedValue({ turns: [] });
  await show({ ...base, streamed: true, live: true, turns: 0 });
  expect(text()).toContain("Turn 2.");
  await wait(0.5);
  expect(text()).toContain("Turn 2.");
  await wait(3);
  expect(text()).toContain("Turn 3.");
  expect(ask).toHaveBeenLastCalledWith("m", 3);
});
