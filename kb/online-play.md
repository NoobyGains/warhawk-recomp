# KB Entry: Researching Online & LAN Play Requirements for a PS3 Port

## 1. What the Job Is
Determine what a statically recompiled PS3 game needs for LAN play and community-server online play before writing network code: identify its networking middleware (`sceNpMatching2` vs. third-party/Sony SCE-RT Medius, Demonware, Quazal, GameSpy), map every imported network NID against `ps3recomp`'s HLE tables, and inspect active revival servers passively without probing live game ports.

## 2. Exact Steps & Commands That Worked
1. **Resolve every network import (including `<unnamed>` NIDs):**
   - Filter `analysis/imports_named.json` for `sys_net`, `cellNetCtl`, `sceNp*`, `cellHttp*`, and `cellSsl`.
   - For `<unnamed_0x...>` NIDs, compute `SHA-1(symbol + bytes.fromhex("6759659904250490566427499489741A"))[:4]` (big-endian u32, `ps3recomp/tools/nid_database.py`) over candidate SDK names, and cross-check against RPCS3's `ppu_loader` boot log (`work/logs/*.log`).
2. **Audit `ps3recomp` HLE coverage across all three registration layers:**
   - Do not stop at `analysis/ppu_hle_nids.cpp` (`tools/gen_hle_nids.py` only scans top-level `cell*`/`sce*`/`sys*` definitions).
   - Check `runtime/ppu/ppu_sysprx.cpp` for offline `sys_net` stubs and `libs/network/sysNet.c` (`ps3_net_host_register`, gated by `PS3_NET_ONLINE=1`, where functions are named `sys_net_bnet_*`).
3. **Extract middleware banners, hostnames, and certificates from `EBOOT.elf`:**
   - Scan printable ASCII strings in `input/EBOOT.elf` (with file byte offsets) for middleware version banners (`Medius Client Library`, `rt_msg_client`, `rt_comm`, `rt_ssl`, `rt_crypt`, `rt_cert`, `SVO`, `DME`), `*.online.sce*.com` hostnames, X.509 certificate subjects (`SCERT`, App IDs), and `sceNp*` error format strings.
4. **Trace runtime socket calls in an RPCS3 log:**
   - Grep RPCS3 logs for `cellNetCtl`, `sys_net`, `sceNp`, `socket`, `bind`, `setsockopt`, `sendto`, `recvfrom` to get exact LAN ports, socket options (`SO_BROADCAST`, `SO_NBIO`), and startup polling loops.
5. **Check revival server status and sibling `ps3recomp` ports passively:**
   - Fetch the RPCS3 compatibility wiki page (via Wayback `web.archive.org/web/2026id_/https://wiki.rpcs3.net/index.php?title=<Game>` if Cloudflare blocks direct requests) for required patch versions, DNS IPs, and whitelisting rules.
   - Compare against reference ports: `erikomis/resistance-recomp` (`patches/ps3recomp-*.patch`) and `undecuple/project-helghast` (`port/net/`) for SCE-RT Medius titles, or `sp00nznet/psnr` (`ps3recomp/docs/ONLINE.md`) for `sceNpMatching2` titles.

## 3. Traps We Hit
- **`gen_hle_nids.py` hides `sys_net` coverage:** Only 2 of 23 `sys_net` imports appear in `ppu_hle_nids.cpp` because `sysNet.c` names its handlers `sys_net_bnet_*` and registers them dynamically in `ps3_net_host_register()` only when `PS3_NET_ONLINE=1`.
- **`sceNpManagerRequestTicket` (`0x7E2FEF28`) vs `RequestTicket2` (`0x8297F1EC`):** Stock `ps3recomp` v0.20.0 only implements 7-arg `RequestTicket2`. Early PS3 games (2006–2008) call 6-arg `RequestTicket` (`0x7E2FEF28`). When unregistered, it silently returns `0` (`CELL_OK`) without firing `SCE_NP_MANAGER_EVENT_GOT_TICKET` (`255`), hanging login forever.
- **Internal DNS clients bypass `gethostbyname`:** SCE-RT's `RTCommSock::dnsLookupNonBlocking` queries `cellNetCtlGetInfo(CELL_NET_CTL_INFO_PRIMARY_DNS)` and sends raw UDP port 53 packets via `sendto`. Stock `cellNetCtl.c` hardcodes `"8.8.8.8"`, ignoring custom DNS unless `PS3_NET_DNS` is wired into both `cellNetCtl.c` and `sysNet.c`.
- **Multi-NIC Windows LAN broadcasts:** `cellNetCtl.c`'s `gethostname()` + `getaddrinfo()` often returns a WSL2/Hyper-V `172.x.x.x` address first; games that embed `INFO_IP_ADDRESS` inside LAN beacon payloads advertise an unreachable IP without a `PS3_NET_LOCAL_IP` override.
- **Game version mismatch:** Revival servers almost always require the final title update (e.g. v1.50), while initial static lifts usually target the v1.00 disc `EBOOT.BIN`.

