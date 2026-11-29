# Researching a Porting Fault in the ps3recomp Ecosystem

## What the job is
Before debugging a fault in a `ps3recomp` port from scratch, locate what is already known in upstream `sp00nznet/ps3recomp`, active sibling ports, and RPCS3's issue/wiki history. Deliver verified URLs, read dates, verbatim quotes, and concrete next steps—marking anything unconfirmed `UNVERIFIED`.

## Exact sources and commands that work
1. **Upstream toolkit (`sp00nznet/ps3recomp`) — check commits, open PRs, and issues first:**
   - Use `gh api` (5,000 req/hr) rather than web scraping, and parse JSON in PowerShell (`ConvertFrom-Json`) or a `python -B` script (avoid `--jq` pipes in PowerShell):
     `gh api "repos/sp00nznet/ps3recomp/releases?per_page=10"`
     `gh api "repos/sp00nznet/ps3recomp/commits?since=<YYYY-MM-DD>T00:00:00Z&per_page=50"`
     `gh api "repos/sp00nznet/ps3recomp/pulls?state=open&per_page=50"`
   - Open PRs are gold: major fixes (e.g., `cellVdec` races, D3D12 `SCREEN_AS_TEX` bugs, SPURS overlays) often sit open with full root-cause write-ups and test evidence long before merge.
   - Fetch exact source lines via `curl.exe -sL https://raw.githubusercontent.com/<owner>/<repo>/<sha>/<path>` (no rate limit).
2. **Sibling ports — find the *live* repos first:**
   - Search recently pushed repos (`gh api -X GET search/repositories -f q="ps3recomp" -f sort=updated`).
   - Highest-signal port docs: `erikomis/resistance-recomp` (`docs/TECHNICAL.md`, `ROADMAP.md`), `miroslavdanutalexandru-alt/Resistance-Fall-of-Man-Recomp` (`README.md`, `setup.ps1`, `build.bat`), `undecuple/project-helghast` (`docs/KNOWN_ISSUES.md`, `port/net/`), `JonathanDC64/Soulbrandt` (`docs/110-movies-on-windows.md`), `sp00nznet/twistedmetal` (`docs/`).
   - Check the port's **released branch** (e.g., `main`), not just its default branch.
3. **RPCS3 issues, wiki, and forums (behaviour only — never copy GPL code):**
   - Issues/PRs are open via `gh api -X GET search/issues -f q="repo:RPCS3/rpcs3 <Game>"` and `gh api repos/RPCS3/rpcs3/issues/<n>/comments`.
   - `wiki.rpcs3.net`, `forums.rpcs3.net`, and `rpcs3.net/compatibility?patch` return Cloudflare 403. Route around via the Wayback Machine:
     `curl.exe -s "https://archive.org/wayback/available?url=wiki.rpcs3.net/index.php?title=<Game>"`
     then fetch `<timestamp>id_/<url>` with `curl.exe -sL --compressed`. The archived wiki page contains full YAML game patches, PPU hashes, and revival DNS entries.
4. **Engine talks and hardware context:**
   - Search for primary developer blogs (`blog.playstation.com`), graphics references (`blog.selfshadow.com`), and GDC/SIGGRAPH citations; always fetch the primary page to verify names and quotes.

## Traps we hit
- **GitHub `search/code` rate-limits at 10 req/min (HTTP 403).** Batch queries carefully, prefer `search/issues` (30 req/min) and `raw.githubusercontent.com` + local `Select-String`.
- **Search-engine summaries hallucinate details.** One summary turned "Bruce Woodard" into "Michael Woodard" and dropped nuance; always open the primary URL before quoting.
- **Unmentioned transitive DLLs on Windows.** `ffmpeg_runtime.c` only calls `LoadLibraryA` on `avutil-*.dll` and `avcodec-*.dll`, but BtbN's shared `avcodec-61.dll` silently fails to load unless `swresample-5.dll` sits beside it.
- **Default-on D3D12 heuristics (`SCREEN_AS_TEX=1`)** hide behind unrelated symptoms (ghosting, blank video). Always read the backend source around default `getenv()` values.
- **Post-release regressions** show up in issues filed hours after a tag (e.g. `#843` on v0.20.0); always check `issues?state=all` sorted by newest, not just `releases`.

## How to tell a good result from a bad one
- **Good:** Every finding has a direct public URL (never a search-redirect URL), a read date, a short verbatim quote or file:line reference, an explicit `UNVERIFIED` tag where primary proof is missing, and a concrete "what to try" checklist tied to real flags/PRs.
- **Bad:** Citing search summaries without opening primary sources, missing unmerged open PRs or post-tag regressions, or confusing a port-local switch (`RSX_CLEAR_SCISSOR`) with an upstream one (`PS3RECOMP_ENG_RECT_CLEAR`).

