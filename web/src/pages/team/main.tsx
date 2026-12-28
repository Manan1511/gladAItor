import { Empty, Panel } from "../../ui";
import { start } from "../start";

function TeamPage() {
  return (
    <main>
      <h1>GladAItor</h1>
      <Panel>
        <Empty>Not built yet.</Empty>
      </Panel>
    </main>
  );
}

// Opt in locally with --mode b1. Normal builds drop the entire review entry.
if (import.meta.env.MODE === "b1") {
  void import("./b1/Review").then(({ Review }) => {
    start(Review);
  });
} else {
  start(TeamPage);
}
