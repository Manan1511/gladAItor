import { useEffect, useId, useRef, useState } from "preact/hooks";
import "./handbook-reader.css";

export function HandbookReader({ onClose }: { onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const container = useRef<HTMLDivElement>(null);
  const heading = useId();
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const reader = dialog.current;
    reader?.showModal();
    return () => reader?.close();
  }, []);

  useEffect(() => {
    const host = container.current;
    if (!host) return;
    // Reuse the published handbook while keeping its styles and anchors local to the reader.
    const shadow = host.shadowRoot ?? host.attachShadow({ mode: "open" });
    const request = new AbortController();
    const stylesheet = document.createElement("link");
    stylesheet.rel = "stylesheet";
    stylesheet.href = "/handbook.css";

    async function open() {
      try {
        const response = await fetch("/handbook.html", { signal: request.signal });
        if (!response.ok) throw new Error("Handbook unavailable");
        const page = new DOMParser().parseFromString(await response.text(), "text/html");
        const book = page.querySelector("main.book");
        if (!book) throw new Error("Handbook content missing");
        if (request.signal.aborted) return;
        for (const anchor of book.querySelectorAll<HTMLAnchorElement>('a[href^="#"]')) {
          const section = book.querySelector<HTMLElement>(anchor.hash);
          if (!section) continue;
          anchor.addEventListener("click", (event) => {
            event.preventDefault();
            section.tabIndex = -1;
            section.focus({ preventScroll: true });
            section.scrollIntoView({ block: "start" });
          });
        }
        stylesheet.onload = () => {
          if (!request.signal.aborted) setStatus("ready");
        };
        stylesheet.onerror = () => {
          if (!request.signal.aborted) setStatus("error");
        };
        shadow.replaceChildren(stylesheet, book);
      } catch {
        if (!request.signal.aborted) setStatus("error");
      }
    }

    void open();
    return () => {
      request.abort();
    };
  }, [attempt]);

  return (
    <dialog ref={dialog} class="handbook-reader" aria-labelledby={heading} onClose={onClose}>
      <header class="handbook-reader-bar">
        <h2 id={heading}>Field handbook</h2>
        <button class="button" type="button" onClick={() => dialog.current?.close()}>
          Back to menu
        </button>
      </header>
      <div class="handbook-reader-scroll">
        {status === "loading" && <p role="status">Loading handbook…</p>}
        {status === "error" && (
          <div class="handbook-reader-error">
            <p role="alert">The handbook could not load.</p>
            <button
              class="button"
              type="button"
              onClick={() => {
                setStatus("loading");
                setAttempt(attempt + 1);
              }}
            >
              Try again
            </button>
          </div>
        )}
        <div ref={container} hidden={status !== "ready"} />
      </div>
    </dialog>
  );
}
