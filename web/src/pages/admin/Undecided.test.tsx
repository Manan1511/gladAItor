import { render } from "preact";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api, type UndecidedMatch } from "../../api";
import { Undecided } from "./Undecided";

const match: UndecidedMatch = {
  id: "m1",
  A: "Maximus",
  B: "Crixus",
  weapons: null,
  result: null,
  awarded: "A",
  has_replay: false,
  kind: "round_one",
  label: null,
  job: "j1",
  series: null,
  stats: null,
  failures: [{ side: "B", kind: "WorkerExitedError", message: "gone" }],
  refusal: null,
};
let page: HTMLElement;
const titles = () => [...page.querySelectorAll("li button")].map((b) => b.textContent);

async function show(...matches: UndecidedMatch[]) {
  await act(() => {
    render(<Undecided matches={matches} reload={() => undefined} />, page);
  });
}

beforeEach(() => {
  page = document.createElement("div");
  document.body.append(page);
});
afterEach(() => {
  page.remove();
  vi.restoreAllMocks();
});

test("a win is only confirmed after the organiser agrees twice", async () => {
  const rule = vi.spyOn(api, "rule").mockResolvedValue({ ok: true });
  await show(match);
  expect(page.textContent).toContain("Crixus's bot did not start, so Maximus would win.");
  expect(titles()).toEqual(["Maximus wins", "Play it again", "No points"]);
  await act(() => {
    page.querySelector<HTMLButtonElement>("li button")?.click();
  });
  expect(rule).not.toHaveBeenCalled();
  const confirm = [...page.querySelectorAll<HTMLButtonElement>("dialog button")].find(
    (button) => button.textContent === "Maximus wins",
  );
  await act(() => {
    confirm?.click();
  });
  expect(rule).toHaveBeenCalledExactlyOnceWith("m1", "win");
});

test("nobody is offered a win when both bots failed, and a match being settled has no buttons", async () => {
  await show({ ...match, awarded: null }, { ...match, id: "m2", refusal: "being settled now" });
  expect(titles()).toEqual(["Play it again", "No points"]);
  expect(page.textContent).toContain("being settled now");
  await show();
  expect(page.textContent).toBe("");
});
