import "../../styles/roman.css";
import "./admin.css";
import { useState } from "preact/hooks";
import { api, useLive } from "../../api";
import { PasswordForm } from "../../stage/PasswordForm";
import { Button, Loading, Notice, Status, Tabs } from "../../ui";
import { start } from "../start";
import { EventTab } from "./EventTab";
import { ShowTab } from "./ShowTab";
import { TeamsTab } from "./TeamsTab";
import { Undecided } from "./Undecided";
import { LiveRuling } from "./LiveRuling";

const TABS = [
  { name: "event", title: "Tournament" },
  { name: "show", title: "Stage" },
  { name: "teams", title: "Teams" },
] as const;

function AdminPage() {
  const { data: page, error, reload } = useLive(api.admin);
  const [tab, setTab] = useState<(typeof TABS)[number]["name"]>("event");

  if (error && (error.status === 401 || error.status === 403)) {
    return (
      <main class="roman sheet admin">
        <PasswordForm
          title="Organisers"
          note="This page runs the event."
          signIn={api.signInAdmin}
        />
      </main>
    );
  }
  return (
    <main class="roman admin">
      <header class="admin-top">
        <h1>Organisers</h1>
        {page && (
          <Status tone={!page.host.connected || page.host.problem ? "bad" : "good"}>
            {page.host.problem
              ? "Match machine needs you"
              : page.host.connected
                ? "Match machine connected"
                : "Match machine not connected"}
          </Status>
        )}
        <a
          href="/tv"
          target="gladaitor-tv"
          onClick={(event) => {
            // A window of its own can be dragged to the projector. If it is blocked, the
            // link opens a tab as usual.
            if (open("/tv", "gladaitor-tv", "popup,width=1280,height=720")) event.preventDefault();
          }}
        >
          Present on the big screen
        </a>
        <a href="/standings" target="_blank">
          Open the standings
        </a>
        <Button
          onClick={() => {
            void api.signOut().finally(() => {
              location.reload();
            });
          }}
        >
          Sign out
        </Button>
      </header>
      <Tabs label="Sections" tabs={[...TABS]} current={tab} onChange={setTab} />
      {error && <Notice tone="error">{error.message} What you see may be out of date.</Notice>}
      {!page && !error && <Loading />}
      {page && <Undecided matches={page.undecided} reload={reload} />}
      {page && <LiveRuling />}
      {page && tab === "event" && <EventTab page={page} reload={reload} />}
      {page && tab === "show" && <ShowTab page={page} reload={reload} />}
      {page && tab === "teams" && <TeamsTab page={page} reload={reload} />}
    </main>
  );
}

start(AdminPage);
