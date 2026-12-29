import type { Match, MatchResult, StageMatch, Standings } from "../../api";
import { seriesTitle } from "../../ui";

const REASONS: Record<MatchResult["reason"], string> = {
  knockout: "by knockout",
  double_knockout: "in a double knockout",
  timeout_hp: "with more health left when time ran out",
  tiebreak_damage: "with more damage dealt when time ran out",
  tie: "with nothing between them",
  forfeit: "because the other gladiator could not go on",
  double_forfeit: "because neither gladiator could go on",
};

/** How a match ended, as a sentence. */
export function ending(match: Match): string {
  if (!match.result) return "This match did not finish.";
  const { reason, turn, hp } = match.result;
  return `It ended ${REASONS[reason]}, on turn ${turn}. Health left: ${match.A} ${hp[0]}, ${match.B} ${hp[1]}.`;
}

/** What a match is for, as a title. */
export function occasion(match: StageMatch, standings: Standings | null): string {
  if (match.series !== null) return `${seriesTitle(match.series)}, best of 3`;
  if (match.kind !== "round_one") return "Next in the arena";
  const of = standings?.round_one ? ` of ${standings.round_one.total}` : "";
  return `Round 1, match ${match.number}${of}`;
}

/** How far round one is, as a title. */
export function progress(first: NonNullable<Standings["round_one"]>): string {
  if (first.played === 0) return "Round 1: all equal";
  if (first.played === first.total) return "Round 1 is over";
  return `Round 1: ${first.played} of ${first.total} matches`;
}
