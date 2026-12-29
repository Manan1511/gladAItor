import { useState } from "preact/hooks";
import { api, ApiError, useLive, type Match } from "../../api";
import {
  BracketView,
  Button,
  Empty,
  Field,
  Loading,
  MatchList,
  Notice,
  StandingsTable,
  Status,
  Table,
  Tabs,
} from "../../ui";

function message(error: unknown) {
  return error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
}

export function LiveSignIn() {
  const { data: session, error } = useLive(api.session);
  const [team, setTeam] = useState("");
  const [code, setCode] = useState("");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  if (error) return <Notice tone="error">{error.message}</Notice>;
  if (!session) return <Loading />;
  if (session.role !== "public")
    return (
      <div class="stack">
        <p>Signed in as {session.team ?? session.role}.</p>
        <Button
          onClick={() => {
            void api
              .signOut()
              .then(() => {
                location.reload();
              })
              .catch((e: unknown) => {
                setProblem(message(e));
              });
          }}
        >
          Sign out
        </Button>
        {problem && <Notice tone="error">{problem}</Notice>}
      </div>
    );
  return (
    <form
      class="sign-in"
      onSubmit={(e) => {
        e.preventDefault();
        setBusy(true);
        setProblem("");
        void api
          .signInTeam(team, code)
          .then(() => {
            location.reload();
          })
          .catch((e: unknown) => {
            setProblem(message(e));
            setBusy(false);
          });
      }}
    >
      <p>Use the join code from your organiser.</p>
      <Field label="Team name" value={team} onInput={setTeam} autocomplete="off" />
      <Field label="Join code" value={code} onInput={setCode} type="password" autocomplete="off" />
      <Button type="submit" kind="main" blocked={busy ? "Signing in…" : null}>
        Sign In
      </Button>
      {problem && <Notice tone="error">{problem}</Notice>}
    </form>
  );
}

export function LiveArmoury() {
  const { data: session, error: sessionError } = useLive(api.session);
  if (sessionError) return <Notice tone="error">{sessionError.message}</Notice>;
  if (!session) return <Loading />;
  if (session.role !== "team")
    return (
      <div class="stack">
        <p>Sign in with your team name and join code to submit your bot.</p>
        <LiveSignIn />
      </div>
    );
  return <TeamArmoury />;
}

function TeamArmoury() {
  const { data, error, reload } = useLive(api.team);
  const [file, setFile] = useState<File | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const [success, setSuccess] = useState("");
  if (!data) return error ? <Notice tone="error">{error.message}</Notice> : <Loading />;
  return (
    <div class="stack">
      {error && <Notice tone="error">{error.message} Information may be out of date.</Notice>}
      <div class="center">
        <Status tone={data.submissions_closed || data.disqualified ? "bad" : "good"}>
          {data.disqualified
            ? "Team disqualified"
            : data.submissions_closed
              ? "Submissions closed"
              : "Submissions open"}
        </Status>
      </div>
      <p>
        Signed in as <strong>{data.team}</strong>.{" "}
        {!data.match_machine_connected && "Waiting for the match machine."}
      </p>
      <div
        class="drop"
        onDragOver={(e) => {
          e.preventDefault();
        }}
        onDrop={(e) => {
          e.preventDefault();
          setFile(e.dataTransfer?.files[0] ?? null);
        }}
      >
        <h3>{file?.name ?? "Drop your ZIP here"}</h3>
        <label>
          Choose bot ZIP{" "}
          <input
            type="file"
            accept=".zip,application/zip"
            onChange={(e) => {
              setFile(e.currentTarget.files?.[0] ?? null);
            }}
          />
        </label>
        <p>
          5 MB unzipped · <code>main.py</code> at the ZIP root
        </p>
        <a href={api.exampleUrl} download>
          Download example ZIP
        </a>
        <Button
          kind="main"
          blocked={
            data.disqualified
              ? "Team disqualified"
              : data.submissions_closed
                ? "Submissions closed"
                : busy
                  ? "Uploading…"
                  : !file
                    ? "Choose a ZIP first"
                    : null
          }
          onClick={() => {
            if (!file) return;
            setBusy(true);
            setProblem("");
            setSuccess("");
            void api
              .upload(file)
              .then(() => {
                setFile(null);
                setSuccess("Upload received.");
                reload();
              })
              .catch((e: unknown) => {
                setProblem(message(e));
              })
              .finally(() => {
                setBusy(false);
              });
          }}
        >
          Submit bot
        </Button>
      </div>
      {problem && <Notice tone="error">{problem}</Notice>}
      {success && <Notice tone="info">{success}</Notice>}
      {data.uploads.length ? (
        <Table
          caption="Version history"
          rows={data.uploads}
          rowKey={(r) => r.id}
          columns={[
            { title: "Version", cell: (r) => (r.version === null ? "—" : `v${r.version}`) },
            { title: "Received", cell: (r) => new Date(r.received).toLocaleString() },
            {
              title: "Status",
              cell: (r) =>
                r.status === "rejected"
                  ? "Rejected"
                  : r.steps.practice?.state === "done"
                    ? "Practice complete"
                    : r.steps.practice?.state === "running"
                      ? "Practising"
                      : r.steps.practice?.state === "waiting"
                        ? "Practice queued"
                        : r.status === "accepted"
                          ? "Accepted"
                          : "Received",
            },
            {
              title: "Details",
              cell: (r) =>
                r.reason ||
                (r.steps.practice?.ahead != null
                  ? `${r.steps.practice.ahead} jobs ahead`
                  : r.steps.submit?.state === "failed" || r.steps.practice?.state === "failed"
                    ? "Job failed; contact an organiser"
                    : "—"),
            },
          ]}
        />
      ) : (
        <Empty>No submissions yet.</Empty>
      )}
      <h3>Your matches</h3>
      <MatchList matches={data.matches} />
      {data.matches.map(
        (m) =>
          m.my_bot && (
            <p key={m.id}>
              {m.A} vs {m.B}: Timeouts {m.my_bot.timeout} · Crashes {m.my_bot.crash} · Invalid
              actions {m.my_bot.invalid} · Illegal moves {m.my_bot.illegal}
            </p>
          ),
      )}
    </div>
  );
}