## Checked by the lead (2026-11-22)

Source lane: `work/wave2/web-research/` (Antigravity, Gemini 4 Neon). Full findings with every source URL and quote: `work/wave2/web-research/FINDINGS.md`. The top finding was checked in the toolkit source and then proven by a run; the rest are leads for the lanes fixing each fault and are not yet tested here.

## Known fixes and leads for Warhawk's open faults

| Fault | Finding | Status |
|---|---|---|
| Ghost copies of moving text | The Direct3D 12 backend's `SCREEN_AS_TEX` switch defaults to 1: it copies the screen and substitutes the copy for any screen-sized texture the game samples. Run with `SCREEN_AS_TEX=0`. Upstream pull request #773 addresses it | **Proven** on the disc build (`work/first-lift/logs/run-11-*.png`) |
| No video | Build with `-DPS3RECOMP_FFMPEG_RUNTIME=ON -DPS3RECOMP_FFMPEG_INCLUDE_DIR=<folder with libavcodec/avcodec.h>`. FFmpeg is not linked; at run time the decoder loads `avutil-<major>.dll` then `avcodec-<major>.dll` and rejects a major version that differs from the headers. The Resistance PC port ships the BtbN `win64-lgpl-shared` 7.1 build (`avcodec-61.dll`, `avutil-59.dll`, `swresample-5.dll`) beside the exe. Upstream pull request #812 concerns tearing in RGB video | Lead; being tried in the port-0150 lane |
| Network for local play | The emulator evidence confirms Warhawk needs the "IP obtained" state for Local Games. The stock toolkit has no loopback-only mode. Two sibling ports restrict the real-socket mode with an allowlist instead: `erikomis/resistance-recomp` (`PS3_NET_ALLOW`, `PS3_NET_LOCAL_IP`, `PS3_NET_NO_UPNP=1`) and `undecuple/project-helghast` (`net_policy.c`) | Lead; passed to the net-loopback lane |
| SPU jobs | Lift the policy module at base and entry 0xA00 and register it by image; lift jobs with their real header bases and explicit code-end bounds so no data is lifted as code; verify with `SPU_INTERP_STATS` and `SPU_DUMP_MISS`. Upstream pull requests #779 and #631 are named as fixes to keep in reserve | Lead; the spu-0150 package follows this shape |
| Toolkit pin | No commits on upstream `master` after v0.20.0. Upstream issue #843 (2026-11-22) reports that the v0.20.0 merge dropped two earlier fixes: #822 (mutex wake order) and #646 (SPURS context handlers) | Keep the pin; read #843 if SPURS calls look unregistered |
| Worth having for 01.50 | The community's emulator patches for BCES00008 01.50 give four known code sites (60 fps flag, motion blur off, skip intro, clouds off). RPCS3 issue #6443: a 16x16x16 3D texture used for colour grading can black out the scene if unsupported. RPCS3 #12786 and toolkit issue #823: sound effects cutting out, tied to floating-point behaviour | Leads for later stages |
| Silent freeze: no crash, no flips, every thread idle (perf lane, 2026-11-29; fix 0142 written, not run) | **Signature: the main thread is inside `joblist_wait` (`func_004A12D0`) in a system call, and every one of the eight job lists at `0x00BE8D00` has reached its end marker.** The game polls a job list 10,000 times with 30-microsecond sleeps; if it is still not done it calls lv2 syscall 142 (`sys_timer_sleep`, argument in SECONDS) with 100000 (code at `0x004A1320-0x004A1330`), i.e. it sleeps about 28 hours, and the toolkit does that faithfully. Anything that holds the SPU workers for more than about a third of a second reaches it (seen once: run 213, the SPU float-check build, level entry). How to check a dump: `work\team\lead-20261128\perf\tmp\dump213.py <dump> <exe base> <vm_base RVA from the map>` prints the eight lists with marker and progress; in a Very Sleepy capture `perf\tmp\sleepy_threads.py` shows the main thread waiting under `joblist_wait` with `func_004A12D0` itself as the nearest lifted frame (in a healthy run it is `func_004A1170`). Run 175 (the NaN hang) does NOT match: there the main thread was spinning, not waiting. | Fix 0142 (`work\team\lead-20261128\perf\p0142`, `PORT_JOBWAIT_FIX=0` turns it off): at that one call site wait 100 ms and let the game poll again. Host-tested; not run in the game |
