# Giving an online-first console game a network that stays on the PC (ps3recomp)

**The job.** A PS3 title waits for `cellNetCtlGetState` = IP obtained (3) before it will start a local or LAN match, then opens
UDP sockets. "Offline" answers (error, or state 0) strand it on "Cannot establish a Network connection". The toolkit's only other
choice, `PS3_NET_ONLINE`, gives real sockets that can reach the internet. Answer: a third mode, switched by `PS3_NET_LOOPBACK=1`.

**Method that worked (patch 0003 for Warhawk, toolkit v0.20.0).**
1. Read what the game asks, in order, from an emulator log of a run that got past the screen (here `network.tsv` from RPCS3's log
   with a 127.0.0.1 config): the GetInfo codes, the socket calls, ports. Also list the game's imports (`imports_named.json`):
   `sys_net`, `cellNetCtl`, and **any module that opens host sockets itself** (cellHttp, cellNet resolver, np_psnr).
2. cellNetCtl: state IPObtained, link up, every info code answered. Address 127.0.0.1, netmask 255.0.0.0 (so a broadcast derived
   from address and mask is 127.255.255.255), gateway and DNS 127.0.0.1. Wireless-only and unset codes: `NOT_AVAIL`.
3. sys_net: keep real host sockets, hold every address to 127.0.0.0/8 at the one place addresses enter (a classifier:
   any, loopback, broadcast, other). any binds 127.0.0.1; broadcast is rewritten to 127.0.0.1 same port; other destinations
   return ENETUNREACH (`0x80010233`) before the OS call; names fail at once, dotted quads pass; unbound sockets get a
   127.0.0.1 bind before first send/connect/listen (the OS would bind the wildcard, which the LAN can reach).
4. Close the side doors: cellHttp and the cellNet resolver call `connect`/`getaddrinfo` directly, outside sys_net; psnr connects to
   a server. Each needs its own guard. The new mode must win over `PS3_NET_ONLINE` and `--psnr`.
5. Windows: set SIO_UDP_CONNRESET off on UDP sockets, or the next recv after a broadcast into an empty loopback port fails with ECONNRESET.

**How to test "nothing leaves the PC" (this is the part to copy).** Compile the module into the test (`#include "../sysNet.c"`),
and before that `#define sendto/send/connect/getaddrinfo` to wrappers that record the destination and then call the real function
(include winsock first, define the wrappers with the real names, then the macros). Assert: every recorded destination is 127.x.x.x
unicast, the refused calls made zero host calls, the resolver was called zero times. Send to a non-loopback address only to see it
refused, use 192.0.2.1 (TEST-NET-1), and check the classifier says OTHER before the send. Then break the code one safe way at a time
(mutation) and see the test fail; never run a mutant that lets a real non-loopback send through.

**Traps.**
- Working tree is CRLF (autocrlf), index LF: edit through a script that reads LF and writes CRLF, or `git apply` of your own patch
  will not match. Generate the patch from the index (`git add -A; git diff --cached`) and prove it on a fresh clone.
- The tool that edits files here mangles backslashes in shell heredocs; write scripts to files.
- A failed assert on Windows can leave the process alive in error reporting and hold the pipes: run tests with a timeout and kill the tree.
- OS UDP counters are useless as proof on a busy PC (hundreds of datagrams a second from other programs).
- A numeric hostname still goes to `getaddrinfo` inside cellHttp; count resolver calls only across the refused requests.
- `PS3_NET_ONLINE`'s old reader caches its answer; read the loopback switch uncached so a test can flip it.
- The default (offline) mode of cellHttp already connects out for real; only the new mode guards it.

**Good result:** log shows `[sys_net] PS3_NET_LOOPBACK: ...` and `[cellNetCtl] GetState() -> IPObtained`; tests print the host-call
record with `destinations off 127.x.x.x unicast: 0` and `resolver calls: 0`. **Bad result:** the game still polls GetState forever
(look at which code it asks that returned NOT_AVAIL/INVALID_CODE), or a refused-destination line is missing from the log.

## Checked by the lead (2026-11-22)

Source lane: `work/wave2/net-loopback/` (Claude Sonnet). Patch: `0003-net-loopback-mode.patch` (18 files; applies to toolkit v0.20.0 after patch 0001). I read the guard in `libs/network/net_loopback.h` (destinations are classed as "this host", loopback, broadcast-delivered-locally, or other; "other" is refused before the operating system is called) and re-ran the lane's boundary test (`D:\tmp\warhawk-net-loopback-build\test_sys_net_loopback.exe`): it wraps the host's send, connect and name-lookup calls and reported `destinations off 127.x.x.x unicast: 0`, all checks passed. The lane also broke the code on purpose in eight ways and the tests caught each.

**Not yet proven:** the patch has not been run with the game. That is the integration lane's job.

