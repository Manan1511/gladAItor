import type { ComponentChildren } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Live, Session } from "../../../api";
import { Button, Dialog, Notice } from "../../../ui";
import "../public.css";
import "./world.css";
import entrance from "./art/entrance.webp";
import armoury from "./art/armoury.webp";
import hall from "./art/hall.webp";
import arena from "./art/arena.webp";
import { animateTurn, wrap } from "./panorama";
import { animateWalk } from "./walk";
import { LiveArmoury, LiveHall, LiveArena, LiveSignIn } from "../live";
import { HandbookReader } from "../HandbookReader";

import {
  restoreRoomContext,
  saveRoomContext,
  watchLiveHref,
  type ArenaTab,
  type HallTab,
} from "../navigation";

const rooms = [
  {
    name: "Armoury",
    art: armoury,
    action: "Submit your bot",
    title: "Submit your bot",
    icon: "swords",
  },
  {
    name: "Hall of Fame",
    art: hall,
    action: "View standings",
    title: "Hall of Fame",
    icon: "cup",
    outline: {
      viewBox: "0 0 142 157",
      path: "M47 2H101V7H118V22H113V29H107V35H98V42H88V49H81V58H86V72H115V78H132V122H138V155H3V122H9V78H25V72H58V58H63V49H56V42H46V35H37V29H31V22H26V7H47Z",
    },
  },
  {
    name: "Arena",
    art: arena,
    action: "View matches",
    title: "Match history",
    icon: "arena",
    outline: {
      viewBox: "0 0 98 131",
      path: "M1 130V39H4V28H9V20H16V13H24V7H35V2H63V7H74V13H82V20H89V28H94V39H97V130Z",
    },
  },
] as const;
/** How far a finger moves, in pixels, to turn to the next room. */
const SWIPE = 50;
const ART_TIMEOUT_MS = 8000;
const paths = {
  swords:
    "M2 2h5v2h2v2h2v3H9V8H7V6H5v2h2v2h2v2l-2 2-5-6zm20 0v6L9 20l1 2H7l-2-2-2 2-2-2 2-2-2-2v-2l3 1L17 2zM15 11l5 5 2-2v3l-2 2 2 2-2 2-3-3-2 2h-2l1-3-3-3z",
  cup: "M6 3h12v2h4v6h-2v2h-3v2h-4v4h4v2H7v-2h4v-4H7v-2H4v-2H2V5h4zm0 4H4v4h2zm12 0v4h2V7z",
  arena: "M4 4h16v2h2v14H2V6h2zm0 4v10h3v-6h2v-2h6v2h2v6h3V8h-2V6H6v2zm5 10h6v-5H9z",
  arrow: "M3 11h13V9h-2V7h-2V5h3v2h2v2h2v2h2v2h-2v2h-2v2h-2v2h-3v-2h2v-2h2v-2H3z",
  wreath:
    "M11 20H9v-2H6v-2H4v-3H2V8h2v4h3v3h3v3h4v-3h3v-3h3V8h2v5h-2v3h-2v2h-3v2h-2v2h-2zM5 5h2v4H5zM7 3h3v2H7zM17 5h2v4h-2zM14 3h3v2h-3z",
};
function Icon({ name }: { name: keyof typeof paths }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" shape-rendering="crispEdges">
      <path fill="currentColor" fill-rule="evenodd" d={paths[name]} />
    </svg>
  );
}

type Account = { session: Session | null; entrance: boolean | null } & Pick<
  Live<Session>,
  "error" | "reload"
>;

