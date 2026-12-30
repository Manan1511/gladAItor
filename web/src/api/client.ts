import type {
  AdminMatch,
  AdminPage,
  ControlKind,
  Job,
  Match,
  MatchPage,
  Session,
  Stage,
  StageTurns,
  StageOrder,
  Standings,
  Team,
  TeamPage,
  Verdict,
} from "./types";

/** A refused request. `message` is safe to show. `status` is 0 if there was no answer. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function ask<T>(
  method: string,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const init: RequestInit = { method };
  if (signal) init.signal = signal;
  if (body instanceof Blob) {
    init.body = body;
  } else if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers = { "Content-Type": "application/json" };
  }
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new ApiError(0, "Cannot reach the arena. Check your connection.");
  }
  // A proxy in front of the server may answer with something that is not JSON.
  const answer: unknown = await response.json().catch(() => null);
  if (!response.ok || answer === null) {
    throw new ApiError(response.status, reason(answer) ?? "Something went wrong. Try again.");
  }
  return answer as T;
}

function reason(answer: unknown): string | null {
  if (typeof answer === "object" && answer !== null && "error" in answer) {
    return typeof answer.error === "string" ? answer.error : null;
  }
  return null;
}

const part = encodeURIComponent;

function watchStage<T>(path: string): Promise<T> {
  const request = new AbortController();
  const timer = setTimeout(() => {
    request.abort();
  }, 3500);
  return ask<T>("GET", path, undefined, request.signal).finally(() => {
    clearTimeout(timer);
  });
}

/** Large ZIPs are sent in small requests so the hosting platform can accept them. */
async function uploadBot(zip: Blob): Promise<{ id: string; received: string }> {
  if (zip.size <= 3 * 1024 * 1024) {
    return ask("POST", "/api/team/uploads", zip);
  }
  const pending = await ask<{ id: string; chunk_size: number }>(
    "POST",
    "/api/team/uploads/chunks",
    {
      size: zip.size,
    },
  );
  const base = `/api/team/uploads/chunks/${part(pending.id)}`;
  try {
    for (let start = 0, index = 0; start < zip.size; start += pending.chunk_size, index += 1) {
      await ask("PUT", `${base}/${index}`, zip.slice(start, start + pending.chunk_size));
    }
    return await ask("POST", `${base}/finish`);
  } catch (error) {
    await ask("DELETE", base).catch(() => undefined);
    throw error;
  }
}

/** One function per endpoint. After signing in or out, reload the page: live updates are
 * tied to who you were when they started. */
export const api = {
  session: () => ask<Session>("GET", "/api/session"),
  signInTeam: (team: string, code: string) =>
    ask<Session>("POST", "/api/session/team", { team, code }),
  signInAdmin: (password: string) => ask<Session>("POST", "/api/session/admin", { password }),
  /** A TV that loads matches ahead of time, with the organisers' password. */
  signInScreen: (password: string) => ask<Session>("POST", "/api/session/screen", { password }),
  signOut: () => ask<Session>("DELETE", "/api/session"),

  standings: () => ask<Standings>("GET", "/api/standings"),
  /** Released matches of the latest checkpoint or of round one. */
  runMatches: (kind: "checkpoint" | "round_one") =>
    ask<Match[]>("GET", `/api/runs/${kind}/matches`),
  runCheckpointMatches: () => ask<Match[]>("GET", "/api/runs/checkpoint/matches"),
  runRoundOneMatches: () => ask<Match[]>("GET", "/api/runs/round_one/matches"),
  match: (id: string) => ask<MatchPage>("GET", `/api/matches/${part(id)}`),
  replayUrl: (id: string) => `/api/matches/${part(id)}/replay`,
  exampleUrl: "/api/example.zip",

  team: () => ask<TeamPage>("GET", "/api/team"),
  upload: uploadBot,

  stage: () => watchStage<Stage>("/api/stage"),
  stageTurns: (match: string, after: number) =>
    watchStage<StageTurns>(`/api/stage/turns?match=${part(match)}&after=${after}`),
  orderStage: (order: StageOrder) => ask<Stage>("POST", "/api/admin/stage", order),

  admin: () => ask<AdminPage>("GET", "/api/admin"),
  adminMatches: () => ask<AdminMatch[]>("GET", "/api/admin/matches"),
  rule: (match: string, verdict: Verdict) =>
    ask<{ ok: true }>("POST", `/api/admin/matches/${part(match)}/ruling`, { verdict }),
  createTeam: (name: string) => ask<Team>("POST", "/api/admin/teams", { name }),
  resetCode: (name: string) => ask<Team>("POST", `/api/admin/teams/${part(name)}/code`),
  disqualify: (name: string, disqualified: boolean) =>
    ask<Team>("POST", `/api/admin/teams/${part(name)}/disqualify`, { disqualified }),
  startJob: (kind: ControlKind) =>
    ask<Job>("POST", "/api/admin/jobs", {
      kind,
      live: ["round_one", "round_two", "round_three", "bracket"].includes(kind),
    }),
  ruleLive: (id: string, verdict: Verdict) =>
    ask<{ ok: true }>("POST", `/api/admin/live/${part(id)}/ruling`, { verdict }),
  cancelJob: (id: string) => ask<Job>("DELETE", `/api/admin/jobs/${part(id)}`),
  retryJob: (id: string) => ask<Job>("POST", `/api/admin/jobs/${part(id)}/retry`),
  uploadUrl: (id: string) => `/api/admin/uploads/${part(id)}`,
};
