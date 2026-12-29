const ROOM_KEY = "gladaitor.room";
const HALL_TABS = ["practice", "checkpoint", "round_one", "bracket"] as const;
const ARENA_TABS = ["own", "checkpoint", "round_one", "bracket"] as const;
export type HallTab = (typeof HALL_TABS)[number];
export type ArenaTab = (typeof ARENA_TABS)[number];

type RoomContext = {
  room: number;
  roomOpen: boolean;
  hall: HallTab;
  arena: ArenaTab;
};

export function hallTab(value: unknown): HallTab {
  return HALL_TABS.find((tab) => tab === value) ?? "practice";
}

function arenaTab(value: unknown): ArenaTab {
  return ARENA_TABS.find((tab) => tab === value) ?? "own";
}

export function clearRoomContext() {
  try {
    sessionStorage.removeItem(ROOM_KEY);
  } catch {
    // Navigation still works when storage is blocked.
  }
}

export function restoreRoomContext(team: string): RoomContext {
  const initial: RoomContext = { room: 0, roomOpen: false, hall: "practice", arena: "own" };
  try {
    const value = sessionStorage.getItem(ROOM_KEY);
    if (value === null) return initial;
    const saved: unknown = JSON.parse(value);
    if (!Array.isArray(saved) || saved[0] !== team) return initial;
    const [, room, open, hall, arena] = saved as unknown[];
    if (room !== 0 && room !== 1 && room !== 2) return initial;
    return { room, roomOpen: open === true, hall: hallTab(hall), arena: arenaTab(arena) };
  } catch {
    return initial;
  }
}

export function saveRoomContext(team: string, state: RoomContext) {
  try {
    sessionStorage.setItem(
      ROOM_KEY,
      JSON.stringify([team, state.room, state.roomOpen, state.hall, state.arena]),
    );
  } catch {
    // Navigation still works when storage is blocked.
  }
}

/** Shared return contract for public links and a future TV Leave consumer. */
export function publicReturn(value: string | null): string {
  if (!value?.startsWith("/") || value.startsWith("//") || value.includes("\\")) return "/";
  const [path, query] = value.split("?", 2);
  const params = new URLSearchParams(query);
  if (path === "/standings") {
    const tab = params.get("tab");
    return tab === null ? path : `/standings?tab=${hallTab(tab)}`;
  }
  if (path === "/match") {
    const id = params.get("id");
    return id?.trim() ? `/match?id=${encodeURIComponent(id)}` : "/";
  }
  return "/";
}

export function watchLiveHref(returnTo: string): string {
  return `/tv?return=${encodeURIComponent(publicReturn(returnTo))}`;
}
