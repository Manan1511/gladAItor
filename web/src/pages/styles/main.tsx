import { useState } from "preact/hooks";
import { api, type Match } from "../../api";
import { start } from "../start";
import {
  Panel,
  Button,
  Field,
  Table,
  Dialog,
  ConfirmDialog,
  Tabs,
  Status,
  Progress,
  Notice,
  Loading,
  Empty,
  Banner,
  WeaponIcon,
  Laurel,
  Confetti,
  StandingsTable,
  BracketView,
  MatchList,
  ReplayFrame,
} from "../../ui";
import { releases } from "../team/b1/examples";
import license from "../../styles/fonts/cinzel-LICENSE.txt?url";
import "./showcase.css";

const name = "Keepers of the Longest Laurel in the Eastern Provinces";
const tied: Match = {
  id: "example-tie",
  A: name,
  B: "Vesta",
  weapons: null,
  awarded: null,
  has_replay: false,
  result: { winner: null, reason: "tie", turn: 200, hp: [10, 10] },
};
const bracket = releases.complete?.bracket;
const rows = releases.partial?.round_one?.standings ?? [];
const tabs = [
  { name: "standard", title: "Standard" },
  { name: "large", title: "Large" },
] as const;

function Showcase() {
  const [display, setDisplay] = useState<"standard" | "large">("standard");
  const [field, setField] = useState("");
  const [dialog, setDialog] = useState<"info" | "confirm" | null>(null);
  const [celebration, setCelebration] = useState(0);
  const [replay, setReplay] = useState<Match | null>(null);
  const [problem, setProblem] = useState("");
  const large = display === "large";
  const close = () => {
    setDialog(null);
  };
  async function demoReplay() {
    setProblem("");
    try {
      const match = (await api.runMatches("checkpoint")).find((game) => game.has_replay);
      if (match) setReplay(match);
      else
        setProblem(
          "No checkpoint replay is available. Start the demo server with checkpoint data.",
        );
    } catch {
      setProblem("The demo server could not be reached.");
    }
  }
  return (
    <main class="showcase">
      <h1>GladAItor shared components</h1>
      <Panel title="Typography and materials">
        <h3>Cinzel section heading</h3>
        <p>
          System text for descriptions and statistics. Use <code>monospace</code> for identifiers.
        </p>
        <ul class="swatches">
          <li>Parchment</li>
          <li>Gold</li>
          <li>Bronze</li>
          <li>Ink</li>
        </ul>
        <a href={license}>Cinzel license</a>
      </Panel>
      <Panel title="Controls and feedback">
        <Tabs label="Display size" tabs={[...tabs]} current={display} onChange={setDisplay} />
        <Field
          label="Team name"
          value={field}
          onInput={setField}
          error={field.trim() ? "" : "Enter a team name."}
        />
        <div class="samples">
          <Button
            onClick={() => {
              setDialog("info");
            }}
          >
            Open dialog
          </Button>
          <Button
            kind="main"
            onClick={() => {
              setCelebration(celebration + 1);
            }}
          >
            Celebrate
          </Button>
          <Button
            kind="danger"
            onClick={() => {
              setDialog("confirm");
            }}
          >
            Review lock
          </Button>
          <Button blocked="Waiting for the match machine">Start</Button>
        </div>
        {celebration > 0 && <Confetti key={celebration} />}
        <div class="samples">
          <Status tone="good">Done</Status>
          <Status tone="bad">Rejected</Status>
          <Status tone="busy">Practising</Status>
          <Status tone="waiting">Queued</Status>
        </div>
        <Progress label="Practice" done={4} total={8} />
        <Progress label="Checking ZIP" done={0} total={null} />
        <Notice tone="info">The tournament is accepting submissions.</Notice>
        <Notice tone="error">
          The ZIP must have main.py at its root. Move your bot files to the root and retry your
          submission.
        </Notice>
        <Loading />
        <Empty>No results have been released.</Empty>
      </Panel>
      <Panel title="Teams and equipment">
        <div class="samples">
          <Banner name={name} side="A" large={large} />
          <Banner name="Vesta" side="B" large={large} />
          <Laurel rank={1} />
        </div>
        <div class="samples">
          <WeaponIcon loadout={{ weapon: "gladius", shield: "parma" }} />
          <WeaponIcon loadout={{ weapon: "spear", shield: "scutum" }} />
          <WeaponIcon loadout={{ weapon: "axe" }} />
        </div>
      </Panel>
      <Panel title="Standings and bracket">
        <StandingsTable caption="Revealed places" rows={rows} large={large} />
        <Table
          caption="Dense run history"
          rows={Array.from({ length: 12 }, (_, i) => ({
            id: i + 1,
            team: i % 2 === 0 ? name : "Vesta",
            turns: 200,
          }))}
          columns={[
            { title: "Game", cell: (r) => r.id, number: true },
            { title: "Team", cell: (r) => r.team },
            { title: "Turns", cell: (r) => r.turns, number: true },
          ]}
          rowKey={(r) => String(r.id)}
          large={large}
        />
        {bracket && (
          <BracketView
            large={large}
            bracket={{
              ...bracket,
              series: bracket.series.map((series) =>
                series.id === "semi-1"
                  ? { ...series, teams: [name, "Vesta"], games: [tied] }
                  : series,
              ),
            }}
          />
        )}
        <MatchList matches={[tied]} large={large} />
      </Panel>
      <Panel title="Replay states">
        <div class="samples">
          <Button
            onClick={() => {
              void demoReplay();
            }}
          >
            Load demo replay
          </Button>
          <Button
            onClick={() => {
              setReplay(tied);
              setProblem("");
            }}
          >
            Load missing replay
          </Button>
        </div>
        <Loading>Opening the gates…</Loading>
        {problem && <Notice tone="error">{problem}</Notice>}
        {replay && (
          <div class={large ? "replay-frame-large" : undefined}>
            <ReplayFrame match={replay} mode="full" />
          </div>
        )}
      </Panel>
      {dialog === "info" && (
        <Dialog title="Match details" onClose={close}>
          {Array.from({ length: 25 }, (_, i) => (
            <p key={i}>Game {i + 1} · Revealed result</p>
          ))}
        </Dialog>
      )}
      {dialog === "confirm" && (
        <ConfirmDialog
          title="Lock submissions?"
          confirm="Confirm lock"
          onClose={close}
          onConfirm={close}
        >
          <p>This example demonstrates the confirmation interaction.</p>
        </ConfirmDialog>
      )}
    </main>
  );
}
if (import.meta.env.DEV) start(Showcase);
