import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { BEAT_MS, mountViewer } from ".";

import { live } from "./replay/fixture";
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
