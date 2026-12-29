import { afterEach, expect, test, vi } from "vitest";
import { rememberEntrance, takeEntrance } from "./entrance";

const team = { role: "team", team: "Maximus" } as const;

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

test("the entrance plays once for the verified team", () => {
  rememberEntrance(team);
  expect(takeEntrance(team)).toBe(true);
  expect(takeEntrance(team)).toBe(false);
});

test("an unmatched or expired request cannot be used on another reload", () => {
  rememberEntrance(team);
  expect(takeEntrance({ role: "screen", team: null })).toBe(false);
  expect(takeEntrance(team)).toBe(false);

  vi.useFakeTimers();
  rememberEntrance(team);
  vi.advanceTimersByTime(60_001);
  expect(takeEntrance(team)).toBe(false);
});

test("blocked storage allows normal entry", () => {
  const denied = () => {
    throw new Error("storage denied");
  };
  vi.stubGlobal("sessionStorage", { getItem: denied, setItem: denied });
  expect(() => {
    rememberEntrance(team);
  }).not.toThrow();
  expect(takeEntrance(team)).toBe(false);
});
