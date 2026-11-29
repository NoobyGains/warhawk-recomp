# Warhawk in Ghidra

The unit of analysis for executable code is a particular binary, address space and build. For the 01.50 main executable, the project can start at a gameplay question, locate the PowerPC function, open its reconstructed C, inspect its callers and compare the result with a real match. The SPU processors, graphics shaders and game scripts each use a different instruction set. The atlas follows their interfaces back to the main executable and records their own analysis results.

## Inspect a game behavior

```powershell
python -B -m tools.game_control ghidra-coverage
python -B -m tools.game_control code-coverage --subsystems
python -B -m tools.game_control behaviors --id infantry.aim_target
python -B -m tools.game_control symbols 0x003467E8 --calls --call-limit 8
python -B -m tools.game_control knowledge why function:0x003467E8
```

For aiming, `0x003467E8` commits the selected actor. Pistol submission, health loss and score credit occur at different sites. The observer reads these separately, with the identities of both local players and a guest frame number. A completed decompilation can still contain unresolved calls, opaque instructions or low-confidence names. The coverage command reports what each count measures.

To study indirect calls on the PC build, the opt-in coverage observer logs the guest call site and distinguishes a requested destination, a successful lookup, dispatch to the handler and return to the caller. Its inputs are bound to the executable and call-table hashes. Compare a captured target with the receiver and game state for that execution before generalizing it to another path. [Indirect-call coverage build and record format](../tools/game_control/indirect/README.md)

This query starts at a handler and finds the caller that observed its return. Run 225 links handler `0x0068EE80` to the guest call instruction at `0x0068B270` inside `0x0068B158`. The result includes the run, guest address and source row. To walk the same evidence forward, start at the call instruction.

```powershell
python -B -m tools.game_control knowledge neighbors function:0x0068EE80 --relation observed_implementation_return --direction in
python -B -m tools.game_control knowledge neighbors unresolved-call:0x0068B158:0x0068B270 --relation observed_implementation_return --direction out
```

For a gameplay example, query the vehicle-seat eligibility call. During the two-player interval of run 226, the avatar attachment check reached `PilotSlot::CanOccupyVehicleSlot` at `0x001AFAA0` and its implementation returned. The seat occupancy check and the subsequent boarding outcome require separate observations.

```powershell
python -B -m tools.game_control knowledge neighbors unresolved-call:0x00143BF0:0x00143C48 --relation observed_implementation_return --direction out
```

The aircraft update provides an example of one instruction dispatching to different handlers. On the 01.50 image, the active pilot state selects one of six concrete update methods. The native traces recorded returns from four at that instruction. Run 226 reached the inactive wheel-dynamics update. Run 227 reached hover and ground transition, forward flight, and boost. Query the instruction to see all four observed targets, or query the forward-flight handler to find the original observation.

```powershell
python -B -m tools.game_control knowledge neighbors unresolved-call:0x0016C868:0x0016C92C --relation observed_implementation_return --direction out
python -B -m tools.game_control knowledge neighbors function:0x0017BB88 --relation observed_implementation_return --direction in
```

The state-transition review traced 16 of the 7,918 indirect sites that lacked a target in the baseline. It found returned implementations for 11 of those sites in runs 225–227. A separate observer in run 227 recorded a Triangle acknowledgement and a hover-to-flight transition for the same aircraft. The indirect trace rows provide build and call-site provenance. The actor and controller records provide the identity and frame interval. During landing, the transition guard uses horizontal speed and a down-cast from a vehicle anchor. Proof of settled contact comes from the wheel and hull measurements. These observations cover distinct stages of the behavior.

The prepared local knowledge graph also traces two archive completion calls. When `WorldLoader::BeginChunkLoad` supplies the callback, both the empty-path branch and the queued archive worker call `WorldLoader::OnChunkLoadComplete`. The static edges carry that producer scope because other producers can supply different callbacks. Runs 225–227 each retained one returned-target record for each site. The traces identify the returned function. They do not identify the package loaded by an individual call.

```powershell
python -B -m tools.game_control knowledge neighbors unresolved-call:0x003FA080:0x003FA1C8 --relation indirect_conditional_exact --direction out
python -B -m tools.game_control knowledge neighbors unresolved-call:0x003FA5E0:0x003FA878 --relation indirect_conditional_exact --direction out
```

On the prepared machine the annotated 01.50 project is at `work/re/ghidra-projects/20261129/warhawk0150.gpr`. Open the program `EBOOT-0150.elf` and use **Window → Bookmarks**. Its 884 project bookmarks comprise 218 behavior links, 399 script native registrations, 45 interpreter cases and 222 reviewed function roles. They span 785 bookmarked instruction addresses in 739 function entries. The presence of a registered command describes an available operation. The number of statically reachable uses describes the analyzed scripts.

## Recreate the bookmarks

From the project root, run the following against the prepared local metadata. Supply a fresh output filename. The script dispatch file comes from the decoded TVM3 corpus. The three role options load the original, gameplay, and rendering and sound reviews in order.

```powershell
python -B -m tools.game_control ghidra-marks $bookmarks --scripts work/team/resume-20261129/ghidra-scripts/dispatch.json --roles work/team/resume-20261129/ghidra-roles/output --gameplay-roles work/team/resume-20261129/ghidra-roles/gameplay --media-roles work/team/resume-20261129/ghidra-roles/pass2-roles
```

The generated TSV is byte-identical to the prepared machine's `work/re/ghidra-projects/20261129/marks-aggregate-884.tsv`, SHA-256 `13527db027e07469bf152dd31d7f0812a985c33d766069103de491280bc40407`. On that machine, verification details are in `work/team/resume-20261129/ghidra-roles/pass2-roles/REPORT.md`.

Run the supplied Ghidra script with the TSV path as its argument on a working copy of the project. It validates the executable SHA-256, function ownership and instruction addresses before applying bookmarks. Reapplying updates the same bookmark categories. [Ghidra script](../tools/game_control/ghidra/WH_BehaviorBookmarks.java)

## Interpreting the results

| Part of the game | Evidence used |
| --- | --- |
| Main executable | Address-keyed Ghidra pseudocode, PowerPC instructions, call graph, data and string references, role confidence and runtime events |
| SPU jobs | SHA-identified embedded image, local-store address, processor-specific disassembly and decompilation, DMA direction, producer and consumer |
| Graphics | Guest render functions, RSX shader identity and instructions, captured draw operations, host resource bindings and images |
| Game scripts | Control flow from script entry points, native ID registration, Ghidra handlers, interpreter branch destinations and content source |
| Maps and models | Placement records, triangle collision, mesh/material/rig data, reader functions and measured positions in a particular layout |
| Audio, menus and sessions | Guest media or menu data, consuming functions, imports, host implementation and observed user-facing outcomes |

The [game-control guide](GAME-CONTROL.md) shows how to reproduce a map query, inspect a frame and relate an observation to the running game. The [Ghidra decompiler guide](https://ghidra.re/ghidra_docs/GhidraClass/Advanced/improvingDisassemblyAndDecompilation.pdf) describes how recovered types, flow and instruction boundaries affect the reconstructed C.