## 4. How to Tell a Good Result from a Bad One
- **Good result:** Every network import in `imports_named.json` (0 unnamed NIDs left) is mapped to its exact C handler and line number in `ps3recomp`; the game's middleware version, App ID, hardcoded hostnames, and ticket flow are proven with `EBOOT.elf` byte offsets; and every required runtime change is scoped to specific files and line numbers.
- **Bad result:** Assuming `psnr` works for games that do not import `sceNpMatching2`; assuming `ppu_hle_nids.cpp` lists all `sys_net` handlers; or guessing protocol details without checking `EBOOT.elf` strings and RPCS3 logs.

## Checked by the lead (2026-11-22)

Source lane: `work/team/online-research/` (Antigravity, Gemini 4 Argon; web research plus local evidence). Checked myself:

- The game program contains Sony's online client library: `rt_msg_client ReleaseVersion 3.02.200706041740`, `rt_comm`, `rt_crypt` and `rt_ssl` with the same version, and "Medius Client Version" text (string scan of `work/bin/EBOOT.elf`).
- The toolkit's `libs/network/sysNet.c` answers every network call offline unless `PS3_NET_ONLINE` is set, and registers real host sockets when it is (lines 6 and 1104).
- The Resistance macOS port documents host and DNS override switches (`PS3_NET_HOSTS` appears in its `docs/TECHNICAL.md`, `ROADMAP.md` and launcher).
- Warhawk Revived's public status page data, read live: 4,472 accounts, 358 clans, 6 players online, one 32-player ranked game in progress.

One slip in the lane's report: it calls the disc program "v01.00" in one place; it is VERSION 01.01. Its file path for the program in one citation is also wrong; its own script reads `work\bin\EBOOT.elf`. Full report with every source URL: `work/team/online-research/ONLINE.md`.

## Result for Warhawk

| Question | Finding | Status |
|---|---|---|
| Local network play | The game's own LAN mode (UDP port 10029, broadcast discovery) is in the game code. The port's job is to pass real sockets: run with `PS3_NET_ONLINE=1`. A way to pick the right network adapter on a PC with virtual adapters may be needed | Reported from source reading; not tested |
| Fan servers | Two exist. **Warhawk Revived** (DNS 198.100.158.95, no whitelist) is active daily. **PSONE** (DNS 185.194.142.4, whitelist) says it is in testing with nobody online. Both need game version **1.50** | Checked live for Warhawk Revived |
| Protocol | Sony's "Medius" online stack, version 3.02, is built into the game program, so the port does **not** have to re-implement it. It gets translated with the rest of the game | String evidence checked; behaviour not tested |
| What the port must add | A host and DNS override so the game's server names resolve to a fan server, as the Resistance macOS port did; and an answer for the PlayStation Network sign-in ticket the game asks for | Reported |
| Biggest unknown | Whether the fan servers accept a locally made sign-in ticket or require one issued by the emulator's own network service, and whether their operators allow a native PC client at all | Only the operators can answer |
| An unexplained lead | Warhawk Revived's site already has a "PC" platform label next to "PS3" and "RPCS3", and one account name ends in `@PC`. Two web searches found no public native PC client. Ask the operators what "PC" means there | Open |

**Before any connection attempt:** contact the Warhawk Revived operators (their Discord) and get their agreement. A fan-run server kept alive by one person is not a test target.

## Preparing for the fan network without connecting (2026-11-22, lane `work\wave4\online-prep\`, Claude Sonnet)

No packet was sent to any game server; public pages and public repositories only. Checked by the lead: the platform labels in the lane's saved copy of the fan site's front-end script, the Horizon licence through GitHub's licence API (MIT), and a second web search for the other PC port (below). Design: `DESIGN.md` in the lane; draft message to the operators: `OPERATOR-MESSAGE.md`; sources: `sources.md`.

