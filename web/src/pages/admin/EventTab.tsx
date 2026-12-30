import { useState } from "preact/hooks";
import { api, type AdminPage, type ControlKind, type Job } from "../../api";
import { Button, ConfirmDialog, Empty, Notice, Panel, Progress, Status, Table } from "../../ui";
import { useAction } from "./action";
import { JOB_NAMES, When, duration } from "./words";

const STEPS: { kind: ControlKind; what: string; warning?: string }[] = [
  {
    kind: "lock",
    what: "Closes submissions.",
    warning:
      "Teams can upload nothing more from this moment. Uploads that already arrived are still checked.",
  },
  {
    kind: "round_one",
    what: "Starts live on the big screen. Every bot plays 6 random opponents.",
    warning: "Open the big screen before starting. Round 1 can be played only once.",
  },
  {
    kind: "round_two",
    what: "Draws the qualifiers at random and plays through the quarterfinals.",
    warning: "Round 2 stops when four teams remain. Open the big screen before starting.",
  },
  {
    kind: "round_three",
    what: "Plays the semifinals and final. With fewer qualifiers it starts at the first round that fits.",
    warning: "Open the big screen before starting. The final decides the champion.",
  },
];
const CLEAR_LOCK =
  "First make sure no other copy of the match machine is running: check its window and that Docker shows no running bots. Clearing the lock while one runs can damage the event.";
const RECENT = 20;

export function EventTab({ page, reload }: { page: AdminPage; reload: () => void }) {
  const { problem, run } = useAction(reload);
  const [asking, setAsking] = useState<{ title: string; text: string; yes: () => void } | null>(
    null,
  );
  const close = () => {
    setAsking(null);
  };
  const begin = (kind: ControlKind, warning?: string) => {
    const go = () => {
      close();
      run(() => api.startJob(kind));
    };
    if (warning === undefined) go();
    else setAsking({ title: JOB_NAMES[kind], text: warning, yes: go });
  };
  const cancel = (job: Job) => {
    const go = () => {
      close();
      run(() => api.cancelJob(job.id));
    };
    if (job.kind !== "submit") go();
    else setAsking({ title: "Cancel this check", text: "The team's upload is rejected.", yes: go });
  };

  const running = page.jobs.find((job) => job.state === "running");
  const currentJobs = page.jobs.filter(
    (job) => job.kind !== "practice" && job.kind !== "checkpoint",
  );
  const waiting = page.queue.flatMap((id) => currentJobs.find((job) => job.id === id) ?? []);
  const failed = currentJobs.filter((job) => job.state === "failed");
  const finished = page.jobs.filter((job) => ["done", "cancelled"].includes(job.state));

  return (
    <>
      {problem !== null && <Notice tone="error">{problem}</Notice>}
      {page.host.problem !== null && (
        <Notice tone="error">
          <p>
            The match machine stopped in the middle of something and left its event locked. Nothing
            runs until the lock is cleared. It says: {page.host.problem}
          </p>
          <Button
            kind="danger"
            blocked={page.controls.clear_lock}
            onClick={() => {
              begin("clear_lock", CLEAR_LOCK);
            }}
          >
            Clear the lock
          </Button>
        </Notice>
      )}
      <div class="admin-columns">
        <Panel title="Tournament">
          <ol class="admin-steps">
            {STEPS.map(({ kind, what, warning }) => (
              <li key={kind}>
                <div>
                  <h3>{JOB_NAMES[kind]}</h3>
                  <p>{what}</p>
                </div>
                <Button
                  kind={warning === undefined ? "main" : "danger"}
                  blocked={page.controls[kind]}
                  onClick={() => {
                    begin(kind, warning);
                  }}
                >
                  {JOB_NAMES[kind]}
                </Button>
              </li>
            ))}
          </ol>
        </Panel>
        <div class="stack">
          <Panel title="Now">
            {running ? (
              <>
                <h3>
                  {JOB_NAMES[running.kind]} {running.team}
                </h3>
                <Progress label="Matches" done={running.done} total={running.total} />
                {page.seconds_left !== null && <p>About {duration(page.seconds_left)} left</p>}
              </>
            ) : (
              <Empty>
                {page.host.connected
                  ? "The match machine is resting."
                  : "The match machine is away."}
              </Empty>
            )}
            <p>
              Last backup:{" "}
              {page.host.last_backup ? <When iso={page.host.last_backup} /> : "none yet"}
            </p>
            <Button
              blocked={page.controls.backup}
              onClick={() => {
                begin("backup");
              }}
            >
              Back up now
            </Button>
          </Panel>
          {failed.length > 0 && (
            <Panel title="Failed">
              {failed.map((job) => (
                <Notice key={job.id} tone="error">
                  <h3>
                    {JOB_NAMES[job.kind]} {job.team}
                  </h3>
                  <p>{job.error}</p>
                  <Button
                    kind="main"
                    onClick={() => {
                      run(() => api.retryJob(job.id));
                    }}
                  >
                    Try again
                  </Button>{" "}
                  <Button
                    onClick={() => {
                      cancel(job);
                    }}
                  >
                    Give up
                  </Button>
                </Notice>
              ))}
            </Panel>
          )}
          <Panel title="Waiting">
            {waiting.length === 0 ? (
              <Empty>Nothing is waiting.</Empty>
            ) : (
              <ol class="admin-queue">
                {waiting.map((job) => (
                  <li key={job.id}>
                    <span>
                      {JOB_NAMES[job.kind]} {job.team}
                    </span>
                    <Button
                      onClick={() => {
                        cancel(job);
                      }}
                    >
                      Cancel
                    </Button>
                  </li>
                ))}
              </ol>
            )}
          </Panel>
        </div>
      </div>
      <Panel title="Finished">
        <Table
          caption="Latest jobs"
          rows={finished.slice(0, RECENT)}
          rowKey={(job) => job.id}
          columns={[
            { title: "Job", cell: (job) => job.label ?? JOB_NAMES[job.kind] },
            { title: "Team", cell: (job) => job.team ?? "" },
            {
              title: "Outcome",
              cell: (job) => (job.state === "done" ? <Status tone="good">done</Status> : job.state),
            },
            { title: "Matches", cell: (job) => job.total ?? "", number: true },
            {
              title: "Finished",
              cell: (job) => (job.finished ? <When iso={job.finished} /> : ""),
            },
          ]}
        />
      </Panel>
      {asking && (
        <ConfirmDialog
          title={`${asking.title}?`}
          confirm={asking.title}
          onConfirm={asking.yes}
          onClose={close}
        >
          <p>{asking.text}</p>
        </ConfirmDialog>
      )}
    </>
  );
}
