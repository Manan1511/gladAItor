import type { Match, MatchResult } from "../../api";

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
