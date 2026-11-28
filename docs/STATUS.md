# Offline match coverage

**28 November 2026:** run 168 on the RTX 5090 reached the first native results page through a timed round end without device removal ([results](../work/port-0150/logs/run-168-t478.png)). The run 132 text below describes the earlier WARP failure.

Native run 132 played Island Outpost, Team Death Match, Island Battle on Microsoft's WARP renderer. Both scripted players spawned. The round timer ran down, then the renderer lost its device at the change to the end-of-match screen. The last split frame at 496 seconds showed both soldiers. At 498 seconds the game area was black. The five-minute test failed the results check. [Five-minute setup](../work/port-0150/logs/run-132-t162.png) · [Last rendered split frame](../work/port-0150/logs/run-132-t496.png) · [First black frame](../work/port-0150/logs/run-132-t498.png) · [Acceptance criteria](../PLAN.md#6-definition-of-playable)

| Map | Native offline match evidence | Five-minute combinations passing through round end |
|---|---|---:|
| Eucadia | Pending | 0 |
| Island Outpost | Run 168 (28 Nov, RTX 5090, candidate BC29A7EE): Team Death Match, Island Battle, 5 min, two scripted players: both views and HUDs through the round, results page (Game Over, Tie, Time Expired, 5:00), next game's spawn map; no device removal. Split route 28.4 fps (run 165). | 1 |
| The Badlands | Pending | 0 |
| Destroyed Capitol | Pending | 0 |
| Archipelago | Pending | 0 |

## Installed layout inventory

The disc and 01.50 update contain 147 distinct base-map, mode and layout combinations with a numbered shell definition. Each cell lists internal layout numbers. The in-game menu determines which combinations can be selected offline. Some updates supply additional shell definitions for installed add-ons. Those are outside the base installation tested here. [Disc manifest](../work/team/game-data/data00-toc.tsv) · [Update manifest](../work/wave2/data-0150/data00p-toc.tsv) · [Installed content](../kb/update-data.md)

| Map | Deathmatch | Team Deathmatch | Capture the Flag | Zones | Hero | Collection |
|---|---|---|---|---|---|---|
| Eucadia | 4, 5, 10 | 1, 2, 5, 6, 9, 10, 12 | 1, 2, 5, 6, 9, 12 | 1, 2, 9, 12 | 1, 2, 5, 6, 9, 10, 12 | 1, 2, 5, 6, 9, 12 |
| Island Outpost | 3, 4, 10 | 1, 2, 3, 5, 6, 10 | 1, 2, 3, 5, 6 | 1, 2, 3, 5 | 1, 2, 3, 5, 6, 10 | 1, 2, 3, 5, 6 |
| The Badlands | 4, 5, 7, 8 | 1, 2, 4, 5, 6, 7 | 1, 2, 4, 6, 7 | 1, 2, 6, 7 | 1, 2, 4, 5, 6, 7 | 1, 2, 4, 6, 7 |
| Destroyed Capitol | 4, 5, 7, 8 | 1, 2, 3, 4, 5, 7, 8 | 2, 4, 7 | 1, 2, 3, 7, 8 | 1, 2, 3, 4, 5, 7, 8 | 2, 4, 7 |
| Archipelago | 5, 6, 7 | 1, 2, 3, 4, 5, 6, 7 | 2, 7 | 1, 2, 3, 4, 6 | 1, 2, 3, 4, 5, 6, 7 | 2, 7 |
