# Regenerate the 01.50 SPU v2 package

`regenerate_spu.py` rebuilds the 30 raw SPU images in the validated Warhawk
BCES00008 update 01.50 ELF. The JSON alongside it contains image offsets,
SHA-256 digests, function boundaries, and registration metadata. It contains
no generated C or raw game code. The script reads a user-supplied decrypted
ELF and writes the generated sources only to `--out`.

```powershell
python -B tools/regenerate_spu.py `
  --elf <path-to-decrypted-01.50-EBOOT.elf> `
  --toolkit <path-to-matching-ps3recomp-checkout> `
  --out <new-output-directory>
```

The tool checks the whole ELF SHA-256, every raw image hash, and hashes of the
five toolkit Python files that generated v2. It rejects a nonempty output
directory. It then lifts the 30 images with the published 8,716 function
ranges, builds the 28 verified job registrations and policy registration,
and verifies all 64 output files by SHA-256. Use `--compare <existing-spu-tree>`
to require byte identity with another package. A toolkit mismatch means the
new lifter must be audited and the manifest intentionally revised; the tool
does not silently accept a different generator.

For this checkout, the built candidate uses `PORT_ENABLE_SPU=ON`, an empty
`PORT_SPU_INPUTS`, and `SPU_DIR=work/port-0150/spu`. The generated output has
the same layout and can be supplied as `SPU_DIR` when configuring a build.
Keep both the ELF and generated output outside a distributable source tree.

This title stores raw SPURS job modules in its PPU ELF, rather than embedded
SPU ELFs. The upstream [SPU lifter documentation](https://github.com/sp00nznet/ps3recomp/blob/master/docs/SPU_LIFTER.md)
describes per-image C generation, and the [porting guide](https://github.com/sp00nznet/ps3recomp/blob/master/docs/GAME_PORTING_GUIDE.md)
documents lifting raw job modules and registering workloads by image
fingerprint. The pinned function ranges here preserve the local v2 coverage
audit, including its indirect-entry splits.
