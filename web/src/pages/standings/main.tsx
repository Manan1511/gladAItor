import { Empty, Panel } from "../../ui";
import { start } from "../start";

function StandingsPage() {
  return (
    <main>
      <h1>Standings</h1>
      <Panel>
        <Empty>Not built yet.</Empty>
      </Panel>
    </main>
  );
}

start(StandingsPage);
