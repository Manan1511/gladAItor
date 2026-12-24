"""Turn resolution phases (rules section 5), each a function ``run(state, ctx)``.

``step`` copies the state once and passes the copy through every phase in order. Inside a
phase both sides read from the same snapshot (``ctx``), so A never affects B's resolution.
"""
