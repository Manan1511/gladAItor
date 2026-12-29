import "../../styles/roman.css";
import "../team/b1/preview.css";
import "../team/b1/world.css";
import "../team/public.css";
import { useCallback } from "preact/hooks";
import { api, useLive } from "../../api";
import { Empty, Loading, Notice, Panel, ReplayFrame, outcome } from "../../ui";
import { start } from "../start";

function MatchPage() {
  const id = new URLSearchParams(location.search).get("id");
  const load = useCallback(() => api.match(id ?? ""), [id]);
  const { data, error } = useLive(load);
  return (
    <main class="roman sheet public-page">
      <p>
        <a href="/">← Colosseum</a> · <a href="/standings">Standings</a>
      </p>
      <h1>Match</h1>
      <Panel>
        {!id ? (
          <Empty>No match selected.</Empty>
        ) : error ? (
          <Notice tone="error">{error.message}</Notice>
        ) : !data ? (
          <Loading />
        ) : (
          <div class="stack">
            <h2>
              {data.A} vs {data.B}
            </h2>
            <p>
              {outcome(data)}
              {data.result && ` · ${data.result.turn} turns`}
            </p>
            {data.my_bot && (
              <p>
                Your bot · Timeouts {data.my_bot.timeout} · Crashes {data.my_bot.crash} · Invalid
                actions {data.my_bot.invalid} · Illegal moves {data.my_bot.illegal}
              </p>
            )}
            {data.my_failures?.map((failure, i) => (
              <p key={i}>
                {failure.kind}
                {failure.turn != null && ` · turn ${failure.turn}`}
              </p>
            ))}
            {data.has_replay ? (
              <ReplayFrame match={data} mode="full" />
            ) : (
              <Empty>Replay unavailable.</Empty>
            )}
          </div>
        )}
      </Panel>
    </main>
  );
}
start(MatchPage);
