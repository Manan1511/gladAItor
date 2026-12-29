import { useEffect } from "preact/hooks";
import { clearRoomContext } from "./navigation";

const SESSION_CHANGE = "gladaitor.session-change";

export function notifySessionChange() {
  try {
    localStorage.setItem(SESSION_CHANGE, String(Date.now()));
  } catch {
    // Session changes remain valid with storage disabled.
  }
}

/** Recheck the cookie when returning to a tab. Local sign-in changes also reopen its stream. */
export function useSessionRefresh(reload: () => void) {
  useEffect(() => {
    function onStorage(event: StorageEvent) {
      if (event.key !== SESSION_CHANGE) return;
      clearRoomContext();
      location.reload();
    }
    function onVisibility() {
      if (document.visibilityState === "visible") reload();
    }
    function onPageShow(event: PageTransitionEvent) {
      if (event.persisted) reload();
    }
    window.addEventListener("storage", onStorage);
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pageshow", onPageShow);
    return () => {
      window.removeEventListener("storage", onStorage);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pageshow", onPageShow);
    };
  }, [reload]);
}
