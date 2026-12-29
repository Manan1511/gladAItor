import { useEffect, useRef, useState } from "preact/hooks";
import { api, useLive } from "../../api";
import { start } from "../start";
import { World } from "./b1/Review";
import { takeEntrance } from "./entrance";
import { clearRoomContext } from "./navigation";
import { useSessionRefresh } from "./session";

function TeamPage() {
  const { data: session, error, reload } = useLive(api.session);
  useSessionRefresh(reload);
  const [entrance, setEntrance] = useState<boolean | null>(null);
  const identity = session ? `${session.role}:${session.team ?? ""}` : null;
  const lastIdentityRef = useRef<string | null>(null);

  useEffect(() => {
    if (identity === null) return;
    if (lastIdentityRef.current !== null && lastIdentityRef.current !== identity) {
      // Reopen the identity-bound event stream after an externally changed session.
      clearRoomContext();
      location.reload();
    }
    lastIdentityRef.current = identity;
  }, [identity]);

  useEffect(() => {
    if (session && entrance === null) {
      if (session.role !== "team") clearRoomContext();
      setEntrance(takeEntrance(session));
    }
  }, [session, entrance]);

  return <World key={identity ?? "loading"} account={{ session, error, reload, entrance }} />;
}

// Opt in locally with --mode b1.
if (import.meta.env.MODE === "b1") {
  void import("./b1/Panels").then(({ Review }) => {
    start(Review);
  });
} else {
  start(TeamPage);
}
