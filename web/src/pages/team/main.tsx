import { start } from "../start";
import { World } from "./b1/Review";

function TeamPage() {
  return <World live />;
}

// Opt in locally with --mode b1. Normal builds drop the entire review entry.
if (import.meta.env.MODE === "b1") {
  void import("./b1/Review").then(({ Review }) => {
    start(Review);
  });
} else {
  start(TeamPage);
}
