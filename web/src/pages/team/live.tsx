import { useEffect, useRef, useState } from "preact/hooks";
import {
  api,
  ApiError,
  useLive,
  type Match,
  type Session,
  type Upload,
  type UploadStep,
} from "../../api";
import {
  BracketView,
  BotDiagnostics,
  Button,
  Empty,
  Field,
  Loading,
  MatchList,
  Notice,
  Progress,
  StandingsTable,
  Status,
  Table,
  Tabs,
  outcome,
} from "../../ui";
import { rememberEntrance } from "./entrance";
import { clearRoomContext, type ArenaTab, type HallTab } from "./navigation";
import { notifySessionChange } from "./session";

function message(error: unknown) {
  return error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
}

function isUnauthorized(error: ApiError | null) {
  return error?.status === 401 || error?.status === 403;
}

function useTeamData(team: string, onUnauthorized: () => void) {
  const page = useLive(api.team);
  const unauthorized =
    isUnauthorized(page.error) || (page.data !== null && page.data.team !== team);
  useEffect(() => {
    if (unauthorized) onUnauthorized();
  }, [unauthorized, onUnauthorized]);
  return { ...page, unauthorized };
}

export function LiveSignIn({ session }: { session: Session }) {
  const [team, setTeam] = useState("");
  const [code, setCode] = useState("");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const pendingRef = useRef(false);

  async function submit() {
    if (pendingRef.current) return;
    pendingRef.current = true;
    setBusy(true);
    setProblem("");
    try {
      if (session.role === "team") {
        await api.signOut();
      } else {
        const confirmed = await api.signInTeam(team.trim(), code);
        rememberEntrance(confirmed);
      }
      clearRoomContext();
      notifySessionChange();
      location.reload();
    } catch (error) {
      setProblem(message(error));
      pendingRef.current = false;
      setBusy(false);
    }
  }

  if (session.role === "team") {
    return (
      <div class="stack">
        <p>
          Signed in as <strong>{session.team}</strong>.
        </p>
        <Button
          blocked={busy ? "Signing out…" : null}
          onClick={() => {
            void submit();
          }}
        >
          Sign out
        </Button>
        {problem && <Notice tone="error">{problem}</Notice>}
      </div>
    );
  }
  return (
    <form
      class="sign-in"
      onSubmit={(event) => {
        event.preventDefault();
        if (session.role === "public") void submit();
      }}
    >
      <p>Use the join code from your organiser.</p>
      <Field label="Team name" value={team} onInput={setTeam} autocomplete="username" />
      <Field label="Join code" value={code} onInput={setCode} type="password" autocomplete="off" />
      <Button type="submit" kind="main" blocked={busy ? "Signing in…" : null}>
        Sign In
      </Button>
      {problem && <Notice tone="error">{problem}</Notice>}
    </form>
  );
}

const CHECK = {
  waiting: "Validation queued",
  running: "Validating archive",
  done: "Validation complete",
  failed: "Validation job failed",
  cancelled: "Validation cancelled",
} as const;

const PRACTICE = {
  waiting: "Practice queued",
  running: "Practising",
  done: "Practice complete",
  failed: "Practice failed",
  cancelled: "Practice cancelled",
} as const;

function JobProgress({
  step,
  labels,
}: {
  step: UploadStep;
  labels: typeof CHECK | typeof PRACTICE;
}) {
  const label = labels[step.state];
  if (step.state === "running") {
    return (
      <>
        <Progress label={label} done={step.done} total={step.total} />
        {step.total === null && step.done > 0 && <small>{step.done} completed</small>}
      </>
    );
  }
  const tone = step.state === "done" ? "good" : step.state === "failed" ? "bad" : "waiting";
  return (
    <>
      <Status tone={tone}>{label}</Status>
      {step.state === "waiting" && step.ahead != null && (
        <small> {step.ahead === 0 ? "Next in queue" : `${step.ahead} ahead`}</small>
      )}
    </>
  );
}

function SubmissionStatus({
  upload,
}: {
  upload: Upload & { steps: { submit?: UploadStep; practice?: UploadStep } };
}) {
  const { status, steps } = upload;
  return (
    <div class="submission-status">
      <Status tone={status === "accepted" ? "good" : status === "rejected" ? "bad" : "waiting"}>
        {status === "accepted"
          ? "Archive accepted"
          : status === "rejected"
            ? "Archive rejected"
            : "Received"}
      </Status>
      {steps.submit && (status === "received" || steps.submit.state !== "done") && (
        <div>
          <JobProgress step={steps.submit} labels={CHECK} />
        </div>
      )}
      {steps.practice && (
        <div>
          <JobProgress step={steps.practice} labels={PRACTICE} />
        </div>
      )}
    </div>
  );
}

