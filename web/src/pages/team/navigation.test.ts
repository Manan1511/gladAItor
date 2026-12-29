import { afterEach, expect, test, vi } from "vitest";
import { rememberEntrance, takeEntrance } from "./entrance";
import {
  clearRoomContext,
  publicReturn,
  restoreRoomContext,
  saveRoomContext,
  watchLiveHref,
} from "./navigation";

const context = { room: 2, roomOpen: true, hall: "checkpoint", arena: "bracket" } as const;
const signedIn = { role: "team", team: "Maximus" } as const;

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

test("the matching team restores its room, dialog and independent tabs", () => {
  saveRoomContext("Maximus", context);
  expect(restoreRoomContext("Maximus")).toEqual(context);
  expect(restoreRoomContext("Crixus")).toEqual({
    room: 0,
    roomOpen: false,
    hall: "practice",
    arena: "own",
  });
});

test("sign-out cleanup does not read or consume the animation marker", () => {
  rememberEntrance(signedIn);
  saveRoomContext("Maximus", context);
  clearRoomContext();
  expect(restoreRoomContext("Maximus").room).toBe(0);
  expect(takeEntrance(signedIn)).toBe(true);
});

test("invalid data and blocked storage restore the default room", () => {
  sessionStorage.setItem("gladaitor.room", '["Maximus",9,true,"bracket","own"]');
  expect(restoreRoomContext("Maximus").roomOpen).toBe(false);
  const deny = () => {
    throw new Error("Denied");
  };
  vi.stubGlobal("sessionStorage", { getItem: deny, setItem: deny, removeItem: deny });
  expect(restoreRoomContext("Maximus").room).toBe(0);
  expect(() => {
    saveRoomContext("Maximus", context);
    clearRoomContext();
  }).not.toThrow();
});

test("TV return accepts only public routes and falls back to the root", () => {
  for (const invalid of [
    null,
    "/admin",
    "/tv?setup",
    "https://example.org/standings",
    "//example.org",
    "/\\example.org",
    "/match",
    "/%2fexample.org",
  ]) {
    expect(publicReturn(invalid)).toBe("/");
  }
  expect(publicReturn("/standings?tab=round_one&extra=ignored")).toBe("/standings?tab=round_one");
  const match = "/match?id=game%2F42";
  const tv = new URL(watchLiveHref(match), "http://localhost");
  expect(publicReturn(tv.searchParams.get("return"))).toBe(match);
});
