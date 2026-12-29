import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { BEAT_MS, Playback } from "./playback";

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

function player(total = 3, loaded = total, loop = false) {
  const display = { paint: vi.fn(), playing: vi.fn(), emit: vi.fn() };
  const clock = new Playback(display, loop);
  clock.load(total, loaded);
  return { clock, ...display };
}

test("pause freezes a partial beat and changing speed preserves elapsed time", () => {
  const { clock, paint, emit } = player();
  clock.play();
  vi.advanceTimersByTime(200);
  expect(paint.mock.calls.length).toBeGreaterThan(2);
  clock.pause();
  const painted = paint.mock.calls.length;
  vi.advanceTimersByTime(800);
  expect(paint).toHaveBeenCalledTimes(painted);
  clock.play();
  vi.advanceTimersByTime(100);
  clock.setSpeed(2);
  vi.advanceTimersByTime(149);
  expect(emit).not.toHaveBeenCalled();
  vi.advanceTimersByTime(1);
  expect(emit).toHaveBeenCalledWith("turn", 1, 3);
  clock.pause();
  expect(vi.getTimerCount()).toBe(0);
});

test("a seek cancels the old animation and starts a fresh beat", () => {
  const { clock, paint, emit } = player();
  clock.play();
  vi.advanceTimersByTime(480);
  clock.seek(2);
  expect(paint).toHaveBeenLastCalledWith(2, 0);
  vi.advanceTimersByTime(599);
  expect(emit).toHaveBeenCalledTimes(1);
  vi.advanceTimersByTime(1);
  expect(emit).toHaveBeenLastCalledWith("end", 3, 3);
  expect(vi.getTimerCount()).toBe(0);
});

test("streaming stops rendering at the buffer edge and waits a whole beat on resume", () => {
  const { clock, paint, emit } = player(2, 1);
  clock.play();
  vi.advanceTimersByTime(BEAT_MS);
  expect(vi.getTimerCount()).toBe(0);
  const count = paint.mock.calls.length;
  vi.advanceTimersByTime(4000);
  expect(paint).toHaveBeenCalledTimes(count);
  clock.append(2);
  vi.advanceTimersByTime(599);
  expect(emit).toHaveBeenCalledTimes(1);
  vi.advanceTimersByTime(1);
  expect(emit).toHaveBeenLastCalledWith("end", 2, 2);
});

test("thumbnail turn events follow the displayed frame through the loop", () => {
  const { clock, paint, emit } = player(2, 2, true);
  vi.advanceTimersByTime(2 * BEAT_MS);
  expect(paint).toHaveBeenLastCalledWith(2, 0);
  expect(emit).toHaveBeenLastCalledWith("turn", 2, 2);
  vi.advanceTimersByTime(BEAT_MS);
  expect(paint).toHaveBeenLastCalledWith(0, 0);
  expect(emit).toHaveBeenLastCalledWith("turn", 0, 2);
  clock.pause();
});
