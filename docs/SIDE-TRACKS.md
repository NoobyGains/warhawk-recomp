# Side-track progress · 29 November 2026

These four tracks have their own checklists. The 49% offline playability score uses separate criteria. The scorecard rounds the individual track scores to whole percentages. [README and scoring rules](../README.md#how-the-bar-is-scored)

## Starting point

| Track | Previous published score | Evidence in the previous score |
| --- | ---: | --- |
| Game data | 62% | 856,302,593 reported strict bytes of 1,392,021,461 unique bytes. Separately, 277,762,152 bytes of standard media. The asset census below rechecks the reported counts. |
| Collision and navigation | 60% | 3 of 5 checks. Decoded collision, native distance-query agreement and ladders in the offline grid. |
| Frame rate | 33% | 2 of 6 checks. The 30 fps limiter was located and uncapped Training was profiled. |
| PC features | 0% | 0 of 5 checks. Raw mouse look, key bindings and field of view were present in a test build. |

## Measured results

### Game data

The audited disc and 01.50 update census counts each unique shipped asset once by uncompressed size. It covers 1,335 unique assets and 1,392,015,317 bytes across four archives and loose assets. Strict coverage requires a byte-identical rebuild through typed fields and validated structural padding with zero unknown bytes. Reconciliation against 18 format receipts puts the strict share at 856,152,173 bytes (61.5045%, still 62% rounded). Standard media account for a separate 54 unique assets and 277,762,152 bytes (19.9540%). The audit removed 6,144 generated runtime bytes from the denominator and 150,420 duplicate bytes from the historical strict sum.

The previous NGP level-package scan rebuilt all 30 paths, including one duplicate, while carrying unknown byte ranges through the round trip. Across 29 unique packages, 252,837,232 of 258,100,992 bytes were typed (97.9606%). Adding 5,010,444 bytes of validated padding brings the measured share to 99.9019%, with 253,316 bytes still unknown. Both percentages describe the same scan.

The new scan resolves 74,060 of those unknown bytes by interpreting effect records and fragment shader descriptors. The same packages now contain 252,908,730 typed bytes, 5,013,006 validated padding bytes and 179,256 unknown bytes. Coverage reaches 99.9305% with padding, and all 30 paths again rebuild exactly with unresolved ranges preserved. Zero of the 29 unique NGP files meet the whole-file strict gate, so this advance does not add strict bytes to the overall asset score.

The localization validator independently rebuilt all 88 original localization paths (87 unique files). From the repository root, create and check a synthetic one-string table. [Localization validator](../tools/check_loc.py)

```powershell
python -B -c "from tools.check_loc import rebuild; open('sample.loc', 'xb').write(rebuild([(b'demo', [(7, 'Sample text')])]))"
python -B tools/check_loc.py sample.loc
```

### Collision and navigation

In run 209, 907 of 912 native collision distances agreed with the offline geometry to within half a world unit. Across seven of eight shipped maps, the previous static audit raised spawn attachments from 1,472 to 1,531 of 1,546 and supported approaches at both ends from 192 to 338 of 384 ladder pairs.

Run 230 adds a live wall detour in Island Outpost, Main Base. P2 walked 191.92 ft without respawning across 3,943 samples (guest flips 15,107–19,049). The 146.28 ft straight path intersected the original parapet; the recorded path crossed the wall's extended line 1.53 ft beyond its north end. A clear-line-of-sight-only control failed the detour test. The track rises from 3 to 4 of 5 checks (80%). An end-to-end approach and aircraft boarding sequence remains open. [Local atlas and game-control guide](GAME-CONTROL.md)

### Frame rate

Runs 210 and 211 established an uncapped Training baseline of about 36 fps. The new matched run pair used build 8b, the same 240 Hz display and the same main menu screen with VSync off. In the nominal 42.5–62.5 s capture window, the cap set to 16 produced 310 guest flips in 19.375 s (16.00/s). The cap set to 60 produced 1,190 flips in 19.844 s (59.97/s). Independent review confirmed the scene at 45, 55 and 65 s in both runs. This completes the frame-rate limit option check.

A separate replay of the archived uncapped Training A/B used guest-clock seconds 120–135 before the profiler attached. Run 218 recorded 660 flips in 14.734 s (44.79/s) and run 219 recorded 780 in 14.735 s (52.94/s), an 18.17% gain in that window with both float patches enabled. The archived float equivalence check reached loading. Equivalence during active Training remains open, so the speed-patch step earns half credit and the track reaches 3.5 of 6 checks (58% rounded). Sustained 60 fps during Training and split-screen remain open.

### PC features

In the matched build 8b on-foot Training pair, the runtime override changed horizontal FOV from 80.25° to 100.00° and vertical FOV from 50.73° to 67.67°. Camera position, orientation and aspect ratio matched. An independent image check measured 408 corresponding world features at 120 s in the stock run and 121 s in the override run. The observed projection scale was 0.70731 against the expected 0.70721, with 0.35 px mean residual error. A second check at 145 s measured 420 matching features at a scale of 0.70734. All 279 sampled bright knife HUD pixels stayed in place in both checks.

The launcher accepts `-FieldOfView` and `-FrameCap` on supported builds. A separate packaged build 8b launch with `-FrameCap 16` overrode an inherited cap of 60. The game read 16, reported 16.00 fps in the sampled title-screen window from 45.81 to 52.85 s, and closed normally. The Training pair supplied FOV through the runtime environment. Field of view and the launcher setting bring the PC track to 2 of 5 checks (40%). Mouse and keyboard behavior, ultrawide and upscaling remain open.

## Tracking

[GitHub tracking](https://github.com/NoobyGains/warhawk-recomp/milestone/1) · [Game data](https://github.com/NoobyGains/warhawk-recomp/issues/17) · [Navigation](https://github.com/NoobyGains/warhawk-recomp/issues/18) · [Frame rate](https://github.com/NoobyGains/warhawk-recomp/issues/19) · [PC options](https://github.com/NoobyGains/warhawk-recomp/issues/20) · [Aircraft boarding](https://github.com/NoobyGains/warhawk-recomp/issues/21)
