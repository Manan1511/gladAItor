import { render } from "preact";
import { act } from "preact/test-utils";
import { expect, it, vi } from "vitest";
import { ReplayFrame } from "./ReplayFrame";
import { loadReplay, mountViewer, type Viewer } from "../viewer";

vi.mock("../viewer", () => ({
  mountViewer: vi.fn(),
  loadReplay: vi.fn(() =>
    Promise.resolve({ turns: [], loadouts: { A: { weapon: "axe" }, B: { weapon: "axe" } } }),
  ),
}));

it("suppresses readiness from a replaced viewer while its load is pending", async () => {
  const host = document.createElement("div");
  const ready = vi.fn();
  let finish: () => void = () => {
    throw new Error("load did not start");
  };
  const first = {
    load: vi.fn(
      () =>
        new Promise<void>((resolve) => {
          finish = resolve;
        }),
    ),
    destroy: vi.fn(),
  };
  const second = { ...first, load: vi.fn(() => Promise.resolve()), destroy: vi.fn() };
  vi.mocked(mountViewer)
    .mockReturnValueOnce(first as unknown as Viewer)
    .mockReturnValueOnce(second as unknown as Viewer);
  try {
    await act(() => {
      render(
        <ReplayFrame match={{ id: "first", A: "A", B: "B" }} mode="full" onReady={ready} />,
        host,
      );
    });
    expect(first.load).toHaveBeenCalledOnce();
    await act(() => {
      render(
        <ReplayFrame match={{ id: "second", A: "A", B: "B" }} mode="full" onReady={ready} />,
        host,
      );
    });
    await act(() => {
      finish();
    });
    expect(first.destroy).toHaveBeenCalledOnce();
    expect(ready).toHaveBeenCalledExactlyOnceWith(second);
  } finally {
    await act(() => {
      render(null, host);
    });
  }
});

it("retries an unavailable public replay and destroys each mounted viewer", async () => {
  const host = document.createElement("div");
  const first = { load: vi.fn(), destroy: vi.fn() };
  const second = { load: vi.fn(() => Promise.resolve()), destroy: vi.fn() };
  vi.mocked(mountViewer)
    .mockReturnValueOnce(first as unknown as Viewer)
    .mockReturnValueOnce(second as unknown as Viewer);
  vi.mocked(loadReplay).mockRejectedValueOnce(new Error("Unavailable"));

  await act(async () => {
    render(<ReplayFrame match={{ id: "retry", A: "A", B: "B" }} mode="full" />, host);
    await Promise.resolve();
  });
  await vi.waitFor(() => {
    expect(host.textContent).toContain("This replay could not be loaded.");
  });
  expect(first.destroy).toHaveBeenCalledOnce();
  await act(async () => {
    host.querySelector("button")?.click();
    await Promise.resolve();
  });
  expect(first.destroy).toHaveBeenCalledOnce();
  await vi.waitFor(() => {
    expect(second.load).toHaveBeenCalledOnce();
    expect(host.querySelector("[hidden]")).toBeNull();
  });
  await act(() => {
    render(null, host);
  });
  expect(second.destroy).toHaveBeenCalledOnce();
});
