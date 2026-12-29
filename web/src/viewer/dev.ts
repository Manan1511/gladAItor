import { showPlayground } from "./playground";
import { loadReplay, mountViewer } from ".";
import { verifyReplays } from "./verify";

const app = document.getElementById("app");
if (!app) throw new Error("Missing viewer container");
const picker = document.createElement("input");
picker.type = "file";
picker.accept = ".gz";
picker.ariaLabel = "Replay file";
const samples = document.createElement("select");
samples.ariaLabel = "Golden replay";
const files = import.meta.glob<string>("../../../tests/engine/golden/*.json.gz", {
  query: "?url",
  import: "default",
  eager: true,
});
for (const [path, url] of Object.entries(files)) {
  samples.add(new Option(path.split("/").pop()?.replace(".json.gz", ""), url));
}
const problem = document.createElement("p");
problem.role = "alert";
const arenaHost = document.createElement("div");
app.append(samples, picker, problem, arenaHost);
const viewer = mountViewer(arenaHost, { mode: "full" });
let request = 0;
async function open(source: string | Blob, play = false) {
  const ticket = ++request;
  viewer.pause();
  arenaHost.hidden = true;
  problem.textContent = "";
  try {
    const replay = await loadReplay(source);
    if (ticket !== request) return;
    await viewer.load(replay);
    if (ticket !== request) return;
    arenaHost.hidden = false;
    if (play && !app?.closest("[hidden]")) viewer.play();
  } catch (error) {
    if (ticket === request) {
      problem.textContent = error instanceof Error ? error.message : "Unable to load this replay.";
      picker.value = "";
      samples.selectedIndex = -1;
    }
  }
}
samples.value =
  Object.entries(files).find(([name]) => name.endsWith("axe-v-gladius.json.gz"))?.[1] ??
  samples.value;
samples.onchange = () => {
  picker.value = "";
  void open(samples.value);
};
function upload(file: File) {
  samples.selectedIndex = -1;
  void open(file);
}
picker.onchange = () => {
  const file = picker.files?.[0];
  if (file) upload(file);
};
app.parentElement?.addEventListener("dragover", (event) => {
  event.preventDefault();
});
app.parentElement?.addEventListener("drop", (event) => {
  event.preventDefault();
  const file = event.dataTransfer?.files[0];
  if (file) upload(file);
});

const query = new URLSearchParams(location.search);
const url = query.get("replay");
const verify = query.has("verify");
function switchView() {
  const arena = location.hash === "#arena" || (!location.hash && (!!url || verify));
  for (const panel of document.querySelectorAll<HTMLElement>("main > section"))
    panel.hidden = (panel.id === "arena") !== arena;
  for (const link of document.querySelectorAll<HTMLAnchorElement>("nav a"))
    link.toggleAttribute("aria-current", (link.hash === "#arena") === arena);
  showPlayground(!arena);
  if (verify) return;
  if (!arena) viewer.pause();
  else if (!request) {
    if (url) samples.selectedIndex = -1;
    void open(url ?? samples.value, !!url);
  }
}
if (verify) {
  viewer.destroy();
  const status = document.createElement("p");
  status.role = "status";
  app.replaceChildren(status, arenaHost);
  arenaHost.inert = true;
  void verifyReplays(arenaHost, samples.options, status);
}
window.onhashchange = switchView;
switchView();
