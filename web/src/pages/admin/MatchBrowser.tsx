import { useState } from "preact/hooks";
import type { AdminMatch, BotHealth } from "../../api";
import { Button, Empty, Field, SERIES, Table, Tabs, WeaponIcon, outcome } from "../../ui";

const PAGE = 25;
const KINDS = [
  { name: "all", title: "All" },
  { name: "practice", title: "Practice" },
  { name: "checkpoint", title: "Checkpoint" },
  { name: "final", title: "Final" },
  { name: "bracket", title: "Bracket" },
];

function troubles(health: BotHealth | undefined): number {
  return health ? health.timeout + health.crash + health.invalid + health.illegal : 0;
}

export function MatchBrowser(props: {
  matches: AdminMatch[];
  onPlay: (match: AdminMatch) => void;
  onAdd: (match: AdminMatch) => void;
  onPreview: (match: AdminMatch) => void;
}) {
  const [kind, setKind] = useState("all");
  const [team, setTeam] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const wanted = team.trim().toLowerCase();
  const found = props.matches.filter(
    (match) =>
      (kind === "all" || match.kind === kind) &&
      `${match.A} ${match.B}`.toLowerCase().includes(wanted),
  );
  // Newest first, but a bracket reads in the order it is played.
  if (kind !== "bracket") found.reverse();

  return (
    <div class="stack">
      <Tabs
        label="Kind of match"
        tabs={KINDS}
        current={kind}
        onChange={(name) => {
          setKind(name);
          setLimit(PAGE);
        }}
      />
      <Field label="Find a team" value={team} onInput={setTeam} autocomplete="off" />
      {found.length === 0 ? (
        <Empty>No such matches.</Empty>
      ) : (
        <div class="table-wrap">
          <Table
            caption={`${Math.min(limit, found.length)} of ${found.length} matches`}
            rows={found.slice(0, limit)}
            rowKey={(match) => match.id}
            columns={[
              {
                title: "From",
                cell: (match) =>
                  SERIES.find(([name]) => name === match.series)?.[1] ?? match.label ?? match.kind,
              },
              ...(["A", "B"] as const).map((side) => ({
                title: side === "A" ? "Red" : "Blue",
                cell: (match: AdminMatch) => (
                  <>
                    {match[side]}
                    <br />
                    {match.weapons && <WeaponIcon loadout={match.weapons[side]} />}
                  </>
                ),
              })),
              { title: "Result", cell: outcome },
              { title: "Turns", cell: (match) => match.result?.turn ?? "", number: true },
              {
                title: "Bot errors",
                cell: (match) => troubles(match.stats?.A) + troubles(match.stats?.B),
                number: true,
              },
              {
                title: "Stage",
                cell: (match) =>
                  match.has_replay ? (
                    <div class="admin-row">
                      <Button
                        kind="main"
                        onClick={() => {
                          props.onPlay(match);
                        }}
                      >
                        Play now
                      </Button>
                      <Button
                        onClick={() => {
                          props.onAdd(match);
                        }}
                      >
                        Add
                      </Button>
                      <Button
                        onClick={() => {
                          props.onPreview(match);
                        }}
                      >
                        Preview
                      </Button>
                    </div>
                  ) : (
                    "No replay"
                  ),
              },
            ]}
          />
        </div>
      )}
      {found.length > limit && (
        <Button
          onClick={() => {
            setLimit(limit + PAGE);
          }}
        >
          Show more
        </Button>
      )}
    </div>
  );
}
