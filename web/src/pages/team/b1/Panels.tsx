import { useEffect, useRef, useState } from "preact/hooks";
import {
  Banner,
  BracketView,
  Button,
  Empty,
  Field,
  Laurel,
  Loading,
  Notice,
  Panel,
  Progress,
  StandingsTable,
  Status,
  Table,
  Tabs,
  WeaponIcon,
} from "../../../ui";
import sampleUrl from "../../../../../tests/engine/golden/gladius-v-axe.json.gz?url";
import { loadReplay, mountViewer } from "../../../viewer";
import { checkpoint, games, practice, releases, type ExampleMatch } from "./examples";
import { World } from "./Review";
import "./preview.css";
import example from "./example-bot.zip?url";
import cinzelLicense from "../../../styles/fonts/cinzel-LICENSE.txt?url";

function SignIn() {
  const [team, setTeam] = useState("");
  const [code, setCode] = useState("");
  const [message, setMessage] = useState("");
  return (
    <div class="sign-in">
      <p>Use the join code from your organiser.</p>
      <Field label="Team name" value={team} onInput={setTeam} autocomplete="off" />
      <Field label="Join code" value={code} onInput={setCode} type="password" autocomplete="off" />
      <Button
        kind="main"
        onClick={() => {
          setMessage("Preview only. Sign-in is unavailable.");
        }}
      >
        Sign In
      </Button>
      {message && <Notice tone="info">{message}</Notice>}
      <details>
        <summary>Example sign-in errors</summary>
        <Notice tone="error">Check your team name and join code.</Notice>
        <Notice tone="error">Too many attempts. Try again later.</Notice>
      </details>
    </div>
  );
}

const stages = ["Received", "Checked", "Queued", "Practising", "Done"];
const versions = [
  { id: "v3", time: "14:32", state: "Queued", detail: "Position 3", tone: "waiting" },
  {
    id: "—",
    time: "14:18",
    state: "Rejected",
    detail: "Move main.py to the ZIP root.",
    tone: "bad",
  },
  { id: "v2", time: "13:55", state: "Done", detail: "Practice complete", tone: "good" },
  { id: "v1", time: "12:09", state: "Done", detail: "Practice complete", tone: "good" },
] as const;

