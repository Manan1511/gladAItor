import "../../styles/roman.css";
import "../team/b1/preview.css";
import "../team/b1/world.css";
import "../team/public.css";
import { Panel } from "../../ui";
import { LiveHall } from "../team/live";
import { start } from "../start";

function StandingsPage() {
  return (
    <main class="roman sheet public-page">
      <p>
        <a href="/">← Colosseum</a> · <a href="/tv">Watch live</a>
      </p>
      <h1>Hall of Fame</h1>
      <Panel>
        <LiveHall />
      </Panel>
    </main>
  );
}
start(StandingsPage);
