import { useState } from "preact/hooks";
import { ApiError } from "../../api";

export interface Action {
  /** Why the last button did not work, in the server's words. */
  problem: string | null;
  /** Do one thing, then `done`. A second press while it runs does nothing. */
  run: (work: () => Promise<unknown>, done?: () => void) => void;
}

export function useAction(after: () => void): Action {
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return {
    problem,
    run(work, done) {
      if (busy) return;
      setBusy(true);
      setProblem(null);
      work()
        .then(done, (error: unknown) => {
          setProblem(error instanceof ApiError ? error.message : "Something went wrong.");
        })
        .finally(() => {
          setBusy(false);
          after();
        });
    },
  };
}
