import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { Dialog } from "../../../ui";
import "./preview.css";
import "./world.css";
import entrance from "./art/entrance.webp";
import armoury from "./art/armoury.webp";
import hall from "./art/hall.webp";
import arena from "./art/arena.webp";
import { animateTurn, wrap } from "./panorama";
import { Armoury, Hall, Arena, SignIn, Sheet } from "./Panels";
import { LiveArmoury, LiveHall, LiveArena, LiveSignIn } from "../live";

const rooms = [
  {
    name: "Armoury",
    art: armoury,
    action: "Submit your bot",
    title: "Submit your bot",
    Panel: Armoury,
    icon: "swords",
  },
  {
    name: "Hall of Fame",
    art: hall,
    action: "View standings",
    title: "Hall of Fame",
    Panel: Hall,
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
    Panel: Arena,
    icon: "arena",
    outline: {
      viewBox: "0 0 98 131",
      path: "M1 130V39H4V28H9V20H16V13H24V7H35V2H63V7H74V13H82V20H89V28H94V39H97V130Z",
    },
  },
] as const;
/** How far a finger moves, in pixels, to turn to the next room. */
const SWIPE = 50;
const paths = {
  swords:
    "M2 2h5v2h2v2h2v3H9V8H7V6H5v2h2v2h2v2l-2 2-5-6zm20 0v6L9 20l1 2H7l-2-2-2 2-2-2 2-2-2-2v-2l3 1L17 2zM15 11l5 5 2-2v3l-2 2 2 2-2 2-3-3-2 2h-2l1-3-3-3z",
  cup: "M6 3h12v2h4v6h-2v2h-3v2h-4v4h4v2H7v-2h4v-4H7v-2H4v-2H2V5h4zm0 4H4v4h2zm12 0v4h2V7z",
  arena: "M4 4h16v2h2v14H2V6h2zm0 4v10h3v-6h2v-2h6v2h2v6h3V8h-2V6H6v2zm5 10h6v-5H9z",
  arrow: "M3 11h13V9h-2V7h-2V5h3v2h2v2h2v2h2v2h-2v2h-2v2h-2v2h-3v-2h2v-2h2v-2H3z",
  motion: "M2 11h4V7h2V4h2v4h2v7h2v3h2v-5h2v-2h4v2h-4v5h-2v2h-4v-5h-2V8H8v5H2z",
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

export function World({ live = false }: { live?: boolean }) {
  const [stage, setStage] = useState<"gate" | "walking" | "inside">("gate");
  const [room, setRoom] = useState(0);
  const [direction, setDirection] = useState(0);
  const [panel, setPanel] = useState<"sign" | "room" | null>(null);
  const [release, setRelease] = useState("waiting");
  const [loaded, setLoaded] = useState(0);
  const [failed, setFailed] = useState(false);
  const [reduced, setReduced] = useState(
    () => matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  const world = useRef<HTMLElement>(null);
  const gesture = useRef({ last: -Infinity, delta: 0, used: false });
  const openerRef = useRef<HTMLElement | null>(null);
  const current = rooms[room] ?? rooms[0];
  const inside = stage === "inside";
  const ready = loaded === rooms.length + 1;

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
    if (reduced) finish();
    else return animateTurn(world.current, room, direction, finish);
  }, [direction, room, reduced]);

  useLayoutEffect(() => {
    if (!inside) return;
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
  }, [inside, direction, panel]);

  function open(button: HTMLElement, kind: "sign" | "room") {
    openerRef.current = button;
    setPanel(kind);
  }
  function decoded(image: HTMLImageElement) {
    void image.decode().then(
      () => {
        setLoaded((count) => count + 1);
      },
      () => {
        setFailed(true);
      },
    );
  }
  return (
    <main class={`roman world ${stage} ${direction ? "turning" : ""}`} ref={world} data-room={room}>
      {!inside && (
        <div class="gate-scene">
          <div class="art-frame">
            <img
              class="gate-art"
              alt=""
              src={entrance}
              fetchPriority="high"
              onLoad={(e) => {
                decoded(e.currentTarget);
              }}
              onError={() => {
                setFailed(true);
              }}
            />
            {stage === "walking" && (
              <div
                class="arch"
                onAnimationEnd={() => {
                  setStage("inside");
                }}
              />
            )}
          </div>
        </div>
      )}
      {rooms.map((r, i) => (
        <img
          key={r.name}
          src={r.art}
          fetchPriority="low"
          alt=""
          class="room-art"
          hidden={room !== i}
          onLoad={(e) => {
            decoded(e.currentTarget);
          }}
          onError={() => {
            setFailed(true);
          }}
        />
      ))}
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
            <nav aria-label="Colosseum destinations" class="plate" aria-busy={!!direction}>
              {rooms.map((r, i) => (
                <button
                  key={r.name}
                  aria-current={i === room ? "location" : undefined}
                  aria-disabled={!!direction}
                  onClick={() => {
                    if (!direction && room !== i) setDirection(wrap(room + 1) === i ? 1 : -1);
                  }}
                >
                  <Icon name={r.icon} />
                  {r.name}
                </button>
              ))}
            </nav>
            <div class="plate hint">
              <span>{room * 120}°</span> Scroll or use ← → to turn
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
          <button
            class="plate"
            disabled={!!direction}
            onClick={(e) => {
              open(e.currentTarget, "sign");
            }}
          >
            Sign In
          </button>
          <a class="plate" href="/tv">
            Watch live
          </a>
          <button
            class="plate"
            aria-pressed={reduced}
            aria-label="Reduced motion"
            onClick={() => {
              setReduced(!reduced);
            }}
          >
            <Icon name="motion" />
            <span>{reduced ? "Reduced motion" : "Full motion"}</span>
          </button>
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
            {failed ? (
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
      {panel && (
        <Dialog
          title={panel === "sign" ? "Sign In" : current.title}
          onClose={() => {
            setPanel(null);
            openerRef.current?.focus();
          }}
        >
          {panel === "sign" ? (
            live ? (
              <LiveSignIn />
            ) : (
              <SignIn />
            )
          ) : live ? (
            room === 0 ? (
              <LiveArmoury />
            ) : room === 1 ? (
              <LiveHall />
            ) : (
              <LiveArena />
            )
          ) : (
            <current.Panel release={release} setRelease={setRelease} />
          )}
        </Dialog>
      )}
    </main>
  );
}

export function Review() {
  return new URLSearchParams(location.search).has("sheet") ? <Sheet /> : <World />;
}
