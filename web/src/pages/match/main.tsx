import "../team/public.css";
import { useCallback } from "preact/hooks";
import { api, useLive } from "../../api";
import {
  BotDiagnostics,
  Button,
  Empty,
  Loading,
  Notice,
  Panel,
  ReplayFrame,
  outcome,
} from "../../ui";
import { start } from "../start";
import { watchLiveHref } from "../team/navigation";
import { useSessionRefresh } from "../team/session";

function MatchPage() {
  const id = new URLSearchParams(location.search).get("id");
  return (
    <main class="roman sheet public-page">
      <nav class="public-nav" aria-label="Page navigation">
        <a href="/">← Colosseum</a>
        <a href="/standings">Standings</a>
        <a
          class="public-nav-live"
          href={watchLiveHref(id?.trim() ? `/match?id=${encodeURIComponent(id)}` : "/")}
        >
          Watch live <span aria-hidden="true">↗</span>
        </a>
      </nav>
      <h1>Match</h1>
      <Panel>
        {!id?.trim() ? <Empty>No match selected.</Empty> : <MatchDetails key={id} id={id} />}
      </Panel>
    </main>
  );
}
function MatchDetails({ id }: { id: string }) {
  const load = useCallback(() => api.match(id), [id]);
  const { data, error, reload } = useLive(load);
  useSessionRefresh(reload);
  if (error?.status === 404) return <Empty>This match is unavailable.</Empty>;
  if (error)
    return (
      <>
        <Notice tone="error">{error.message}</Notice>
        <Button onClick={reload}>Retry</Button>
      </>
    );
  if (!data) return <Loading />;
  return (
    <div class="stack">
      <h2>
        {data.A} vs {data.B}
      </h2>
      <p>
        {outcome(data)}
        {data.result && ` · ${data.result.turn} turns`}
      </p>
      <BotDiagnostics {...data} />
      {data.has_replay ? (
        <ReplayFrame match={data} mode="full" />
      ) : (
        <Empty>Replay unavailable.</Empty>
      )}
    </div>
  );
}

start(MatchPage);
