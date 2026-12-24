print("loading diagnostic")
LOADOUT = {"weapon": "spear", "shield": "scutum"}
calls = 0


def act(observation):
    global calls
    calls += 1
    print(f"act diagnostic {calls}")
    return {"type": "attack" if calls == 1 else "guard"}
