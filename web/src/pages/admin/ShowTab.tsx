import { useEffect, useState } from "preact/hooks";
import {
  api,
  useLive,
  type AdminMatch,
  type AdminPage,
  type Stage,
  type StageOrder,
  type Bracket,
  type RoundNumber,
} from "../../api";
import { useStage, type Moment } from "../../stage/clock";
import {
  Banner,
  Button,
  Dialog,
  Empty,
  Loading,
  Notice,
  Panel,
  Progress,
  ReplayFrame,
  Status,
  Tabs,
  outcome,
} from "../../ui";
import { useAction } from "./action";
import { MatchBrowser } from "./MatchBrowser";
import { duration } from "./words";

const SCENES: Record<Stage["scene"], string> = {
  idle: "Waiting, with public matches",
  intro: "Introducing the gladiators",
  match: "Fighting",
  result: "Showing the result",
  standings: "Standings",
  bracket: "Bracket",
  champion: "Champion",
};
const ROUNDS: Record<RoundNumber, string> = {
  1: "Round 1: round robin",
  2: "Round 2: knockouts",
  3: "Round 3: playoffs",
};
const SPEEDS = ["0.5", "1", "2", "4"].map((name) => ({ name, title: `${name}×` }));

export function ShowTab({ page, reload }: { page: AdminPage; reload: () => void }) {
  const show = useStage();
  const bracket = useLive(api.standings).data?.bracket ?? null;
  const { problem, run } = useAction(() => {
    reload();
    show.reload();
  });
  const [preview, setPreview] = useState<AdminMatch | null>(null);
  const order = (what: StageOrder) => {
    run(() => api.orderStage(what));
  };
  if (!show.stage || !show.moment) return <Loading />;
  const playlist = show.stage.playlist ?? [];

  return (
    <>
      {problem !== null && <Notice tone="error">{problem}</Notice>}
      <div class="admin-columns">
        <Controls stage={show.stage} moment={show.moment} bracket={bracket} order={order} />
        <div class="stack">
          <Tournament page={page} stage={show.stage} moment={show.moment} order={order} />
          <Panel title="Playlist">
            {playlist.length === 0 ? (
              <Empty>Add matches from the list below.</Empty>
            ) : (
              <ol class="admin-queue">
                {playlist.map((match) => (
                  <li key={match.id}>
                    <span>
                      {match.A} against {match.B}
                    </span>
                    <Button
                      onClick={() => {
                        order({ action: "remove", match: match.id });
                      }}
                    >
                      Remove
                    </Button>
                  </li>
                ))}
              </ol>
            )}
          </Panel>
        </div>
      </div>
      <Panel title="Matches">
        <p>
          Only you see results here. A match becomes public when it ends on stage. Tournament
          matches are shown in order, with the tournament controls above.
        </p>
        <Matches
          runs={page.runs.length}
          onPlay={(match) => {
            order({ action: "play", match: match.id });
          }}
          onAdd={(match) => {
            order({ action: "add", match: match.id });
          }}
          onPreview={setPreview}
        />
      </Panel>
      {preview && (
        <Dialog
          title="Preview"
          onClose={() => {
            setPreview(null);
          }}
        >
          <div class="panel-body">
            <ReplayFrame match={preview} mode="full" />
            <p>{outcome(preview)}</p>
          </div>
          <Button
            onClick={() => {
              setPreview(null);
            }}
          >
            Close
          </Button>
        </Dialog>
      )}
    </>
  );
}