export function LiveArmoury({
  team,
  onUnauthorized,
  onHandbook,
}: {
  team: string;
  onUnauthorized: () => void;
  onHandbook?: (trigger: HTMLButtonElement) => void;
}) {
  const { data, error, reload, unauthorized } = useTeamData(team, onUnauthorized);
  const [file, setFile] = useState<File | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const [received, setReceived] = useState(false);
  const pendingRef = useRef(false);
  const picker = useRef<HTMLInputElement>(null);

  if (unauthorized)
    return <Notice tone="error">Your team session is unavailable. Sign in again.</Notice>;
  if (!data) {
    return error ? (
      <>
        <Notice tone="error">{error.message}</Notice>
        <Button onClick={reload}>Retry</Button>
      </>
    ) : (
      <Loading />
    );
  }
  const blocked = data.disqualified
    ? "Team disqualified"
    : data.submissions_closed
      ? "Submissions closed"
      : null;

  function selectFile(files: FileList | null) {
    if (pendingRef.current || !files?.length) return;
    setReceived(false);
    const selected = files[0];
    if (files.length !== 1 || !selected?.size) {
      setFile(null);
      setProblem(files.length > 1 ? "Choose one ZIP at a time." : "The selected file is empty.");
      return;
    }
    setFile(selected);
    setProblem(
      /\.zip$/i.test(selected.name) || selected.type === "application/zip"
        ? ""
        : "This file is not named like a ZIP. Choose a bot archive. The server checks its contents on upload.",
    );
  }

  async function submit() {
    if (!file || pendingRef.current || blocked) return;
    pendingRef.current = true;
    setBusy(true);
    setProblem("");
    setReceived(false);
    try {
      await api.upload(file);
      setFile(null);
      setReceived(true);
      reload();
    } catch (error) {
      setProblem(message(error));
      if (error instanceof ApiError && error.status === 401) onUnauthorized();
    } finally {
      pendingRef.current = false;
      setBusy(false);
    }
  }

  return (
    <div class="stack">
      {error && (
        <Notice tone="error">
          {error.message} Information may be out of date. <Button onClick={reload}>Retry</Button>
        </Notice>
      )}
      <div class="center">
        <Status tone={blocked ? "bad" : "good"}>{blocked ?? "Submissions open"}</Status>
      </div>
      <p>
        Signed in as <strong>{data.team}</strong>.{" "}
        {!data.match_machine_connected &&
          "Waiting for the match machine. Uploads can still queue while submissions are open."}
      </p>
      <div
        class="drop"
        onDragOver={(event) => {
          event.preventDefault();
        }}
        onDrop={(event) => {
          event.preventDefault();
          selectFile(event.dataTransfer?.files ?? null);
        }}
      >
        <h3>Drop your ZIP here</h3>
        <label>
          {file ? "Replace bot ZIP" : "Choose bot ZIP"}{" "}
          <input
            type="file"
            ref={picker}
            accept=".zip,application/zip"
            disabled={busy}
            onChange={(event) => {
              selectFile(event.currentTarget.files);
              event.currentTarget.value = "";
            }}
          />
        </label>
        {file && (
          <p class="selected-file">
            Selected: <strong>{file.name}</strong>{" "}
            <Button
              blocked={busy ? "Upload in progress" : null}
              onClick={() => {
                setFile(null);
                setProblem("");
                picker.current?.focus();
              }}
            >
              Remove file
            </Button>
          </p>
        )}
        <p>
          Up to 5 MB uncompressed. Put <code>main.py</code> at the ZIP root, with{" "}
          <code>LOADOUT</code> and <code>act(observation)</code>. Place helpers and models beside
          it.
        </p>
        <a href={api.exampleUrl} download>
          Download example ZIP
        </a>
        {onHandbook && (
          <div>
            <button
              class="button"
              type="button"
              onClick={(event) => {
                onHandbook(event.currentTarget);
              }}
            >
              Read the participant handbook
            </button>
          </div>
        )}
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void submit();
          }}
        >
          <Button
            type="submit"
            kind="main"
            blocked={blocked ?? (busy ? "Uploading…" : !file ? "Choose a ZIP first" : null)}
          >
            Submit bot
          </Button>
        </form>
      </div>
      {problem && <Notice tone="error">{problem}</Notice>}
      {received && <Notice tone="info">Upload received. Archive validation is pending.</Notice>}
      {data.uploads.length ? (
        <Table
          caption="Version history"
          rows={data.uploads}
          rowKey={(row) => row.id}
          columns={[
            { title: "Version", cell: (row) => (row.version === null ? "—" : `v${row.version}`) },
            {
              title: "Received",
              cell: (row) => (
                <time dateTime={row.received}>{new Date(row.received).toLocaleString()}</time>
              ),
            },
            { title: "Status", cell: (row) => <SubmissionStatus upload={row} /> },
            {
              title: "Details",
              cell: (row) => <span class="submission-detail">{row.reason || "—"}</span>,
            },
          ]}
        />
      ) : (
        <Empty>No submissions yet.</Empty>
      )}
    </div>
  );
}

