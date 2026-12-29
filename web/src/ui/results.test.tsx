import { render } from "preact";
import { expect, test } from "vitest";
import type { Series } from "../api";
import { BracketView, seriesTitle } from "./results";

const open: Series = {
  id: "semi-1",
  round: "semi",
  teams: ["Maximus", "Crixus"],
  wins: { Maximus: 1, Crixus: 0 },
  winner: null,
  decided_by: null,
  games: [],
};

test("series have names people use", () => {
  expect(["last-16-3", "quarter-2", "semi-1", "final"].map(seriesTitle)).toEqual([
    "Last-16 series 3",
    "Quarter-final 2",
    "Semi-final 1",
    "Final",
  ]);
});

test("the bracket shows its rounds and gives no undecided team away", () => {
  const page = document.createElement("div");
  const final: Series = { ...open, id: "final", round: "final", teams: [null, null], wins: {} };
  const out: Series = { ...open, id: "semi-2", winner: "Crixus", decided_by: "walkover" };
  render(<BracketView bracket={{ series: [open, out, final], champion: null }} />, page);
  expect(page.querySelectorAll(".bracket-round")).toHaveLength(2);
  const [first, second, last] = [...page.querySelectorAll("section")].map((s) => s.textContent);
  expect(first).not.toContain("winner");
  expect(second).toContain("The other team is out");
  expect(page.querySelector(".winner")?.textContent).toMatch(/^Crixus.*\(winner\)$/);
  expect(last).toBe("FinalBest of 3To be decidedTo be decided");
});

test("a revised draw replaces revealed games and champion text", () => {
  const page = document.createElement("div");
  const game = {
    id: "released",
    A: "Maximus",
    B: "Crixus",
    result: { winner: null, reason: "tie", turn: 200, hp: [12, 12] },
    weapons: null,
    has_replay: true,
    awarded: null,
  } satisfies Series["games"][number];
  render(
    <BracketView bracket={{ series: [{ ...open, games: [game] }], champion: "Maximus" }} />,
    page,
  );
  expect(page.querySelector('a[href="/match?id=released"]')?.textContent).toContain("Tie");
  expect(page.textContent).toContain("Champion: Maximus");

  render(<BracketView bracket={{ series: [open], champion: null }} />, page);
  expect(page.querySelector("a")).toBeNull();
  expect(page.textContent).not.toContain("Champion");
});
