/** Plain first versions. Person B restyles them; keep the props (docs/plans/webapp-split.md). */
import type { Bracket, BracketRound, Match, OwnMatch, Series, StandingRow } from "../api";
import { Empty, Table, type Column } from "./basics";
import { Confetti, Laurel } from "./game";

/** Nobody wears a laurel before scoring: at the start of round one everyone is level. */
export function Place({ row }: { row: StandingRow }) {
  return row.points > 0 ? <Laurel rank={row.rank} /> : <>{row.rank}</>;
}

const COLUMNS: Column<StandingRow>[] = [
  { title: "Place", short: "#", cell: (row) => <Place row={row} />, number: true },
  { title: "Team", cell: (row) => row.team },
  { title: "Points", short: "Pts", cell: (row) => row.points, number: true },
  { title: "Health", short: "HP", cell: (row) => row.health, number: true },
  { title: "Won", short: "W", cell: (row) => row.wins, number: true },
  { title: "Drawn", short: "D", cell: (row) => row.draws, number: true },
  { title: "Lost", short: "L", cell: (row) => row.losses, number: true },
];

export function StandingsTable(props: { caption: string; rows: StandingRow[]; large?: boolean }) {
  return <Table {...props} columns={COLUMNS} rowKey={(row) => row.team} />;
}

const ROUNDS: Record<BracketRound, string> = {
  "last-16": "Last-16 series",
  quarter: "Quarter-final",
  semi: "Semi-final",
  final: "Final",
};

/** `quarter-2` becomes "Quarter-final 2". */
export function seriesTitle(id: string): string {
  const found = /^(.+?)(?:-(\d))?$/.exec(id);
  const title = ROUNDS[found?.[1] as BracketRound] as string | undefined;
  return [title ?? id, title && found?.[2]].filter(Boolean).join(" ");
}

const DECIDED: Partial<Record<NonNullable<Series["decided_by"]>, string>> = {
  round_one: "Level: the better round 1 result goes through",
  walkover: "The other team is out",
};

/** One column per round. Never says how many games were played: that gives away the winner. */
export function BracketView(props: { bracket: Bracket; large?: boolean }) {
  const { series, champion } = props.bracket;
  const rounds = [...new Set(series.map((one) => one.round))];
  return (
    <div class={props.large ? "bracket bracket-large" : "bracket"}>
      {rounds.map((round) => (
        <div key={round} class="bracket-round">
          {series
            .filter((one) => one.round === round)
            .map((one) => (
              <section key={one.id}>
                <h3>{seriesTitle(one.id)}</h3>
                {!props.large && <small>Best of 3</small>}
                {one.teams.map((team, seat) => (
                  <p key={seat} class={team !== null && team === one.winner ? "winner" : undefined}>
                    <span>{team ?? "To be decided"}</span>
                    {team !== null && <b>{one.wins[team] ?? 0}</b>}
                    {team !== null && team === one.winner && (
                      <span class="visually-hidden">(winner)</span>
                    )}
                  </p>
                ))}
                {one.decided_by && DECIDED[one.decided_by] && (
                  <small>{DECIDED[one.decided_by]}</small>
                )}
                {!props.large && one.games.length > 0 && (
                  <details>
                    <summary>Revealed games</summary>
                    <MatchList matches={one.games} />
                  </details>
                )}
              </section>
            ))}
        </div>
      ))}
      {champion !== null && !props.large && (
        <p class="bracket-champion" key={champion}>
          <Confetti /> <Laurel rank={1} /> Champion: <strong>{champion}</strong>
        </p>
      )}
    </div>
  );
}

export function outcome(match: Match & Partial<Pick<OwnMatch, "my_failures">>): string {
  if (match.awarded)
    return `${match[match.awarded]} won by organiser ruling: the other bot did not start`;
  if (match.result === null) return match.my_failures?.length ? "Match failed" : "Not finished";
  if (match.result.reason === "double_forfeit") return "Both bots forfeited";
  if (match.result.winner === null) return "Tie";
  const winner = match[match.result.winner];
  return match.result.reason === "forfeit" ? `${winner} won by forfeit` : `${winner} won`;
}

export function BotDiagnostics({
  my_bot,
  my_failures,
}: Partial<Pick<OwnMatch, "my_bot" | "my_failures">>) {
  return (
    <>
      {my_bot && (
        <p>
          Your bot · Timeouts {my_bot.timeout} · Crashes {my_bot.crash} · Invalid actions{" "}
          {my_bot.invalid} · Illegal moves {my_bot.illegal}
        </p>
      )}
      {!!my_failures?.length && (
        <ul aria-label="Your bot failures">
          {my_failures.map((failure, index) => (
            <li key={index}>
              {failure.kind.replaceAll("_", " ")}
              {failure.turn != null && ` · turn ${failure.turn}`}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function MatchList(props: { matches: Match[]; large?: boolean }) {
  if (props.matches.length === 0) return <Empty>No matches yet.</Empty>;
  return (
    <ul class={props.large ? "matches matches-large" : "matches"}>
      {props.matches.map((match) => {
        const text = `${match.A} against ${match.B}: ${outcome(match)}`;
        const link = `/match?id=${encodeURIComponent(match.id)}`;
        return (
          <li key={match.id}>
            {match.has_replay ? <a href={link}>{text}</a> : <>{text} · Replay unavailable</>}
            {match.result && <span class="match-turns"> · {match.result.turn} turns</span>}
          </li>
        );
      })}
    </ul>
  );
}
