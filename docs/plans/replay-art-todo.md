# Replay art TODO

- [ ] Replace the temporary fire loop in [fire.txt](../../web/art/sprites/fire.txt). The four frames are named `flame/0` through `flame/3`, each 32 × 24 with anchor (16, 21).
- [ ] Redraw all three power-ups in [gifts.txt](../../web/art/sprites/gifts.txt). Keep the frame names `bread`, `helmet` and `laurel`. Each is 16 × 16 with anchor (8, 14). Check the helmet and laurel at HUD size too.
- [ ] Run `uv run --no-project --with pillow python scripts/build_sprites.py` from the repository root to rebuild the PNGs and JSON in `web/public/atlas/`. The gladiators-only build skips these assets.
- [ ] Review in Firefox at [Replay arena](http://127.0.0.1:5173/dev.html#arena). Check bread in `axe-v-gladius` around turn 12, helmet in `gladius-v-axe` at turn 30, laurel in `hostile-bots` at turn 54, and fire in `axe-v-gladius` from turn 80. Confirm the sprites stay anchored when stepping or seeking.


okay so updating the art for these can be done later, also need to fix the viewers art in the stand
