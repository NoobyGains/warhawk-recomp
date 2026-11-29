# Native map round evidence

The current five-minute baseline has two combinations on Island Outpost. Four more base maps each need a first native round. One five-minute round per map gives a minimum of 20 minutes in matches, plus menus and loading. The remaining mode and layout combinations are tracked separately. [Map-loading issue](https://github.com/NoobyGains/warhawk-recomp/issues/12) · [Original offline modes](https://sony.mediaroom.com/2007-08-28-Ground-Breaking-Multiplayer-Combat-Soars-onto-PlayStation-3-PS3-With-the-Arrival-of-Warhawk)

| Queue | Map | Mode and layout | Base combination |
| --- | --- | --- | --- |
| 1 | Eucadia (`multi01`) | Death Match · High City (`dm4`) | 001 |
| 2 | The Badlands (`multi03`) | Team Death Match · Desert Warfare (`tdm1`) | 067 |
| 3 | Destroyed Capitol (`multi05`) | Team Death Match · High Rise Hop (`tdm1`) | 097 |
| 4 | Archipelago (`multi07`) | Team Death Match · Island Warfare (`tdm1`) | 125 |

Use a single native Local Games window with two players. High City can combine the first Eucadia round with the duel check. When running an independent Team Death Match pass, Eucadia's Battle for Eucadia (`tdm1`, combination 004) keeps the setup shared by the other rows. In the Create Game editor, step the Game Map row one item at a time and read its label after each change. A map change can reset the other fields. Confirm the map, mode, layout and five-minute limit together before starting. Record both active local views, then preserve the first Game Over Overview and the original native log. Keep all captures local.

Run the offline preflight from the checkout with Python, Pillow, NumPy and RapidOCR installed. `$options` and `$overview` are original `run-N-tNNN.png` paths from the selected capture, and `$nativeLog` is its original `run-N.log` or a `native.log` inside the archived `run-N` directory. `$number` is the run number.

```powershell
python -B -m tools.game_control.round_preflight $number --map multi01 --mode dm --layout 'High City' --log $nativeLog --options $options --overview $overview
```

For a measured nonstandard viewport, pass its exclusive picture bounds as `--options-rect LEFT TOP RIGHT BOTTOM` or `--overview-rect LEFT TOP RIGHT BOTTOM`. `--options` may be omitted for an archived run whose setup screenshot is unavailable. The overview still has to identify a named base case or a unique case in the prepared local atlas. Use `--decode-root` and `--recovery-root` when the atlas input is elsewhere. The command reads the results fields directly from the image and checks native loopback and valid button admissions on both ports. Source identity comes from the captured screens.

Exit 0 (`review_ready`) means the supplied sources agree with the planned five-minute case. Before credit, check both in-game views, confirm the image is the first round's Overview, and attach the hashes to the single-instance run receipt. Exit 1 (`repeat`) identifies a case already credited in the repository or supplied with `--covered MAP MODE LAYOUT`. Missing evidence, conflicting fields and rounds with a different duration exit 2. The command never writes a score.
