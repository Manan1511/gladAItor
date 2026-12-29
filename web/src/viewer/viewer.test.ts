import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { BEAT_MS, mountViewer } from ".";

import { golden, live } from "./replay/fixture";
vi.mock("./render/arena", () => ({ createArena: () => vi.fn() }));
const replay = live(3);

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

test("it waits, plays on the beat and says when it ends", async () => {
  const place = document.createElement("div");
  const viewer = mountViewer(place, { mode: "tv" });
  const turns: number[] = [];
  const ended = vi.fn();
  viewer.on("turn", ({ turn }) => turns.push(turn));
  viewer.on("end", ended);
  await viewer.load(replay, { A: "<b>red</b>", B: "blue" });
  vi.advanceTimersByTime(BEAT_MS * 10);
  expect(turns).toEqual([]);
  expect(place.querySelector("b")).toBeNull(); // names are text

  viewer.play();
  viewer.setSpeed(2);
  vi.advanceTimersByTime(BEAT_MS);
  expect(turns).toEqual([1, 2]);
  vi.advanceTimersByTime(BEAT_MS);
  expect(turns).toEqual([1, 2, 3]);
  expect(ended).toHaveBeenCalledOnce();
  viewer.destroy();
  expect(place.childElementCount).toBe(0);
});

test("a live match waits for turns that have not arrived", async () => {
  const place = document.createElement("div");
  const viewer = mountViewer(place, { mode: "tv" });
  const turns: number[] = [];
  const ended = vi.fn();
  viewer.on("turn", ({ turn }) => turns.push(turn));
  viewer.on("end", ended);
  await viewer.load({ ...replay, turns: replay.turns.slice(0, 1), total: 3 });
  viewer.play();
  vi.advanceTimersByTime(BEAT_MS * 5);
  expect(turns).toEqual([1]);
  expect(place.textContent).toContain("Turn 1 of 3");
  viewer.append(replay.turns.slice(1));
  expect(ended).not.toHaveBeenCalled();
  vi.advanceTimersByTime(BEAT_MS * 2);
  expect(turns).toEqual([1, 2, 3]);
  expect(ended).toHaveBeenCalledOnce();
});

test("seeking keeps it playing and stays inside the match", async () => {
  const viewer = mountViewer(document.createElement("div"), { mode: "full" });
  const turns: number[] = [];
  viewer.on("turn", ({ turn }) => turns.push(turn));
  await viewer.load(replay);
  viewer.seek(-4);
  viewer.play();
  viewer.seek(2);
  vi.advanceTimersByTime(BEAT_MS);
  expect(turns).toEqual([0, 2, 3]);
  viewer.seek(99);
  expect(turns.at(-1)).toBe(3);
});

test("manual stepping pauses, clamps to loaded turns and unlocks as the stream grows", async () => {
  const host = document.createElement("div");
  const viewer = mountViewer(host, { mode: "full" });
  await viewer.load({ ...replay, turns: replay.turns.slice(0, 2) });
  const [play, previous, next] = host.querySelectorAll("button");
  const jump = host.querySelector<HTMLInputElement>("input[type=number]");
  if (!play || !previous || !next || !jump) throw new Error("Missing replay controls");
  expect(previous.disabled).toBe(true);
  play.click();
  next.click();
  vi.advanceTimersByTime(2 * BEAT_MS);
  expect(jump.value).toBe("1");
  expect(play.textContent).toBe("Play");
  jump.value = "99";
  jump.dispatchEvent(new Event("change"));
  expect(jump.value).toBe("2");
  expect(next.disabled).toBe(true);
  viewer.append(replay.turns.slice(2));
  expect(next.disabled).toBe(false);
  previous.click();
  expect(jump.value).toBe("1");
  viewer.destroy();
});

test("result is hidden until the final full-view snapshot and vanishes on rewind", async () => {
  const host = document.createElement("div");
  const viewer = mountViewer(host, { mode: "full" });
  const match = golden("forfeit");
  await viewer.load(match, { A: "Red", B: "Blue" });
  expect(host.textContent).not.toContain("wins!");
  viewer.seek(match.turns.length);
  expect(host.textContent).toContain("Red wins! - Forfeit");
  viewer.seek(0);
  expect(host.textContent).not.toContain("wins!");
  viewer.destroy();
});

test("the TV page owns its controls and result", async () => {
  const host = document.createElement("div");
  const viewer = mountViewer(host, { mode: "tv" });
  const match = golden("forfeit");
  await viewer.load(match);
  viewer.seek(match.turns.length);
  expect(host.querySelector("button")).toBeNull();
  expect(host.textContent).not.toContain("wins!");
  viewer.destroy();
});

test("a thumbnail shows the last frame, loops without ending and releases its timers", async () => {
  const host = document.createElement("div");
  const viewer = mountViewer(host, { mode: "thumbnail" });
  const ended = vi.fn();
  viewer.on("end", ended);
  await viewer.load(replay);
  expect(host.querySelector("button")).toBeNull();
  vi.advanceTimersByTime(3 * BEAT_MS);
  expect(host.textContent).toContain("Turn 3 of 3");
  vi.advanceTimersByTime(BEAT_MS);
  expect(host.textContent).toContain("Turn 0 of 3");
  vi.advanceTimersByTime(BEAT_MS);
  expect(host.textContent).toContain("Turn 1 of 3");
  expect(ended).not.toHaveBeenCalled();
  viewer.destroy();
  expect(vi.getTimerCount()).toBe(0);
  expect(host.childElementCount).toBe(0);
});

test.each(["tie", "double_forfeit", "double_knockout"] as const)(
  "a %s ends as a draw",
  async (reason) => {
    const host = document.createElement("div");
    const viewer = mountViewer(host, { mode: "full" });
    const file = golden("forfeit");
    const immediate = reason === "double_forfeit";
    if (immediate) {
      file.turns = [];
      file.forfeit = { sides: ["A", "B"], after_turn: 0, reason: "crash" };
    } else {
      delete file.forfeit;
      const last = file.turns.at(-1);
      if (!last) throw new Error("Missing final turn");
      for (const f of last.state.gladiators) f.hp = reason === "tie" ? 20 : 0;
    }
    const [a, b] = (file.turns.at(-1)?.state ?? file.initial_state).gladiators;
    file.result = { winner: null, reason, turn: file.turns.length, hp: [a.hp, b.hp] };
    await viewer.load(file);
    if (immediate) expect(host.querySelector("button")?.disabled).toBe(true);
    else viewer.seek(file.result.turn);
    expect(host.textContent).toContain("Draw - ");
    expect(host.textContent).not.toContain("wins!");
    viewer.destroy();
  },
);