function Controls(props: {
  stage: Stage;
  moment: Moment;
  /** The revealed part. */
  bracket: Bracket | null;
  order: (what: StageOrder) => void;
}) {
  const { stage, moment, bracket, order } = props;
  const hidden = { bracket: !bracket, champion: !bracket?.champion, idle: false, standings: false };
  const { match } = stage;
  const onStage = ["intro", "match", "result"].includes(moment.scene);
  const off = onStage ? null : "no match is on stage";
  const playlist = stage.playlist ?? [];
  return (
    <Panel title="On stage">
      <div class="stack">
        <Status tone={onStage && stage.playing ? "busy" : "waiting"}>
          {stage.playing ? SCENES[moment.scene] : "Paused"}
        </Status>
        {match && (
          <>
            <div class="pair">
              <Banner name={match.A} side="A" /> against <Banner name={match.B} side="B" />
            </div>
            {["idle", "match"].includes(moment.scene) && (
              <Progress label="Turn" done={Math.floor(moment.turn)} total={stage.turns} />
            )}
          </>
        )}
        <div class="admin-row">
          {stage.playing ? (
            <Button
              blocked={off}
              onClick={() => {
                order({ action: "pause" });
              }}
            >
              Pause
            </Button>
          ) : (
            <Button
              kind="main"
              blocked={off}
              onClick={() => {
                order({ action: "resume" });
              }}
            >
              Resume
            </Button>
          )}
          <Button
            blocked={off}
            onClick={() => {
              order({ action: "restart" });
            }}
          >
            Restart
          </Button>
          <Button
            blocked={!onStage && playlist.length === 0 ? "the playlist is empty" : null}
            onClick={() => {
              order({ action: "skip" });
            }}
          >
            {moment.scene === "result"
              ? "Go on"
              : onStage
                ? "Skip to the result"
                : "Start the playlist"}
          </Button>
        </div>
        <Tabs
          label="Speed"
          tabs={SPEEDS}
          current={String(stage.speed)}
          onChange={(speed) => {
            order({ action: "speed", speed: Number(speed) });
          }}
        />
        <h3>Show instead</h3>
        <div class="admin-row">
          {(["idle", "standings", "bracket", "champion"] as const).map((scene) => (
            <Button
              key={scene}
              blocked={hidden[scene] ? "not revealed yet" : null}
              onClick={() => {
                order({ action: "show", scene });
              }}
            >
              {scene === "idle" ? "Public matches" : SCENES[scene]}
            </Button>
          ))}
        </div>
        <small>This stops the match on stage without making it public.</small>
      </div>
    </Panel>
  );
}

function Tournament(props: {
  page: AdminPage;
  stage: Stage;
  moment: Moment;
  order: (what: StageOrder) => void;
}) {
  const { stage, order } = props;
  const { done, total, next, round, refusal } = props.page.reveal;
  const busy = ["intro", "match"].includes(props.moment.scene);
  const blocked = busy ? "wait for the match on stage to end" : refusal;
  const reveal = (auto: boolean) => {
    order({ action: "reveal", step: done + 1, auto });
  };
  const draw = next === "the draw";
  return (
    <Panel title="Tournament">
      <div class="stack">
        <h3>{round === null ? "No round is ready" : ROUNDS[round]}</h3>
        <Progress label="Shown" done={done} total={total} />
        {stage.round && stage.round.matches > 0 && (
          <p>
            {stage.round.matches} {stage.round.matches === 1 ? "match" : "matches"} left in this
            round, about {duration(stage.round.seconds)} at {stage.speed}× speed
          </p>
        )}
        <p>
          Next: <strong>{next ?? "nothing"}</strong>
        </p>
        {stage.auto ? (
          <>
            <Status tone="busy">Playing the whole round</Status>
            <Button
              onClick={() => {
                order({ action: "stop_auto" });
              }}
            >
              Stop after this match
            </Button>
          </>
        ) : (
          <div class="admin-row">
            <Button
              kind="main"
              blocked={blocked}
              onClick={() => {
                reveal(true);
              }}
            >
              Play the whole round
            </Button>
            <Button
              blocked={blocked}
              onClick={() => {
                reveal(false);
              }}
            >
              {draw ? "Show only the draw" : "Play only the next match"}
            </Button>
          </div>
        )}
        <small>A result cannot be hidden again once its match has ended on stage.</small>
      </div>
    </Panel>
  );
}

function Matches(props: {
  runs: number;
  onPlay: (match: AdminMatch) => void;
  onAdd: (match: AdminMatch) => void;
  onPreview: (match: AdminMatch) => void;
}) {
  const { runs, ...actions } = props;
  const [matches, setMatches] = useState<AdminMatch[] | null>(null);
  const [failed, setFailed] = useState(false);
  // There can be thousands, so load them again only when another run has finished.
  useEffect(() => {
    let gone = false;
    api.adminMatches().then(
      (answer) => {
        if (gone) return;
        setMatches(answer);
        setFailed(false);
      },
      () => {
        if (!gone) setFailed(true);
      },
    );
    return () => {
      gone = true;
    };
  }, [runs]);
  if (failed)
    return <Notice tone="error">The matches could not be loaded. Reload the page.</Notice>;
  if (!matches) return <Loading />;
  return <MatchBrowser matches={matches} {...actions} />;
}
