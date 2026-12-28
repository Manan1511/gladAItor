import "../../styles/roman.css";
import "./tv.css";
import { useEffect } from "preact/hooks";
import { api, useLive, type Stage, type StageMatch, type Standings } from "../../api";
import { keepReplays } from "../../stage/replays";
import { useStage, type Moment } from "../../stage/clock";
import { PasswordForm } from "../../stage/PasswordForm";
import { StageReplay } from "../../stage/StageReplay";
import {
  Banner,
  BracketView,
  Confetti,
  Laurel,
  Panel,
  SERIES,
  StandingsTable,
  Table,
  WeaponIcon,
} from "../../ui";
import { start } from "../start";
import { ending } from "./words";

/** Rows that fit on a screen and can be read from the back of the hall. */
const ROWS = 10;

function TvPage() {
  const { stage, moment, now, error } = useStage();
  const standings = useLive(api.standings).data;

  useEffect(() => {
    const wanted = [stage?.match, stage?.next].filter((match) => match?.has_replay);
    if (stage) keepReplays(wanted.map((match) => match?.id ?? ""));
  }, [stage]);

  if (error && (error.status === 401 || error.status === 403)) {
    return (
      <main class="roman tv tv-setup">
        <PasswordForm
          title="Set up this screen"
          note="This screen will only be able to show the stage. Press F11 for full screen."
          signIn={api.signInScreen}
        />
      </main>
    );
  }
  // Problems stay off the big screen: it keeps what it has and tries again by itself.
  if (!stage || !moment) return <Waiting />;
  return (
    <main class="roman tv">
      <SceneView stage={stage} moment={moment} now={now} standings={standings} />
    </main>
  );
}

function Waiting() {
  return (
    <main class="roman tv">
      <Title>The games begin soon</Title>
    </main>
  );
}

function Title(props: { children: string }) {
  return <h1>{props.children}</h1>;
}

function SceneView(props: {
  stage: Stage;
  moment: Moment;
  now: () => Moment | null;
  standings: Standings | null;
}) {
  const { stage, moment, now, standings } = props;
  const { match } = stage;
  const bracket = standings?.bracket;
  if (moment.scene === "bracket" && bracket) {
    return (
      <>
        <Title>The bracket</Title>
        <Panel>
          <BracketView bracket={bracket} large />
        </Panel>
      </>
    );
  }
  if (moment.scene === "champion" && bracket?.champion) {
    return (
      <>
        <Confetti />
        <Title>Champion of the arena</Title>
        <p class="tv-crown">
          <Laurel rank={1} /> {bracket.champion}
        </p>
      </>
    );
  }
  if (match && moment.scene === "intro") return <Intro match={match} />;
  if (match && moment.scene === "match") {
    return <StageReplay key={match.id} match={match} stage={stage} now={now} />;
  }
  if (match && moment.scene === "result") return <Result match={match} />;
  if (match && moment.scene === "idle") {
    return (
      <div class="tv-pair">
        <StageReplay key={match.id} match={match} stage={stage} now={now} />
        <Leaders standings={standings} />
      </div>
    );
  }
  if (moment.scene === "standings") return <Table10 standings={standings} />;
  return <Title>The games begin soon</Title>;
}

function Occasion({ match }: { match: StageMatch }) {
  const series = SERIES.find(([name]) => name === match.series);
  return <Title>{series ? `${series[1]}, best of 3` : "Next in the arena"}</Title>;
}

function Intro({ match }: { match: StageMatch }) {
  return (
    <>
      <Occasion match={match} />
      <div class="tv-duel">
        {(["A", "B"] as const).map((side) => (
          <div key={side} class="tv-fighter">
            <Banner name={match[side]} side={side} large />
            {match.weapons && <WeaponIcon loadout={match.weapons[side]} />}
          </div>
        ))}
      </div>
    </>
  );
}

function Result({ match }: { match: StageMatch }) {
  const winner = match.result?.winner ?? null;
  return (
    <>
      <Title>{winner === null ? "A draw" : "Victory"}</Title>
      <p class="tv-winner">
        {winner !== null ? (
          <Banner name={match[winner]} side={winner} large />
        ) : (
          <>
            <Banner name={match.A} side="A" large /> <Banner name={match.B} side="B" large />
          </>
        )}
      </p>
      <Panel>
        <p>{ending(match)}</p>
      </Panel>
    </>
  );
}

/** A narrow table, for beside a match. */
function Leaders({ standings }: { standings: Standings | null }) {
  const table = standings?.final ?? standings?.checkpoint;
  if (!table) return <Table10 standings={standings} />;
  return (
    <Panel>
      <Table
        caption={standings?.final ? "Final standings" : "Latest checkpoint"}
        rows={table.standings.slice(0, ROWS)}
        rowKey={(row) => row.team}
        columns={[
          { title: "Place", cell: (row) => <Laurel rank={row.rank} />, number: true },
          { title: "Team", cell: (row) => row.team },
          { title: "Points", cell: (row) => row.points, number: true },
        ]}
        large
      />
    </Panel>
  );
}

/** The final as far as it is revealed, or else the newest table there is. */
function Table10({ standings }: { standings: Standings | null }) {
  if (!standings) return null;
  const table = standings.final ?? standings.checkpoint;
  if (table) {
    return (
      <Panel>
        <StandingsTable
          caption={standings.final ? "Final standings" : "Latest checkpoint"}
          rows={table.standings.slice(0, ROWS)}
          large
        />
      </Panel>
    );
  }
  if (standings.elo.length === 0) return <Title>The games begin soon</Title>;
  return (
    <Panel>
      <Table
        caption="Practice ratings"
        rows={standings.elo.slice(0, ROWS)}
        rowKey={(row) => row.name}
        columns={[
          { title: "Place", cell: (row) => <Laurel rank={row.rank} />, number: true },
          { title: "Team", cell: (row) => row.name },
          { title: "Rating", cell: (row) => Math.round(row.elo), number: true },
        ]}
        large
      />
    </Panel>
  );
}

start(TvPage);