- **The build side is small.** The game's own online client (Sony Medius 3.02; the 01.50 program has a 2008 build of it, newer than the disc's) is translated with the rest of the game. The port needs: the game's server names resolving to the fan server, an exact allow-list of addresses so nothing else is reachable, and an answer to the sign-in ticket.
- **The ticket decides it.** Choosing Online requires a ticket of 1 to 65,536 bytes (`kb\network-loopback.md`). Emulator players get theirs from the emulator project's own account service (RPCN); with the emulator's "simulated" setting there is no ticket source. What the fan servers do with a ticket is not public: both are closed source. The one open Medius server read for comparison (Horizon, MIT; Warhawk is not in its game list) looks the account up by the name in the ticket and never reads the signature. That says nothing certain about Warhawk Revived.
- **A native PC client already seems to be known to Warhawk Revived.** Its site's front-end code has a platform value `nativepc` and labels account names ending in `@PC` as "PC" (separately from `@RPCN` for the emulator and `psn` for consoles).
- **Another fan is building a native PC port of Warhawk**, by a different method: per a forum thread from about a month ago that cites the Warhawk subreddit, a developer has been rewriting the game's systems as native PC code since July 2026 (not emulation and not recompilation), using files from the player's own copy, aiming to play with PS3 and emulator players on Warhawk Revived, and "getting close" to public testing. This is the developer's own report, read through a search summary because the forum page blocks automated reading; nothing has been released that we could find. https://www.neogaf.com/threads/warhawk-ps3-is-getting-a-pc-port-made-by-fans.1702731/
- **Traps for an online mode:** the game asks for a secondary DNS address too and takes an error path if that fails; the program has old vendor IP addresses hard-coded beside its host names, which now belong to other people, so the allow-list must refuse them; the toolkit's console-id call can derive its value from the Windows login name, and operators log that id, so use a random per-install value.
- **The operators' agreement comes first**, and only they can answer the ticket question. Contact is by their Discord, made by the owner.


## How players join today, from public sources only (2026-11-22, lane `work\wave4\join-info\`, Claude Sonnet)

No game, login or DNS server was contacted, no account was made, no Discord content was read. Checked by the lead: the public port's repository, releases and bundled documents (see the next section). Saved pages and video digests: `work\wave4\join-info\tmp\`.

- **PlayStation 3:** set the console DNS to 198.100.158.95 (secondary 1.1.1.1 or 8.8.8.8), automatic IP, no proxy, UPnP on; game version 1.50. (Warhawk Revived site and its two set-up videos.)
- **The emulator:** game at 1.50; per-game network settings Connected, PSN status RPCN, DNS 198.100.158.95, bind 0.0.0.0, UPnP on; a free RPCN account (the emulator project's own sign-in service, confirmed by an e-mail token).
- **A PC client:** nothing public connects to Warhawk Revived. The one public native port talks only to a server the player runs himself. The other port (a rewrite) is unreleased.
- **Rules a new client could break without meaning to** (their public pages): cheats are detected automatically and accounts may be removed without notice; any version other than 1.50 is refused; the server logs IP address, account name and the console id the game sends; it is one volunteer on personal hardware, so no load testing; the game must be the player's own copy.
- **Only the operators can say:** whether a locally made ticket is accepted, what makes an account show as "PC" on their site, whether a new client is welcome, and their full host and port list. Likely answered in their Discord (pinned posts about a PC port, ticket and login errors, anti-cheat rules); the lane could not read it.
- **Not found:** any terms of service for the RPCN sign-in service (its page blocks automated reading).

## A public native port of Warhawk 1.50 already exists (found 2026-11-22)

`RemakerGamee/RetroRemakes-PS3-Ports` on GitHub: "RetroRemakes Warhawk Port" 1.0.1, 1.1 and 1.2, released 17 to 19 November 2026 (repository created 14 November, no licence file in the repository itself, about 150 downloads). Checked by the lead through the GitHub API and by reading the documents inside the 1.2 zip. **Nothing from it has been run.**

- It is a builder ("PS3 Studio"): it makes a native Windows program from the player's own game and firmware, on ps3recomp commit `a6d76c8` plus an overlay of changed files. Its notice says the combined work is **GPL-2.0-only** because some files derive from the emulator; files without such code are MIT.
- It targets the **US disc BCUS98117** with 1.50 only; other regions "not supported or tested".
- Its changelog claims gameplay (a hosting freeze fixed, a sky fix, mouse aim, full screen) and lists sound as "mostly silent or choppy" in 1.2.
- Online is play with friends on a bundled lobby server the player runs himself (the open-source Horizon and SVO servers, GPL-3.0), reached through a host-name override file. Its sign-in uses a ticket the client builds itself with an empty signature, for that self-hosted server. It does not connect to Warhawk Revived.
- Its own notes on the offline network state match what this project found independently: the game's network thread polls the link state twice a second, and the right answer after init is "disconnected, no error".
- A study of what it changed for Warhawk, and of what this project may reuse (MIT files) or only learn from (GPL files), is lane `work\wave4\rr-study\`.
