import "./playground";
/** The viewer's test page: open a replay file, or `/dev.html?replay=<url>`. */
import { loadReplay, mountViewer } from ".";

const app = document.getElementById("app");
if (!app) throw new Error("no #app on this page");
const picker = document.createElement("input");
picker.type = "file";
picker.accept = ".gz";
picker.ariaLabel = "Replay file";
const problem = document.createElement("p");
app.append(picker, problem);
const viewer = mountViewer(app, { mode: "full" });

async function open(source: string | Blob) {
  problem.textContent = "";
  try {
    await viewer.load(await loadReplay(source));
    viewer.play();
  } catch (error) {
    problem.textContent = String(error);
  }
}

picker.onchange = () => {
  const file = picker.files?.[0];
  if (file) void open(file);
};
const url = new URLSearchParams(location.search).get("replay");
if (url) {
  document.querySelector("details")?.setAttribute("open", "");
  void open(url);
}
