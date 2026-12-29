import "../../styles/roman.css";
import "./tv.css";
import { useEffect, useState } from "preact/hooks";
import {
  api,
  useLive,
  type Stage,
  type StageMatch,
  type StandingRow,
  type Standings,
} from "../../api";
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
  Place,
  StandingsTable,
  Table,
  WeaponIcon,
} from "../../ui";
import { start } from "../start";
import { Controls } from "./Controls";
import { ending, occasion, progress } from "./words";

/** Rows that fit on a screen and can be read from the back of the hall. */
const ROWS = 10;
/** Every team should find itself after a round-one match, so that table has columns. */
const COLUMN = 11;

export function TvPage() {
  const { stage, moment, now } = useStage();
  const standings = useLive(api.standings).data;
  const [battleOnly, setBattleOnly] = useState(false);
  const toggleBattleOnly = () => {
    setBattleOnly((current) => !current);
  };

  useEffect(() => {
    // Public idle screens also load whole replays. Release each one and its
    // artwork when it rotates out, and never prefetch an unreleased match.
    const wanted = stage?.streamed && stage.scene !== "idle" ? [] : [stage?.match, stage?.next];
    keepReplays(wanted.flatMap((match) => (match?.has_replay ? [match.id] : [])));
  }, [stage]);

  // A screen that loads matches ahead of time survives a lost connection. Anyone may watch.
  if (stage?.streamed && !stage.live && new URLSearchParams(location.search).has("setup")) {
    return (
      <main class="roman tv tv-setup">
        <PasswordForm
          title="Set up this screen"
          note="This screen then keeps playing when the connection drops. It can only show the stage."
          signIn={api.signInScreen}
        />
      </main>
    );
  }
  // Problems stay off the big screen: it keeps what it has and tries again by itself.
  if (!stage || !moment) return <Waiting battleOnly={battleOnly} onToggle={toggleBattleOnly} />;
  return (
    <main class="roman tv">
      <SceneView
        stage={stage}
        moment={moment}
        now={now}
        standings={standings}
        battleOnly={battleOnly}
      />
      <Controls battleOnly={battleOnly} onToggle={toggleBattleOnly} />
    </main>
  );
}

function Waiting({ battleOnly, onToggle }: { battleOnly: boolean; onToggle: () => void }) {
  return (
    <main class="roman tv">
      <Title>The games begin soon</Title>
      <Controls battleOnly={battleOnly} onToggle={onToggle} />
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
  battleOnly: boolean;
}) {
  const { stage, moment, now, standings, battleOnly } = props;
  const { match } = stage;
  if (stage.waiting_for_ruling && match) {
    return (
      <>
        <Title>Waiting for an organiser’s ruling</Title>
        <p>
          {match.A} vs {match.B}
        </p>
      </>
    );
  }
  if (battleOnly && ["standings", "bracket", "champion"].includes(moment.scene)) {
    return (
      <Title>
        {moment.scene === "champion" ? "The battles have ended" : "Waiting for the next battle"}
      </Title>
    );
  }
  const bracket = standings?.bracket;
  const knockouts = bracket?.series.filter(({ round }) => round !== "semi" && round !== "final");
  if (moment.scene === "bracket" && bracket) {
    return (
      <>
        <Title>
          {knockouts?.some(({ winner }) => winner === null) ? "The knockouts" : "The playoffs"}
        </Title>
        <BracketView bracket={bracket} large />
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
  if (match && moment.scene === "intro") return <Intro match={match} standings={standings} />;
  if (match && moment.scene === "match") {
    return <StageReplay key={match.id} match={match} stage={stage} now={now} />;
  }
  if (match && moment.scene === "result") return <Result match={match} />;
  if (match && moment.scene === "idle") {
    return (
      <div class={`tv-pair ${battleOnly ? "tv-pair-battle-only" : ""}`}>
        <StageReplay key={match.id} match={match} stage={stage} now={now} />
        {!battleOnly && <Beside standings={standings} />}
      </div>
    );
  }
  if (moment.scene === "standings") return <Tables standings={standings} />;
  return <Title>The games begin soon</Title>;
}

function Intro({ match, standings }: { match: StageMatch; standings: Standings | null }) {
  return (
    <>
      <Title>{occasion(match, standings)}</Title>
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
  const winner = match.result?.winner ?? match.awarded;
  const noPoints = match.result === null && winner === null;
  return (
    <>
      <Title>{noPoints ? "No points awarded" : winner === null ? "A draw" : "Victory"}</Title>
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
        <p>
          {match.awarded
            ? "Win confirmed by the organiser"
            : noPoints
              ? "The fight did not finish"
              : ending(match)}
        </p>
      </Panel>
    </>
  );
}

/** A narrow table, for beside a match or in columns. */
function Leaders(props: { caption: string; rows: StandingRow[] }) {
  return (
    <Panel>
      <Table
        caption={props.caption}
        rows={props.rows}
        rowKey={(row) => row.team}
        columns={[
          { title: "Place", cell: (row) => <Place row={row} />, number: true },
          { title: "Team", cell: (row) => row.team },
          { title: "Points", cell: (row) => row.points, number: true },
        ]}
        large
      />
    </Panel>
  );
}

function Beside({ standings }: { standings: Standings | null }) {
  const table = standings?.round_one ?? standings?.checkpoint;
  if (!table) return <Tables standings={standings} />;
  const caption = standings?.round_one ? "Round 1" : "Latest checkpoint";
  return <Leaders caption={caption} rows={table.standings.slice(0, ROWS)} />;
}

/** Every team in round one, or else the best of the newest table there is. */
function Tables({ standings }: { standings: Standings | null }) {
  if (!standings) return null;
  const { round_one: first, checkpoint } = standings;
  if (first && first.standings.length > COLUMN) {
    const starts = [0, COLUMN, 2 * COLUMN].filter((start) => start < first.standings.length);
    return (
      <>
        <Title>{progress(first)}</Title>
        <div class="tv-every-team tv-columns">
          {starts.map((start) => (
            <Leaders
              key={start}
              caption={start === 0 ? "Standings" : "Standings, continued"}
              rows={first.standings.slice(start, start + COLUMN)}
            />
          ))}
        </div>
      </>
    );
  }
  if (first) {
    return (
      <>
        <Title>{progress(first)}</Title>
        <div class="tv-every-team">
          <Panel>
            <StandingsTable caption="Standings" rows={first.standings} large />
          </Panel>
        </div>
      </>
    );
  }
  if (checkpoint) {
    return (
      <Panel>
        <StandingsTable
          caption="Latest checkpoint"
          rows={checkpoint.standings.slice(0, ROWS)}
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
