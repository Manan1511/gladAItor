import "../team/public.css";
import { useState } from "preact/hooks";
import { Panel } from "../../ui";
import { LiveHall } from "../team/live";
import { hallTab, watchLiveHref, type HallTab } from "../team/navigation";
import { start } from "../start";

function StandingsPage() {
  const [tab, setTab] = useState(() => hallTab(new URLSearchParams(location.search).get("tab")));
  function selectTab(next: HallTab) {
    history.replaceState(history.state, "", `/standings?tab=${next}`);
    setTab(next);
  }
  return (
    <main class="roman sheet public-page">
      <p>
        <a href="/">← Colosseum</a> ·{" "}
        <a href={watchLiveHref(`/standings?tab=${tab}`)}>Watch live</a>
      </p>
      <h1>Hall of Fame</h1>
      <Panel>
        <LiveHall tab={tab} onTabChange={selectTab} />
      </Panel>
    </main>
  );
}
start(StandingsPage);
