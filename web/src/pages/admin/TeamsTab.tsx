import { useState } from "preact/hooks";
import { api, type AdminPage, type Team } from "../../api";
import { Button, ConfirmDialog, Empty, Field, Notice, Panel, Status, Table } from "../../ui";
import { useAction } from "./action";
import { When } from "./words";

const RECENT = 50;

export function TeamsTab({ page, reload }: { page: AdminPage; reload: () => void }) {
  const { problem, run } = useAction(reload);
  const [name, setName] = useState("");
  const [shown, setShown] = useState<string[]>([]);
  const [asking, setAsking] = useState<{ team: string; what: "code" | "out" } | null>(null);
  const close = () => {
    setAsking(null);
  };
  const newest = (team: Team) =>
    page.uploads.find((upload) => upload.team === team.name && upload.status === "accepted");
  const show = (team: string) => {
    setShown((before) => [...before, team]);
  };

  return (
    <>
      {problem !== null && <Notice tone="error">{problem}</Notice>}
      <Panel title="Teams">
        <form
          class="admin-row"
          onSubmit={(event) => {
            event.preventDefault();
            const team = name.trim();
            run(
              () => api.createTeam(team),
              () => {
                setName("");
                show(team);
              },
            );
          }}
        >
          <Field label="New team" value={name} onInput={setName} autocomplete="off" />
          <Button type="submit" kind="main">
            Add team
          </Button>
        </form>
        {page.teams.length === 0 ? (
          <Empty>No teams yet.</Empty>
        ) : (
          <div class="table-wrap">
            <Table
              caption={`${page.teams.length} teams`}
              rows={page.teams}
              rowKey={(team) => team.name}
              columns={[
                { title: "Team", cell: (team) => team.name },
                {
                  title: "Join code",
                  cell: (team) =>
                    shown.includes(team.name) ? (
                      <code>{team.code}</code>
                    ) : (
                      <Button
                        onClick={() => {
                          show(team.name);
                        }}
                      >
                        Show
                      </Button>
                    ),
                },
                {
                  title: "Bot",
                  cell: (team) => {
                    const upload = newest(team);
                    return upload ? `v${upload.version ?? "?"}, ${upload.weapon ?? ""}` : "none";
                  },
                },
                {
                  title: "State",
                  cell: (team) =>
                    team.disqualified ? (
                      <Status tone="bad">Disqualified</Status>
                    ) : (
                      <Status tone="good">Competing</Status>
                    ),
                },
                {
                  title: "Change",
                  cell: (team) => (
                    <div class="admin-row">
                      <Button
                        onClick={() => {
                          setAsking({ team: team.name, what: "code" });
                        }}
                      >
                        New code
                      </Button>
                      {team.disqualified ? (
                        <Button
                          onClick={() => {
                            run(() => api.disqualify(team.name, false));
                          }}
                        >
                          Let back in
                        </Button>
                      ) : (
                        <Button
                          kind="danger"
                          onClick={() => {
                            setAsking({ team: team.name, what: "out" });
                          }}
                        >
                          Disqualify
                        </Button>
                      )}
                    </div>
                  ),
                },
              ]}
            />
          </div>
        )}
      </Panel>
      <Panel title="Uploads">
        {page.uploads.length === 0 ? (
          <Empty>No uploads yet.</Empty>
        ) : (
          <div class="table-wrap">
            <Table
              caption="Newest first"
              rows={page.uploads.slice(0, RECENT)}
              rowKey={(upload) => upload.id}
              columns={[
                { title: "Team", cell: (upload) => upload.team },
                { title: "Received", cell: (upload) => <When iso={upload.received} /> },
                {
                  title: "State",
                  cell: ({ status, version }) =>
                    status === "accepted" ? (
                      <Status tone="good">Accepted as v{version}</Status>
                    ) : status === "rejected" ? (
                      <Status tone="bad">Rejected</Status>
                    ) : (
                      <Status tone="waiting">Not checked yet</Status>
                    ),
                },
                { title: "Reason", cell: (upload) => upload.reason },
                {
                  title: "Code",
                  cell: (upload) => (
                    <a href={api.uploadUrl(upload.id)} download>
                      Download
                    </a>
                  ),
                },
              ]}
            />
          </div>
        )}
      </Panel>
      {asking?.what === "code" && (
        <ConfirmDialog
          title="New join code?"
          confirm="Make a new code"
          onClose={close}
          onConfirm={() => {
            close();
            run(
              () => api.resetCode(asking.team),
              () => {
                show(asking.team);
              },
            );
          }}
        >
          <p>{asking.team} is signed out everywhere and its old code stops working.</p>
        </ConfirmDialog>
      )}
      {asking?.what === "out" && (
        <ConfirmDialog
          title={`Disqualify ${asking.team}?`}
          confirm="Disqualify"
          onClose={close}
          onConfirm={() => {
            close();
            run(() => api.disqualify(asking.team, true));
          }}
        >
          <p>
            The team can no longer upload, and it disappears from the public pages and the stage. It
            is left out of rounds 2 and 3. If those are already played, play them again on the
            Tournament page and its opponent goes through. You can let it back in.
          </p>
        </ConfirmDialog>
      )}
    </>
  );
}
