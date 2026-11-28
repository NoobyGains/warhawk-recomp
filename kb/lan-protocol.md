# How Warhawk's Local Games finds and lists games on the network

**Answer:** one UDP exchange on port 10029. A searching console broadcasts a fixed 188-byte request to `255.255.255.255:10029`; every host answers with a 372-byte "server information" datagram sent straight back to the requester. This is documented by the public source of the archived Warhawk Reborn connectors, and the size, address and port match what this project's own emulator log shows the game sending.

Done 2026-11-22 by lane `work\wave4\lan-protocol\` (Claude Sonnet, reading public source only; nothing was run or captured). Checked by the lead: the port constant in the public source (`warhawk.h` line 9 of `warhawkreborn/connector_cli`), and the game's own 188-byte send to that address and port in `work\rpcs3-input-check\disc-island-outpost-asmjit.log` lines 32074 to 32075. Field tables: `packet-layout.md` in the lane; sources and licences: `sources.md` there.

## Wire facts (from the public source)

- Every datagram starts with the bytes `c3 81`, then a little-endian 16-bit count of the bytes that follow. Request: 4 + 184. Reply: 4 + 368.
- The request is a constant; nothing in it identifies the sender that any implementation uses.
- The reply carries the host's IPv4 address twice (offsets 112 and 176), the port (10029), a 32-byte game name, the level's folder name (24 bytes; `multi02` is Island Outpost), the mode, player counts and limits. The meaning of about 60% of the reply bytes is unknown.
- Hosts answer to the request's source address; the connectors collect replies for one second.
- **No game-version field** appears in any of the four public repositories.

## What it means for this port

- **Hosting a game needs no discovery.** Create Game on one PC does not depend on anyone answering.
- **In loopback mode a search will most likely list nothing**: the searcher hears only its own request, and nothing sends a 372-byte reply. That is inference from the protocol; what the game does with its own request is not in any source.
- **Two PCs on a real network** need UDP port 10029 open both ways and broadcast delivered between them; on a PC with virtual network adapters the broadcast must go out of the right one (`kb\online-play.md`).
- **Do not bind two sockets to the same address and port on one PC**: an old emulator issue (8570) shows the connector and the emulator fighting over it. Two instances on one PC need distinct loopback addresses.

## Method worth reusing

- `gh api repos/<org>/<repo>/git/trees/HEAD?recursive=1` lists a repository's files and `gh api .../contents/<path> --jq .content | base64 -d` reads one: no browser, nothing blocked.
- Recompute every field offset from the structure sizes with a script before trusting a table (`verify_offsets.py` in the lane).
- Check the licence of each repository first. Here only the Windows connector has one (MIT); the others were read for behaviour and nothing was copied.

## Not verified

The game's actual request bytes (our log prints only the length); whether the game accepts a hand-built reply with the unknown fields zeroed (replaying a real one is the method the connectors use); whether the match itself also runs only on port 10029; whether replies go to the request's source port. No public repository or protocol document was found for the PSONE network.