export function LiveHall() {
  const { data, error } = useLive(api.standings);
  const [tab, setTab] = useState("practice");
  if (!data) return error ? <Notice tone="error">{error.message}</Notice> : <Loading />;
  return (
    <div class="stack">
      {error && <Notice tone="error">{error.message} Information may be out of date.</Notice>}
      <Tabs
        label="Standings"
        tabs={[
          { name: "practice", title: "Practice" },
          { name: "checkpoint", title: "Checkpoint" },
          { name: "round_one", title: "Round 1" },
          { name: "bracket", title: "Bracket" },
        ]}
        current={tab}
        onChange={setTab}
      />
      {tab === "practice" &&
        (data.elo.length ? (
          <Table
            caption="Practice Elo"
            rows={data.elo}
            rowKey={(r) => r.name}
            columns={[
              { title: "Rank", cell: (r) => r.rank },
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

export function LiveArena() {
  const [tab, setTab] = useState("practice");
  const team = useLive(api.team);
  const checkpoint = useLive(api.runCheckpointMatches);
  const round = useLive(api.runRoundOneMatches);
  const standings = useLive(api.standings);
  let matches: Match[];
  let error: ApiError | null;
  let loading: boolean;
  if (tab === "practice") {
    matches = team.data?.matches.filter((m) => m.kind === "practice") ?? [];
    error =
      team.error && team.error.status !== 401 && team.error.status !== 403 ? team.error : null;
    loading = !team.data && !team.error;
  } else if (tab === "checkpoint") {
    matches = checkpoint.data ?? [];
    error = checkpoint.error;
    loading = !checkpoint.data && !error;
  } else if (tab === "round_one") {
    matches = round.data ?? [];
    error = round.error;
    loading = !round.data && !error;
  } else {
    matches = standings.data?.bracket?.series.flatMap((s) => s.games) ?? [];
    error = standings.error;
    loading = !standings.data && !error;
  }
  return (
    <div class="stack">
      <Tabs
        label="Matches"
        tabs={[
          { name: "practice", title: "Your practice" },
          { name: "checkpoint", title: "Checkpoint" },
          { name: "round_one", title: "Round 1" },
          { name: "bracket", title: "Bracket" },
        ]}
        current={tab}
        onChange={setTab}
      />
      {tab === "practice" && team.error && [401, 403].includes(team.error.status) ? (
        <Empty>Sign in to see your practice matches.</Empty>
      ) : error ? (
        <Notice tone="error">{error.message}</Notice>
      ) : loading ? (
        <Loading />
      ) : (
        <MatchList matches={matches} />
      )}
    </div>
  );
}
