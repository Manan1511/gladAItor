# GladAItor starter kit

Start with [handbook.html](handbook.html), or read it on the website at
`/handbook.html`. The handbook covers the arena, weapons, JSON observations,
match ties, tournament points, and the Armoury upload flow.

## What is included

- `examples/scripted/main.py`: a small Python bot that attacks when it can and closes
  distance when it cannot.
- `examples/hybrid/main.py` and `examples/hybrid/model.json`: a look-ahead bot with a
  trained opponent-move model. It loads the weights from the same folder.
- `handbook.html` and `handbook.css`: the illustrated handbook, ready to open or print.
- `references/`: the complete API and rules for details beyond the handbook.
- `examples/starter-bot.zip`: the hybrid bot packaged with `main.py` at the ZIP root.

## Run the examples locally

Use Python 3.11 or newer. The engine and kit wheels are supplied separately by the
organisers; install them into a virtual environment:

```sh
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS or Linux:     source .venv/bin/activate
pip install gladaitor_engine-*.whl gladaitor_kit-*.whl
```

Then play and inspect a match:

```sh
gladaitor play examples/scripted random --seed 1 --out scripted.json
gladaitor play examples/hybrid random --seed 2 --out hybrid.json
gladaitor show hybrid.json --turn 20 --board
```

The hybrid uses the installed kit plus its local `model.json`. The model is read-only
match data; inference uses the kit's pure-Python code and needs no network, NumPy, or GPU.
To create a fresh bot scaffold, run:

```sh
gladaitor-kit new my_bot --template scripted
gladaitor-kit new hybrid_bot --template hybrid
```

Record matches and fine-tune the included opponent model with:

```sh
gladaitor-kit record games --games 300 --seed 42
gladaitor-kit train games --from examples/hybrid/model.json --out candidate-model.json
```

You can also pass your own replay files or folders to `train`. To train from scratch,
omit `--from`. To try the candidate, copy the hybrid folder and replace its
`model.json` with the candidate, keeping the name `model.json`. Compare both versions
on the same fresh seeds and opponents before choosing which to submit.

Keep `main.py`, any helper modules, and any weights the bot loads in the same folder.
Zip the **contents** of that folder so `main.py` is at the archive root. The website
accepts a single ZIP up to 5,000,000 uncompressed bytes. It rejects hidden files, links,
encrypted archives, and `__pycache__`. The match worker has no network access, one CPU
core, 512 MB of memory, 100 ms per action, and a 10-second time bank per match.

For a local archive, run this from the kit folder in Windows PowerShell:

```powershell
Compress-Archive -Path .\examples\hybrid\* -DestinationPath .\my-bot.zip
```

The included `examples/starter-bot.zip` is already in the required shape.

## Make your own plan

`act(observation)` runs once per turn. The observation includes both fighters, their
positions and statuses, the board, announced gifts, and `legal_moves`. Return one action
dictionary from that list. Both bots choose before either action resolves, so plan for
simultaneous movement and attacks.

You may change the loadout, the decision policy, and model weights. Only the three legal
loadout families in the handbook are accepted. A model can help predict the opponent, but
the policy still decides what to do with that prediction.