export function World({
  account,
  preview,
}:
  | { account: Account; preview?: never }
  | {
      account?: never;
      preview: { signIn: ComponentChildren; roomPanel: (room: number) => ComponentChildren };
    }) {
  const session = account?.session;
  const team = session?.role === "team" ? session.team : null;
  const signedIn = team !== null;
  const animateEntrance = account?.entrance;
  const live = account !== undefined;
  const [stage, setStage] = useState<"gate" | "walking" | "inside">("gate");
  const [restored] = useState(() => (team ? restoreRoomContext(team) : null));
  const [room, setRoom] = useState(restored?.room ?? 0);
  const [hall, setHall] = useState<HallTab>(restored?.hall ?? "round_one");
  const [arenaTab, setArenaTab] = useState<ArenaTab>(restored?.arena ?? "own");
  const [direction, setDirection] = useState(0);
  const [handbookOpen, setHandbookOpen] = useState(false);
  const [panel, setPanel] = useState<"sign" | "room" | null>(restored?.roomOpen ? "room" : null);
  const [artStatus, setArtStatus] = useState<Record<string, "ready" | "failed">>({});
  const [reduced, setReduced] = useState(
    () => matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  const world = useRef<HTMLElement>(null);
  const gesture = useRef({ last: -Infinity, delta: 0, used: false });
  const openerRef = useRef<HTMLElement | null>(null);
  const current = rooms[room] ?? rooms[0];
  const inside = stage === "inside";
  const showGate = !inside && (!live || !session || !signedIn || animateEntrance);
  const ready = artStatus[entrance] === "ready" && artStatus[armoury] === "ready";
  const failed = artStatus[entrance] === "failed" || artStatus[armoury] === "failed";
  const roomArtPending = rooms.some(({ art }) => artStatus[art] === undefined);
  const roomArtFailed = rooms.some(({ art }) => artStatus[art] === "failed");
  const canTurn = rooms.every(({ art }) => artStatus[art] === "ready");

  useEffect(() => {
    if (team && inside)
      saveRoomContext(team, { room, roomOpen: panel === "room", hall, arena: arenaTab });
  }, [team, inside, room, panel, hall, arenaTab]);

  useEffect(() => {
    const media = matchMedia("(prefers-reduced-motion: reduce)");
    const sync = () => {
      setReduced(media.matches);
      if (media.matches) setStage((current) => (current === "walking" ? "inside" : current));
    };
    media.addEventListener("change", sync);
    return () => {
      media.removeEventListener("change", sync);
    };
  }, []);
  useEffect(() => {
    if (!signedIn || animateEntrance == null || stage !== "gate") return;
    if (!animateEntrance || reduced || failed) {
      setStage("inside");
      return;
    }
    if (ready) {
      setStage("walking");
      return;
    }
    const timeout = setTimeout(() => {
      setStage("inside");
    }, ART_TIMEOUT_MS);
    return () => {
      clearTimeout(timeout);
    };
  }, [signedIn, animateEntrance, stage, ready, reduced, failed]);

  useLayoutEffect(() => {
    if (stage !== "walking" || !world.current) return;
    return animateWalk(world.current, () => {
      setStage("inside");
    });
  }, [stage]);

  useLayoutEffect(() => {
    if (inside && !direction)
      world.current
        ?.querySelector<HTMLButtonElement>("[aria-current=location]")
        ?.focus({ preventScroll: true });
  }, [inside, room, direction]);
  useLayoutEffect(() => {
    if (!direction || !world.current) return;
    const finish = () => {
      setRoom(wrap(room + direction));
      setDirection(0);
    };
    if (reduced || !canTurn) finish();
    else return animateTurn(world.current, room, direction, finish);
  }, [direction, room, reduced, canTurn]);

  useLayoutEffect(() => {
    if (!inside || handbookOpen) return;
    function wheel(event: WheelEvent) {
      if (event.ctrlKey || !event.deltaY) return;
      const g = gesture.current;
      const now = performance.now();
      if (now - g.last > 220) {
        g.delta = 0;
        g.used = false;
      }
      g.last = now;
      if (panel || direction) g.used = true;
      if (panel) return;
      event.preventDefault();
      if (g.used) return;
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? innerHeight : 1;
      if (Math.sign(event.deltaY) !== Math.sign(g.delta)) g.delta = 0;
      g.delta += event.deltaY * unit;
      if (Math.abs(g.delta) >= 28) {
        g.used = true;
        setDirection(Math.sign(g.delta));
      }
    }
    function key(event: KeyboardEvent) {
      if (panel || direction || event.repeat || event.metaKey || event.ctrlKey || event.altKey)
        return;
      if (["ArrowDown", "ArrowRight"].includes(event.key)) setDirection(1);
      else if (["ArrowUp", "ArrowLeft"].includes(event.key)) setDirection(-1);
      else return;
      event.preventDefault();
    }
    let from: Touch | undefined;
    function touchStart(event: TouchEvent) {
      from = event.touches.length === 1 ? event.touches[0] : undefined;
    }
    function touchEnd(event: TouchEvent) {
      const to = event.changedTouches[0];
      if (!from || !to || panel || direction) return;
      const across = to.clientX - from.clientX;
      const down = to.clientY - from.clientY;
      from = undefined;
      if (Math.abs(across) >= SWIPE && Math.abs(across) > 2 * Math.abs(down)) {
        setDirection(across < 0 ? 1 : -1);
      }
    }
    window.addEventListener("touchstart", touchStart, { passive: true });
    window.addEventListener("touchend", touchEnd);
    window.addEventListener("wheel", wheel, { passive: false });
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("touchstart", touchStart);
      window.removeEventListener("touchend", touchEnd);
      window.removeEventListener("wheel", wheel);
      window.removeEventListener("keydown", key);
    };
  }, [inside, direction, panel, handbookOpen]);

  function open(button: HTMLElement, kind: "sign" | "room") {
    openerRef.current = button;
    setPanel(kind);
  }
  function openHandbook(button: HTMLButtonElement) {
    button.focus({ preventScroll: true });
    setHandbookOpen(true);
  }
  function artwork(src: string) {
    function report(status: "ready" | "failed") {
      setArtStatus((current) =>
        current[src] === status ? current : { ...current, [src]: status },
      );
    }
    return {
      onLoad(event: { currentTarget: HTMLImageElement }) {
        void event.currentTarget.decode().then(
          () => {
            report("ready");
          },
          () => {
            report("failed");
          },
        );
      },
      onError: () => {
        report("failed");
      },
    };
  }
  return (
    <main class={`roman world ${stage} ${direction ? "turning" : ""}`} ref={world} data-room={room}>
      {showGate && (
        <img class="gate-art" alt="" src={entrance} fetchPriority="high" {...artwork(entrance)} />
      )}
      {rooms.map(
        (r, i) =>
          (inside || (showGate && i === 0)) && (
            <img
              key={r.name}
              src={r.art}
              fetchPriority={room === i ? "auto" : "low"}
              alt=""
              class="room-art"
              hidden={room !== i}
              {...artwork(r.art)}
            />
          ),
      )}
      {inside && (
        <>
          <canvas hidden={!direction} aria-hidden="true" />
          {rooms.map((r, i) => (
            <div class="plaque" aria-hidden="true" hidden={!direction && room !== i} key={r.name}>
              {r.name}
            </div>
          ))}
          <div class="art-frame" hidden={!!direction}>
            <button
              class="hotspot"
              onClick={(e) => {
                open(e.currentTarget, "room");
              }}
            >
              {"outline" in current && (
                <svg
                  class="hotspot-outline"
                  viewBox={current.outline.viewBox}
                  aria-hidden="true"
                  focusable="false"
                >
                  <path d={current.outline.path} vector-effect="non-scaling-stroke" />
                </svg>
              )}
              <span class="plate">
                <Icon name={room === 1 ? "wreath" : current.icon} />
                {current.action}
              </span>
            </button>
          </div>
          <div class="compass">
            <nav
              aria-label="Colosseum destinations"
              class="plate"
              aria-busy={roomArtPending || !!direction}
            >
              {rooms.map((r, i) => (
                <button
                  key={r.name}
                  aria-current={i === room ? "location" : undefined}
                  aria-disabled={artStatus[r.art] !== "ready" || !!direction}
                  disabled={artStatus[r.art] !== "ready" || !!direction}
                  onClick={() => {
                    if (!direction && room !== i) setDirection(wrap(room + 1) === i ? 1 : -1);
                  }}
                >
                  <Icon name={r.icon} />
                  {r.name}
                </button>
              ))}
            </nav>
            <div
              class={`plate hint ${roomArtPending || roomArtFailed ? "loading" : ""}`}
              role={roomArtPending || roomArtFailed ? "status" : undefined}
            >
              <span>{room * 120}°</span>
              {canTurn
                ? "Scroll or use ← → to turn"
                : roomArtFailed
                  ? "Some rooms did not load."
                  : "Preparing the rooms…"}
            </div>
          </div>
        </>
      )}
      {stage !== "walking" && (
        <header class="hud">
          <div class="plate">
            <Icon name="wreath" />
            {inside ? "GladAItor" : "The Colosseum"}
          </div>
          {(inside || !live) && (
            <button
              class="plate"
              disabled={!!direction}
              onClick={(e) => {
                open(e.currentTarget, "sign");
              }}
            >
              {live ? "Team account" : "Sign In"}
            </button>
          )}
          <button
            class="plate"
            type="button"
            onClick={(event) => {
              openHandbook(event.currentTarget);
            }}
          >
            Field handbook
          </button>
          <a class="plate" href={watchLiveHref("/")}>
            Watch live
          </a>
          {live && !inside && (
            <a class="plate" href="/standings">
              Standings
            </a>
          )}
        </header>
      )}
      {stage === "gate" && (
        <section class="welcome">
          <div class="title">
            <p>AI bot competition</p>
            <h1>
              Glad<span>AI</span>tor
            </h1>
          </div>
          <div class="gate-actions">
            {account ? (
              account.error && !session ? (
                <div class="gate-status">
                  <Notice tone="error">{account.error.message}</Notice>
                  <Button onClick={account.reload}>Retry</Button>
                </div>
              ) : !session || signedIn ? (
                <p class="plate" role="status">
                  {signedIn ? "Opening the gates…" : "Checking your session…"}
                </p>
              ) : session.role === "public" ? (
                <button
                  class="enter"
                  onClick={(e) => {
                    open(e.currentTarget, "sign");
                  }}
                >
                  Sign In <Icon name="arrow" />
                </button>
              ) : (
                <div class="gate-status">
                  <span class="plate">Signed in as {session.role}.</span>
                  <a class="plate" href={session.role === "admin" ? "/admin" : "/tv"}>
                    {session.role === "admin" ? "Open organiser controls" : "Open the big screen"}
                  </a>
                </div>
              )
            ) : failed ? (
              <p class="plate" role="alert">
                Artwork unavailable. Reload to retry.
              </p>
            ) : (
              <button
                class="enter"
                disabled={!ready}
                onClick={() => {
                  setStage(reduced ? "inside" : "walking");
                }}
              >
                {ready ? "Enter the Colosseum" : "Opening the gates…"} <Icon name="arrow" />
              </button>
            )}
          </div>
        </section>
      )}
      {panel && (inside || panel === "sign") && (
        <Dialog
          title={panel === "sign" ? (signedIn ? "Team account" : "Sign In") : current.title}
          onClose={() => {
            setPanel(null);
            (
              openerRef.current ?? world.current?.querySelector<HTMLButtonElement>(".hotspot")
            )?.focus();
          }}
        >
          {account && panel === "room" && (
            <p>
              <a class="plate" href={watchLiveHref("/")}>
                Watch live
              </a>
            </p>
          )}
          {panel === "sign" ? (
            account?.session ? (
              <LiveSignIn session={account.session} />
            ) : (
              preview?.signIn
            )
          ) : account && team ? (
            room === 0 ? (
              <LiveArmoury team={team} onUnauthorized={account.reload} onHandbook={openHandbook} />
            ) : room === 1 ? (
              <LiveHall tab={hall} onTabChange={setHall} />
            ) : (
              <LiveArena
                team={team}
                onUnauthorized={account.reload}
                tab={arenaTab}
                onTabChange={setArenaTab}
              />
            )
          ) : (
            preview?.roomPanel(room)
          )}
        </Dialog>
      )}
      {handbookOpen && (
        <HandbookReader
          onClose={() => {
            setHandbookOpen(false);
          }}
        />
      )}
    </main>
  );
}
