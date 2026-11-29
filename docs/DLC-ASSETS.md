# Original DLC asset verification

The original Omega Dawn and Broken Mirror archives (`booster01.psarc` and `booster02.psarc`) contain eight distinct `.vram` files totaling **245,762,746 bytes**. Full local rebuilds reproduced all eight files from typed JSON and declared padding, with zero unresolved bytes or opaque fallback. A separate audit reopened the archives and independently reproduced the hashes and byte counts.

| VRAM coverage | Bytes |
| --- | ---: |
| Typed fields and payloads | 242,896,427 |
| Verified padding | 2,866,319 |
| Unresolved or opaque | 0 |
| **Total** | **245,762,746** |

The earlier VRAM census left 1,296 bytes unresolved in three files. Each contains a 64×64 DXT1 cubemap with seven mips per face. Each mip chain occupies 2,744 bytes and the next face starts at a 2,816-byte stride. The last face contributes 360 typed bytes beyond the former contiguous estimate. A following relocated resource establishes the outer boundary and verifies 72 zero alignment bytes per file. The face-stride rule agrees with the emulator's RSX texture layout. [RPCS3 texture layout source](https://github.com/RPCS3/rpcs3/blob/master/rpcs3/Emu/RSX/Common/TextureUtils.cpp#L637-L649)

| DLC file | Texture relocation field in NGP | Last face tail in VRAM | Alignment before next resource |
| --- | ---: | --- | --- |
| Omega Factory (`multi06.vram`) | `0xEC7AFC` | `[0x6682E50, 0x6682FB8)` | `[0x6682FB8, 0x6683000)` |
| Armored transport (`aapc.vram`) | `0x12AC2C` | `[0x2B45D0, 0x2B4738)` | `[0x2B4738, 0x2B4780)` |
| Vaporfield Glacier (`multi08.vram`) | `0x15C93AC` | `[0x60F5CD0, 0x60F5E38)` | `[0x60F5E38, 0x60F5E80)` |

## Reproduce the archive and cubemap checks

Run the checker with Python 3.11 or newer and your local originals. The command emits JSON containing source hashes, all eight NGP/PTR/VRAM companion identities, the native texture offsets, and exact round-trip results for the five detected cubemaps. The two single-mip cubemaps have no disputed tail. [Checker](../tools/check_dlc_vram.py)

```powershell
python -B -I tools/check_dlc_vram.py --booster01 ./booster01.psarc --booster02 ./booster02.psarc
```

Use `--against <receipt.json>` to verify the original archive and companion hashes against a locally generated whole-file receipt with strict rebuild results. The checker itself rebuilds the cubemap payloads. The full-file rebuild attestation also covers such regions as regular textures, geometry streams, and shader programs. The JSON output contains metadata only. Synthetic tests run independently of the original archives.

```powershell
python -B -m unittest tools.test_check_dlc_vram -v
```

## Separate DLC denominator

The full DLC audit covers **478,980,913 unique bytes** across both original archives. **368,252,942 bytes** meet the typed JSON rebuild gate, or **76.88%**. The remaining **110,727,971 bytes** are the eight NGP members that have yet to meet the whole-file gate. The equality of some DLC and base assets accounts for 33,557,632 bytes of overlap by SHA-256. Base-install accounting is recorded separately.

## NGP lighting and spherical harmonics

The eight DLC NGP rebuilds recovered **15,380 previously unresolved bytes**. The lighting property stream provided 1,621 typed bytes and 79 alignment bytes. The 95 spherical-harmonic constant slots provided 13,680 typed bytes. All eight NGPs rebuilt byte for byte while preserving the remaining 230,373 unresolved bytes. The DLC and base whole-file strict totals are unchanged.

The local reader accepts a lighting-record offset or a scene-object offset to inspect a bounded lighting stream or terminal spherical-harmonic slot. It passed six synthetic controls and was replayed on two actual lighting records and all 95 DLC slots. [Lighting and spherical-harmonic reader](../tools/read_ngp_lighting.py)

## Collection object and layout evidence

The original `data00p`, `booster01p`, and `booster02p` archives contain **47 Collection layout scripts across seven maps**. Each script rebuilt byte for byte. The scripts contain **180 direct energy-core placement calls** and **94 direct reactor placement calls**, one per team in each layout. Two layouts contain reactor calls and no direct core call. Their source of core placements remains unverified.

The original 01.50 executable links those calls to four model roots for the cores and reactors and their auxiliary scenes. The archive audit checked 59 indexed draw records against the original NGP, PTR, and VRAM companions. The evidence establishes the authored placement inputs and model selection. Live spawning, rendering, collection, and scoring require in-game observation.

The 47-script census covers Collection in the source archives. The installed round-results checklist covers **147 map, mode, and layout combinations** and requires observed round outcomes. Installed map coverage and overall progress use their own evidence. [Round-results checklist](SIDE-TRACKS.md#navigation)
