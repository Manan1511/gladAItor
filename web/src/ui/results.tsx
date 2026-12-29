/** Plain first versions. Person B restyles them; keep the props (docs/plans/webapp-split.md). */
import type { Match, SeriesName, StandingRow, Standings } from "../api";
import { Empty, Table, type Column } from "./basics";
import { Banner, Laurel } from "./game";

const COLUMNS: Column<StandingRow>[] = [
  { title: "Place", cell: (row) => <Laurel rank={row.rank} />, number: true },
  { title: "Team", cell: (row) => row.team },
  { title: "Points", cell: (row) => row.points, number: true },
  { title: "Won", cell: (row) => row.wins, number: true },
  { title: "Drawn", cell: (row) => row.draws, number: true },
  { title: "Lost", cell: (row) => row.losses, number: true },
];

export function StandingsTable(props: { caption: string; rows: StandingRow[]; large?: boolean }) {
  return <Table {...props} columns={COLUMNS} rowKey={(row) => row.team} />;
}

const SERIES: [SeriesName, string][] = [
  ["semi-1", "First semi-final"],
  ["semi-2", "Second semi-final"],
  ["final", "Final"],
];

/** Says "best of 3" and never how many games were played in all: that gives away the winner. */
export function BracketView(props: {
  bracket: NonNullable<Standings["bracket"]>;
  large?: boolean;
}) {
  return (
    <div class={props.large ? "bracket bracket-large" : "bracket"}>
      {SERIES.map(([name, title]) => {
        const series = props.bracket.series[name];
        return (
          <section key={name}>
            <h3>{title}, best of 3</h3>
            {[series.high, series.low].map((team, seat) => (
              <p key={seat}>
                {team === null ? (
                  "To be decided"
                ) : (
                  <Banner name={team} side={seat === 0 ? "A" : "B"} />
                )}
                {team !== null && ` · ${series.wins[team] ?? 0} wins`}
                {team !== null && team === series.winner && " (winner)"}
              </p>
            ))}
            {series.games.length > 0 && (
              <MatchList matches={series.games} large={props.large ?? false} />
            )}
          </section>
        );
      })}
      {props.bracket.champion !== null && <p>Champion: {props.bracket.champion}</p>}
    </div>
  );
}

export function outcome(match: Match): string {
  if (match.result === null) return "Not finished";
  return match.result.winner === null ? "Tie" : `${match[match.result.winner]} won`;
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