## What matters for this project

- Switch: `PS3_NET_LOOPBACK=1`. **Set it on every run of the game from now on.** The stock toolkit's web-request code (`libs/network/cellHttp.c`) has no offline check, so in the default mode a game that makes a web request reaches the real network. Loopback mode confines that code to 127.x.x.x too. None of the disc-build runs up to run 11 made a web request (checked in the logs).
- Never set `PS3_NET_ONLINE` for this project unless David decides to go on a LAN or to a fan server; that is a separate, later decision (`kb/online-play.md`).
- With the switch on the game should see: network state "IP obtained", address 127.0.0.1, sockets that work on this PC, a broadcast on the game's LAN port 10029 delivered back to local listeners, any other destination refused at once, and name lookups failing at once.
- Open questions the first game run will answer: whether the game accepts its own broadcast (needed for a host to see its own game), and what the game does next after the network check passes.
- Two copies of the game on one PC cannot see each other in this mode (the first one owns port 10029). Two-PC LAN play needs the allowlist approach the sibling ports use (`kb/known-fixes.md`).

## Follow-up patch 0004: the default mode is silent too (2026-11-22)

`work/wave2/net-loopback/0004-net-default-silent.patch`, applied after 0003. With neither `PS3_NET_ONLINE` nor `PS3_NET_LOOPBACK` set, the network libraries make no socket, connect, send, name-lookup or own-address call. Before it, two paths ignored the offline setting: the web-request function (`cellHttpSendRequest`) and the "what is my address" query. The worker searched upstream first and found no existing issue or fix for this; one sibling port gates its sockets on a switch but not these two paths.

- A web request in default mode now fails at once with the console's "network unreachable" error; the address query answers "not connected".
- Tests wrap the host's socket, connect, send, name-lookup and host-name calls and assert zero calls in default mode. The lead re-ran `test_sys_net_default.exe` with no switches set (all 43 checks pass) and `test_http_loopback.exe` (zero connects off 127.x.x.x, 77 checks pass).
- The worker listed every host-network call it examined in `cellHttp.c`, `cellNet.c`, `cellNetCtl.c` and `sysNet.c` with a verdict for each (in its messages, summarised in `work/wave2/net-loopback/REPORT.md`).
- Patch order on toolkit v0.20.0: 0001, 0003, 0004. Not yet run with the game.

This implements the project rule "Online is opt-in. Nothing contacts the network unless the player chose it" (`PLAN.md` section 9, rule 6).

## Local sign-in: patch 0007 (2026-11-22)

`work/wave3/np-loopback/0007-np-loopback-signin.patch`, applied after the integration lane's series 0001 to 0006 (`work/port-0150/patches/`). Why it was needed: Warhawk 01.50 will not open Local Games, or even finish booting with a network link present, until the PlayStation Network manager reports "online" (status 3; offline is -1, with three in-between stages: `libs/network/sceNp.h` lines 121 to 125). The stock toolkit reports online only when its own matchmaking service is enabled.

What the patch does when loopback is on and its link is up:

- `sceNpManagerGetStatus` answers 3 at once (the emulator's simulated-sign-in setting does the same; skipping the in-between stages is deliberate, since a game that polls a fixed number of times could miss "online"), and a registered sign-in callback is delivered.
- The id getters return a local identity. `PS3_NP_ONLINE_ID` sets the name; the default is `PS3Player`.
- **No ticket is made.** Ticket requests are accepted and answered as failed. A sibling port forges a ticket for its online lobby; this patch does not, because that imitates an account service. Friends, messages and matchmaking keep their offline answers.
- Default mode and the real-socket mode are unchanged.

Checked by the lead: re-ran `D:\tmp\warhawk-np-loopback-build\test_np_loopback.exe`; it wraps the host's socket, connect, send, name-lookup and host-name calls without forwarding them and ends with all six counts at 0 over the whole sign-in, 109 checks passed. The worker also broke the logic on purpose in eight ways and each was caught. **Not yet run with the game.**

What the worker traced in the 01.50 program: the login state machine at `0x25CC00` to `0x25DA80`; after "online" the Local Games path asks for the two ids, the account age, a content-rating flag and a chat-restriction flag (a negative answer is failure, a non-zero flag takes a restricted path); only the Online menu path asks for a ticket. One call at the end of the boot-time sign-in, `sceNpDrmProcessExitSpawn`, is still unresolved and answered as success.

After applying: regenerate the handler table (`gen_hle_nids`) and rebuild, because the patch adds one function the generated table must list.

## The game's sign-in machine and its modes (static reading, 2026-11-22; not yet confirmed by a run)

From the toolkit worker's disassembly of the 01.50 program (function `0x25CBD0`). "Proven" means read directly from the code; "inferred" means not yet seen in a run.

- **Proven:** a mode word (global at `0x85D240`) picks the path. Only mode 2 registers the sign-in callback and requests a ticket. Modes 1 and 3 skip the ticket (branch at `0x25D1D4`) and finish. With PSN status "offline", mode 3 still finishes; modes 1 and 2 show an error dialog.
- **Proven:** the Main Menu handler at `0x36C360` sets the mode from the selected item: item 0 stores 3, item 1 stores 2, item 2 stores 1 (if a check at `0x134B78` allows), items 3 to 5 store nothing. Two other places store mode 2 without the menu: `0x9FF04` and `0x14B2F4` (the second also raises the "Network Initialisation" screen).
- **Inferred from the menu order** (Training, Online, Local Games, Options): Training is mode 3, Online is mode 2, Local Games is mode 1. So Local Games needs the sign-in status to say "online" but never asks for a ticket, which is exactly what patch 0007 provides; Training tolerates no sign-in at all.
- **Proven:** the ticket step succeeds only with a ticket of 1 to 65,536 bytes. No honest answer gets mode 2 (Online) through without an account service. A failed ticket leads to an error dialog whose only exit is a button press; the automatic retry seen in runs 20 and 31 (15 sign-ins a minute) is not explained by the machine itself.
- **Tested and wrong:** pressing Back does not leave the ticket retry loop (run 31).
- **Expected consequence of patch 0013:** the game's network thread no longer ends at boot; it keeps polling the link state twice a second. A link brought up after boot (`PS3_NET_LOOPBACK_LINK`) should therefore be noticed now, which it was not before (run 16). The planned way into Local Games is: boot offline, reach the Main Menu, bring the link up, choose Local Games.

## Corrected by the emulator reference (2026-11-22, 17:00): Local Games needs no sign-in

The real 01.50, with a link present (all addresses loopback) and PSN disconnected, goes Main Menu, Local Games, LAN Login, LAN Home Page, Create Game with **no sign-in and no error screen** (`work\rpcs3-reference-0150\match\run-S2\`). It does no sign-in at boot either. So:

- The local sign-in of patch 0007 answered a problem our own build created (a boot-time sign-in the real game never does). It is not needed for Local Games. It is being moved behind its own switch, off by default; the loopback default becomes "link up, signed out", as on the reference.
- The inference above that Local Games is "mode 1 and needs the status to say online" does not hold on the real game. The item-to-mode table is proven from the code; what each mode is used for is not.
- What Local Games really calls, in order: `sys_net_infoctl(cmd=53)`; a UDP socket; bind to port 10029; broadcast and non-blocking options; `cellNetCtlGetInfo` for the IP address and the link; `recvfrom` polled on the main thread; `cellNetCtlNetStartDialogUnloadAsync` with no load before it. On pressing Login: `sceNpManagerGetNpId`, which **fails** with "not initialised" on the real game, and `sceNpCommerceGetProductCategoryStart`; the game continues to the lobby regardless.
- At boot with the link up the real game asks nine `cellNetCtlGetInfo` codes (1, 5, 2, 13, 16, 17, 18, 19, 20). The native build is asked code 14 as well, which points at a wrong answer to code 13 (the IP configuration type); being fixed.

**Lesson:** the sign-in work was designed from our own build's symptoms and from reading the game's code, before any reference run existed for that path. One reference run replaced both. Get the reference first.

## Reference for choosing Online with a link and no PSN (2026-11-22, 17:25)

Real 01.50 on the emulator, link up on loopback, PSN disconnected (`work\rpcs3-reference-0150\match\run-S6-online\`): it ends, and stays, on "Network Error: You need to be signed into the PLAYSTATION Network to play online mode" with Back. No retry loop, no `sceNpTerm`, no "Network Shutdown".

- Calls in order: `sys_net_infoctl(53)`; the LAN socket (socket, bind, broadcast and non-blocking options); a **second socket whose bind fails with "address in use"**, closed again, repeated about every 3 s (the game takes the error calmly); `sceNpInit`; `sceNpBasicRegisterHandler`; `sceNpManagerGetStatus`; a system-utility callback registered; `cellNetCtlNetStartDialogLoadAsync`, and half a second later `cellNetCtlNetStartDialogUnloadAsync`; the callback unregistered; `sceNpManagerGetStatus` again; then the dialog.
- Never called: the id getters, the sign-in callback registration, the ticket request.
- **What it shows about the native answers:** the native text "Cannot establish a Network connection" is the other branch of the game, taken when the network-start dialog reports an error. The real game with a link gets a good result from that dialog and a "not signed in" status. So in loopback mode the dialog must finish by itself with success, the status call must succeed with "offline", and a second bind of port 10029 must fail with "address in use".
- Still unobserved on the real game: what happens after a ticket request (that needs a signed-in PSN, which this project does not simulate).