export function LiveHall({
  tab,
  onTabChange,
}: {
  tab: HallTab;
  onTabChange: (tab: HallTab) => void;
}) {
  const { data, error, reload } = useLive(api.standings);
  if (!data)
    return error ? (
      <>
        <Notice tone="error">{error.message}</Notice>
        <Button onClick={reload}>Retry</Button>
      </>
    ) : (
      <Loading />
    );
  return (
    <div class="stack live-hall">
      {error && (
        <Notice tone="error">
          {error.message} Information may be out of date. <Button onClick={reload}>Retry</Button>
        </Notice>
      )}
      <Tabs
        label="Standings"
        tabs={[
          { name: "practice", title: "Practice" },
          { name: "checkpoint", title: "Checkpoint" },
          { name: "round_one", title: "Round 1" },
          { name: "bracket", title: "Bracket" },
        ]}
        current={tab}
        onChange={onTabChange}
      />
      {tab === "practice" &&
        (data.elo.length ? (
          <Table
            caption="Practice Elo"
            rows={data.elo}
            rowKey={(r) => r.name}
            columns={[
              { title: "Rank", short: "#", cell: (r) => r.rank, number: true },
              { title: "Team", cell: (r) => r.name },
              { title: "Games", cell: (r) => r.games, number: true },
              { title: "Elo", cell: (r) => r.elo, number: true },
            ]}
          />
        ) : (
          <Empty>No practice standings yet.</Empty>
        ))}
      {tab === "checkpoint" &&
        (data.checkpoint ? (
          <StandingsTable caption={data.checkpoint.label} rows={data.checkpoint.standings} />
        ) : (
          <Empty>No checkpoint yet.</Empty>
        ))}
      {tab === "round_one" &&
        (data.round_one ? (
          <StandingsTable
            caption={`Round 1, ${data.round_one.played} of ${data.round_one.total} matches shown`}
            rows={data.round_one.standings}
          />
        ) : (
          <Empty>Round 1 has not started.</Empty>
        ))}
      {tab === "bracket" &&
        (data.bracket ? (
          <BracketView bracket={data.bracket} />
        ) : (
          <Empty>The bracket opens with the draw after round 1.</Empty>
        ))}
    </div>
  );
}

const MATCH_TABS = [
  { name: "own", title: "Your matches" },
  { name: "checkpoint", title: "Checkpoint" },
  { name: "round_one", title: "Round 1" },
  { name: "bracket", title: "Bracket" },
] as const;

function ArenaPublicMatches({ load }: { load: () => Promise<Match[]> }) {
  const { data, error, reload } = useLive(load);
  return (
    <>
      {error && (
        <Notice tone="error">
          {error.message}
          {data && " Information may be out of date."} <Button onClick={reload}>Retry</Button>
        </Notice>
      )}
      {data ? <MatchList matches={data} /> : !error && <Loading />}
    </>
  );
}

async function bracketMatches() {
  return (await api.standings()).bracket?.series.flatMap((series) => series.games) ?? [];
}

function OwnMatches({ team, onUnauthorized }: { team: string; onUnauthorized: () => void }) {
  const { data, error, reload, unauthorized } = useTeamData(team, onUnauthorized);
  if (unauthorized) return <Empty>Sign in again to see your matches.</Empty>;
  const matches = data?.matches;
  return (
    <>
      {error && (
        <Notice tone="error">
          {error.message}
          {matches && " Information may be out of date."} <Button onClick={reload}>Retry</Button>
        </Notice>
      )}
      {matches ? (
        matches.length ? (
          <ul class="matches own-matches">
            {matches.map((match) => (
              <li key={match.id}>
                <a href={`/match?id=${encodeURIComponent(match.id)}`}>
                  {match.A} vs {match.B}
                </a>
                <p>
                  {outcome(match)}
                  {match.result && ` · ${match.result.turn} turns`}
                  {" · "}
                  {match.has_replay ? "Replay available" : "Replay unavailable"}
                </p>
                <BotDiagnostics my_bot={match.my_bot} my_failures={match.my_failures} />
              </li>
            ))}
          </ul>
        ) : (
          <Empty>No matches yet.</Empty>
        )
      ) : (
        !error && <Loading />
      )}
    </>
  );
}

export function LiveArena({
  team,
  onUnauthorized,
  tab,
  onTabChange,
}: {
  team: string;
  onUnauthorized: () => void;
  tab: ArenaTab;
  onTabChange: (tab: ArenaTab) => void;
}) {
  return (
    <div class="stack">
      <Tabs label="Matches" tabs={[...MATCH_TABS]} current={tab} onChange={onTabChange} />
      {tab === "own" ? (
        <OwnMatches team={team} onUnauthorized={onUnauthorized} />
      ) : (
        <ArenaPublicMatches
          key={tab}
          load={
            tab === "checkpoint"
              ? api.runCheckpointMatches
              : tab === "round_one"
                ? api.runRoundOneMatches
                : bracketMatches
          }
        />
      )}
    </div>
  );
}
