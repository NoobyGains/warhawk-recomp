# Silent music (fixed): the game was told the player's own music was playing

**Answer: fixed and confirmed in the game on 2026-11-22 at 19:04.** The game asks the system every frame whether the player's own background music (the console's music player) is playing, and mutes its own music if so. The toolkit's answer said "playing" every time, because two constants were reversed. With the answer corrected the title music plays, at the right speed. Sound effects were never affected, which is why button sounds worked all along.

## The chain, each link with how it was checked

1. **Symptom** (integration runs 63 and 64, read by the lead from the worker's report): with the second SPU package the music voices advance in the synthesiser; sound effects reach the mix (peaks 0.46 to 0.49); the music contributes exact zero to a 69 s capture; the game's music-gain path is never taken.
2. **The real game makes the call every frame.** `cellSysutilGetBgmPlaybackStatus` from the main thread, return address `0x14B1DC`: 2,204 calls in a boot, 13,944 in a match (emulator logs and first-seen tables in `work\rpcs3-reference-0150\`). Read by the lead.
3. **What the game does with the answer** (EU 01.50, `0x14B1D4` to `0x14B200`, disassembled by the lead): it passes a buffer at `r1+0x70`; if the call returns 0, flag = (byte 0 of the buffer == 0), otherwise flag = 0; it calls `0x3D6120(object, flag)`, which chooses one of two multipliers for the music volume and stores it at object `+0x68`. So byte 0 == 0 means "system music is playing".
4. **What the toolkit answers** (`libs/system/cellSysutil.h` lines 93 to 95, `cellSysutil.c` lines 538 to 558, read by the lead): it defines STOP = 0, PLAY = 1, writes its "stopped" value 0 into byte 0, and clears 40 bytes.
5. **What the real values are** (the emulator's public header and implementation, `rpcs3/Emu/Cell/Modules/cellSysutil.h` and `.cpp`, master branch, fetched by the lead on 2026-11-22; read for the interface and behaviour only): PLAY = 0, STOP = 1; ENABLE = 0, DISABLE = 1; the status structure is 32 bytes (player state, enable state, a 16-byte content id, a fade ratio 0 to 255, 13 reserved bytes); the emulator answers STOP, and ENABLE once the game has called `cellSysutilEnableBgmPlayback`. Second source, found by the toolkit lane: the open PS3DK header `sdk/include/cell/sysutil_bgmplayback.h` (github.com/FirebirdTA01/PS3DK) agrees on the values, the 32-byte and 8-byte layouts, the error codes and the fade values; neither source has a PAUSE value.

So the toolkit has PLAY and STOP reversed, uses a wrong layout, and writes 8 bytes past the game's 32-byte buffer on its stack every frame.

## Confirmed in the game (integration run 69, measured by the lead)

- **Build:** the integration lane's own experiment patch 9003, the same correction as toolkit patch 0032 (found independently by the worker from the sound side at 19:01: the category-1 music level is multiplied by the value at object `+0x68`, which was 0.0). The next rebuild uses 0032 in its place.
- **Before (run 67, same route):** the 59 s capture has sound only in two bursts (the START sound and the menu blips), silence otherwise.
- **After (run 69):** continuous sound from about 23 s to the end, every sample non-zero, RMS 0.05 to 0.12.
- **It is the right music at the right speed:** the capture was cross-correlated with the game's own track (`music/shell/maintitle2.mp3`, decoded with ffmpeg, both at 8 kHz mono). Capture windows 36-42 s, 44-50 s and 52-58 s match the track at 12.85 s, 20.85 s and 28.85 s with waveform correlation 0.91, 0.92 and 0.95: eight seconds apart to the hundredth, so no drift and no gaps in those windows. Resampling the capture by plus or minus 1% drops the correlation to about 0.1, so the speed is right to well under 1%.
- **A copy to listen to:** `work\play\audio\native-title-music-run69.wav` (not in git). Scripts: `D:\tmp\f32_check.py`, `D:\tmp\music_match.py` (capture format: raw 32-bit float, stereo, 48 kHz).
- **Needed besides this fix:** the second SPU package (`lifted-v2`), without which the music voices did not advance.
- **In a level too (integration run 70, measured by the lead at 19:08):** sound through the menus, the loading screen and the level (every sample non-zero from 40 s to the end of a 195 s capture). The level's own track (`music/multi/ground_06.mp3`) is in the mix: eight 6-second windows match it with correlation 0.55 to 0.86 (lower than on the title because effects and ambience are mixed in) at a constant offset, so the speed is right. The level-start sound calls now appear as on the real game: a second audio port, the microphone event queue, and the port level 4.0. Only the per-frame chat-restriction check is still never made.
- **Not yet checked:** a human ear on the whole mix.

## Fix

Toolkit patch 0032: correct constants and layout, write exactly 32 bytes, defaults STOP and DISABLE, switch `PS3_BGM_STATUS_LEGACY=1` to restore the old answer. Test to run in the game: 60 s on the title with a mix capture, then the same with the legacy switch.

## What was wrong before this

- The lead's earlier leading suspect, SPU scheduling starving the sound job, was a real fault (patch 0030) but is not what silences the music: the voices already advance without it.
- The first music lane's "voice never advances" came from a probe that logged a return code, not the position.
- Three "causes" were listed by the music lanes (key-on, interpreted callbacks, gain or routing); the third was right, and its source was outside the sound code altogether.

## Lesson (third time in one day)

A firmware call that returns success with a plausible-looking value can change what the game does without any error anywhere: the network state (0013), the save-data load (0019), and now the background-music status. For every status-style call the game makes repeatedly, check the constants and the structure layout against a second source, and compare the bytes the native build returns with what the emulator returns.

## Patch 0032 (ready 18:54, not yet heard in the game)

`libs/system/cellSysutil.[ch]`: PLAY = 0, STOP = 1, ENABLE = 0, DISABLE = 1; the answer is exactly 32 bytes (player state always STOP, enable state following the enable and disable calls); the 8-byte second form added; null pointers and bad fade times return the documented error codes; `PS3_BGM_STATUS_LEGACY=1` restores the old answer. Test `tools\test_bgm_status.py` (guard bytes around the buffer): run by the lead on the lane's fresh clone, passes in both modes.

## The game's other every-frame questions (emulator logs of five reference runs, read by the lead)

| Call | Calls in a Training run | Native answer |
|---|---|---|
| `cellSysutilCheckCallback` | 15,064 | callback pump, working |
| `sceNpManagerGetChatRestrictionFlag` | 14,525 (own thread, once in a level) | **never called natively**: that thread or its trigger does not start (open) |
| `cellSysutilGetSystemParamInt` id `0x112` (enter button) | 11,373 | Cross, same as the reference |
| `cellSysutilGetBgmPlaybackStatus` | 6,617 | was "playing"; fixed by 0032 |
| `cellNetCtlGetInfo` (device) | 4,804 | matched to the reference in 0016 |
| `cellNetCtlGetState` | 455 | fixed in 0013 |

The game asks for only two other system settings, once each: language (`0x111`) and nickname (`0x113`, shown as the player's name; the toolkit's is the made-up "ps3recomp_user"). It never asks for the account flag, licence area, time zone or formats, so the toolkit's unsourced answers for those do not matter for this game.
