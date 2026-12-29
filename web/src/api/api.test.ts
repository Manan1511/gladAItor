import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError, api, onChange } from ".";

function answer(status: number, body: string) {
  const mock = vi.fn<typeof fetch>(() => Promise.resolve(new Response(body, { status })));
  vi.stubGlobal("fetch", mock);
  return mock;
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

test("a refusal carries the server's own words", async () => {
  answer(401, '{"error": "wrong team name or join code"}');
  await expect(api.signInTeam("red", "x")).rejects.toMatchObject({
    status: 401,
    message: "wrong team name or join code",
  });
});

test("an answer that is not JSON never reaches the page", async () => {
  answer(502, "<h1>nginx /srv/app</h1>");
  await expect(api.standings()).rejects.toMatchObject({
    status: 502,
    message: "Something went wrong. Try again.",
  });
});

test("no connection is reported as status 0", async () => {
  vi.stubGlobal("fetch", () => Promise.reject(new TypeError("failed")));
  await expect(api.team()).rejects.toBeInstanceOf(ApiError);
  await expect(api.team()).rejects.toMatchObject({ status: 0 });
});

test("a ZIP is sent as it is, and names are escaped in paths", async () => {
  const mock = answer(200, "{}");
  const zip = new Blob(["PK"]);
  await api.upload(zip);
  expect(mock.mock.calls[0]?.[1]?.body).toBe(zip);
  await api.resetCode("a/../b");
  expect(mock.mock.calls[1]?.[0]).toBe("/api/admin/teams/a%2F..%2Fb/code");
});

test("large ZIPs use bounded chunks and finish the upload", async () => {
  const fetcher = vi.fn<typeof fetch>((input) => {
    const path = input instanceof Request ? input.url : input instanceof URL ? input.href : input;
    const body = path.endsWith("/chunks")
      ? '{"id":"abc","chunk_size":1048576}'
      : path.endsWith("/finish")
        ? '{"id":"done","received":"now"}'
        : '{"ok":true}';
    return Promise.resolve(new Response(body, { status: 200 }));
  });
  vi.stubGlobal("fetch", fetcher);
  const result = await api.upload(new Blob([new Uint8Array(3 * 1024 * 1024 + 1)]));
  expect(result.id).toBe("done");
  expect(fetcher).toHaveBeenCalledTimes(6);
  for (const call of fetcher.mock.calls.slice(1, -1)) {
    expect((call[1]?.body as Blob).size).toBeLessThanOrEqual(1024 * 1024);
  }
});

class FakeSource {
  static readonly CLOSED = 2;
  static all: FakeSource[] = [];
  readyState = 1;
  onmessage: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor() {
    FakeSource.all.push(this);
  }
  close() {
    this.readyState = FakeSource.CLOSED;
  }
}

beforeEach(() => {
  FakeSource.all = [];
});

test("live updates start again after the server refuses them", () => {
  vi.useFakeTimers();
  vi.stubGlobal("EventSource", FakeSource);
  const changed = vi.fn();
  const stop = onChange(changed);
  FakeSource.all[0]?.onmessage?.();
  expect(changed).toHaveBeenCalledTimes(1);

  FakeSource.all[0]?.onerror?.(); // a dropped line: the browser reconnects by itself
  vi.advanceTimersByTime(60_000);
  expect(FakeSource.all).toHaveLength(1);

  FakeSource.all[0]?.close();
  FakeSource.all[0]?.onerror?.(); // a refusal
  vi.advanceTimersByTime(60_000);
  expect(FakeSource.all).toHaveLength(2);
  expect(changed).toHaveBeenCalledTimes(2);
  const also = vi.fn();
  const stopAlso = onChange(also);
  expect(FakeSource.all).toHaveLength(2); // the page shares one connection
  stop();
  FakeSource.all[1]?.onmessage?.();
  expect(also).toHaveBeenCalledOnce();
  expect(changed).toHaveBeenCalledTimes(2);
  stopAlso();
  expect(FakeSource.all[1]?.readyState).toBe(FakeSource.CLOSED);
});