function Armoury() {
  const [file, setFile] = useState("");
  const [drag, setDrag] = useState(false);
  const [offline, setOffline] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  return (
    <div class="stack">
      <div class="center">
        <Status tone="good">Submissions open</Status>
      </div>
      <div
        class={`drop ${drag ? "over" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => {
          setDrag(false);
        }}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          setFile(e.dataTransfer?.files[0]?.name ?? "");
        }}
      >
        <div class="pick">
          <svg viewBox="0 0 48 58" aria-hidden="true" shape-rendering="crispEdges">
            <path
              d="M4 2H31V6H35V10H39V14H43V55H4Z"
              fill="#ffecbf"
              stroke="#301709"
              stroke-width="3"
            />
            <path
              d="M29 2V16H43M20 5h4v4h-4v4h4v4h-4v4h4v4h-4"
              fill="none"
              stroke="#301709"
              stroke-width="2"
            />
            <text
              x="23"
              y="46"
              text-anchor="middle"
              font-family="monospace"
              font-weight="bold"
              font-size="14"
              fill="#301709"
            >
              ZIP
            </text>
          </svg>
          <div>
            <h3>{file || "Drop your ZIP here"}</h3>
            <input
              type="file"
              accept=".zip,application/zip"
              hidden
              ref={picker}
              aria-label="Bot ZIP"
              onChange={(e) => {
                setFile(e.currentTarget.files?.[0]?.name ?? "");
              }}
            />
            <Button kind="main" onClick={() => picker.current?.click()}>
              {file ? "Change file" : "Choose file"}
            </Button>
          </div>
        </div>
        {file && <p role="status">Local preview only. Your file stays on this device.</p>}
        <strong>
          5 MB unzipped · <code>main.py</code> at the ZIP root
        </strong>
        <span>
          Define <code>LOADOUT</code> and <code>act(observation)</code>. Place helpers and models
          beside it.
        </span>
        <a href={example} download="example-bot.zip">
          Download example ZIP
        </a>
      </div>
      <ol class="steps" aria-label="Example submission stages">
        {stages.map((s, i) => (
          <li key={s} aria-current={i === 2 ? "step" : undefined}>
            <b aria-hidden="true">{i < 2 ? "✓" : i + 1}</b>
            {s}
          </li>
        ))}
      </ol>
      <div class="center" role="status">
        {offline ? "Waiting for the match machine" : "Practice queue · 2 jobs ahead"}
      </div>
      <Table
        caption="Version history"
        rows={[...versions]}
        rowKey={(r) => r.time}
        columns={[
          { title: "Version", short: "Ver", cell: (r) => r.id },
          { title: "Received", short: "Time", cell: (r) => r.time },
          { title: "Status", cell: (r) => <Status tone={r.tone}>{r.state}</Status> },
          { title: "Details", cell: (r) => r.detail },
        ]}
      />
      <label class="scenario">
        <input
          type="checkbox"
          checked={offline}
          onChange={() => {
            setOffline(!offline);
          }}
        />
        Preview match machine offline
      </label>
    </div>
  );
}

type ReviewProps = { release: string; setRelease: (name: string) => void };
function Release({ release, setRelease }: ReviewProps) {
  return (
    <label class="scenario">
      Preview reveal{" "}
      <select
        value={release}
        onChange={(e) => {
          setRelease(e.currentTarget.value);
        }}
      >
        <option value="waiting">Before round 1</option>
        <option value="partial">Round 1, 7 of 10 matches shown</option>
        <option value="complete">Round 1 complete · first semi-final</option>
      </select>
    </label>
  );
}
const tabs = [
  { name: "practice", title: "Practice" },
  { name: "checkpoint", title: "Checkpoint" },
  { name: "round_one", title: "Round 1" },
];

function Hall(props: ReviewProps) {
  const [tab, setTab] = useState("practice");
  const snapshot = releases[props.release];
  return (
    <div class="stack">
      <Tabs
        label="Standings"
        tabs={[...tabs, { name: "bracket", title: "Bracket" }]}
        current={tab}
        onChange={setTab}
      />
      {tab === "practice" && (
        <Table
          caption="Practice Elo"
          rows={practice}
          rowKey={(r) => r.name}
          columns={[
            { title: "Rank", cell: (r) => <Laurel rank={r.rank} /> },
            { title: "Team", cell: (r) => r.name },
            { title: "Games", cell: (r) => r.games, number: true },
            { title: "Elo", cell: (r) => <strong>{r.elo}</strong>, number: true },
          ]}
        />
      )}
      {tab === "checkpoint" && <StandingsTable caption="Latest checkpoint" rows={checkpoint} />}
      {tab === "round_one" &&
        (snapshot?.round_one ? (
          <StandingsTable
            caption={`Round 1, ${snapshot.round_one.played} of ${snapshot.round_one.total} matches shown`}
            rows={snapshot.round_one.standings}
          />
        ) : (
          <Empty>Round 1 has not started.</Empty>
        ))}
      {tab === "bracket" &&
        (snapshot?.bracket ? (
          <BracketView bracket={snapshot.bracket} />
        ) : (
          <Empty>The bracket opens with the draw after round 1.</Empty>
        ))}
      <Release {...props} />
    </div>
  );
}

function ReplayPreview({ match }: { match: ExampleMatch }) {
  const target = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!target.current) return;
    const viewer = mountViewer(target.current, {
      mode: "full",
      reduceMotion: matchMedia("(prefers-reduced-motion: reduce)").matches,
    });
    let active = true;
    void loadReplay(sampleUrl)
      .then(async (sample) => {
        if (active) await viewer.load(sample, { A: match.A, B: match.B });
      })
      .catch(() => {
        if (active && target.current) target.current.textContent = "Preview unavailable.";
      });
    return () => {
      active = false;
      viewer.destroy();
    };
  }, [match]);
  return <div ref={target} />;
}
function Arena(props: ReviewProps) {
  const [tab, setTab] = useState("practice");
  const [selected, setSelected] = useState<ExampleMatch | null>(null);
  const list = tab === "round_one" && !releases[props.release]?.round_one ? [] : (games[tab] ?? []);
  return (
    <div class="stack">
      <Tabs
        label="Matches"
        tabs={tabs}
        current={tab}
        onChange={(name) => {
          setTab(name);
          setSelected(null);
        }}
      />
      {list.length === 0 && <Empty>Final matches unlock once all places are revealed.</Empty>}
      {list.map((match) => (
        <article key={match.id} class="duel">
          <div class="pair">
            <Banner name={match.A} side="A" /> vs <Banner name={match.B} side="B" />
          </div>
          <span>
            <strong>{match.outcome}</strong> · {match.turns} turns
          </span>
          <Button
            kind="main"
            onClick={() => {
              setSelected(selected === match ? null : match);
            }}
          >
            {selected === match ? "Close replay" : "Watch Replay"}
          </Button>
          {match.health && (
            <small>
              Your bot · Timeouts {match.health.timeout} · Crashes {match.health.crash} · Invalid
              actions {match.health.invalid} · Illegal moves {match.health.illegal}
            </small>
          )}
          {selected === match && <ReplayPreview match={match} />}
        </article>
      ))}
      {tab === "round_one" && (
        <Release
          {...props}
          setRelease={(value) => {
            setSelected(null);
            props.setRelease(value);
          }}
        />
      )}
    </div>
  );
}

function Sheet() {
  const [release, setRelease] = useState("complete");
  const [name, setName] = useState("Iron Laurel");
  return (
    <main class="roman sheet">
      <h1>GladAItor · Design review</h1>
      <Panel title="Controls">
        <div class="stack">
          <Field label="Team name" value={name} onInput={setName} />
          <div class="pair">
            <Button>Cancel</Button>
            <Button kind="main">Select ZIP</Button>
            <Button kind="danger">Lock submissions</Button>
            <Button blocked="Waiting for the host">Start</Button>
          </div>
          <div class="pair">
            <Status tone="good">Done</Status>
            <Status tone="waiting">Queued</Status>
            <Status tone="busy">Practising</Status>
            <Status tone="bad">Rejected</Status>
          </div>
          <Progress label="Practice" done={3} total={8} />
          <Notice tone="error">Place main.py at the root of your ZIP.</Notice>
          <Loading />
          <Empty>No released matches yet.</Empty>
        </div>
      </Panel>
      <Panel title="Teams and loadouts">
        <div class="pair">
          <Banner name={name} side="A" />
          <Banner name="Blue Phalanx" side="B" />
          <WeaponIcon loadout={{ weapon: "axe" }} />
          <WeaponIcon loadout={{ weapon: "gladius", shield: "parma" }} />
          <WeaponIcon loadout={{ weapon: "spear", shield: "scutum" }} />
        </div>
      </Panel>
      <Panel title="Results">
        <Hall release={release} setRelease={setRelease} />
      </Panel>
      <a href="/">Review the entrance and dialogs</a>
      <a href={cinzelLicense}>Cinzel font license</a>
    </main>
  );
}

export function Review() {
  const [release, setRelease] = useState("waiting");
  const panels = [Armoury, Hall, Arena];
  if (new URLSearchParams(location.search).has("sheet")) return <Sheet />;
  return (
    <World
      preview={{
        signIn: <SignIn />,
        roomPanel(room) {
          const Panel = panels[room] ?? Armoury;
          return <Panel release={release} setRelease={setRelease} />;
        },
      }}
    />
  );
}
