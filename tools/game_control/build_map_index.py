"""Build private Warhawk map indexes from your locally extracted NGP files.

Only the selected `<map>_tris.npy` and `<map>_nav.npz` sidecars are published
to the explicit output directory. Run outside measurement windows. At 2 ft,
dense full-map grids can require tens of GiB. Check the decoder's resource
cost first, use `--collision-only` for exact collision without a raster grid,
or choose a larger `--cell` for exploratory routing with lower resolution.
"""

import argparse
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from tools.game_control.maps import MAPS


MAP_IDS = tuple(definition.map_id for definition in MAPS)


_DECODE = '''
import sys

helper, ngp, out, map_id, cell, *bounds = sys.argv[1:]
sys.path.insert(0, helper)
import collision_grid as grid

if cell == 'collision':
    import numpy as np
    from pathlib import Path

    _, triangles = grid.hero_triangles(ngp, grid.HERO['query_mask'])
    np.save(Path(out) / (map_id + '_tris.npy'), triangles.astype(np.float32), allow_pickle=False)
    print(map_id, len(triangles), 'static hero collision triangles', flush=True)
else:
    grid.pictures = lambda *args: None  # index build does not need raster previews
    options = {'bbox': tuple(map(float, bounds))} if bounds else {}
    grid.build(ngp, out, cs=float(cell), name=map_id, **options)
'''


def build_map(map_id, ngp_root, output, decoder, *, cell=2.0, collision_only=False, bbox=None):
    """Run one local decoder, staging completed outputs on the output volume."""
    if map_id not in MAP_IDS:
        raise ValueError(f'unknown supported map {map_id!r}')
    if not math.isfinite(cell) or cell <= 0:
        raise ValueError('cell size must be finite and positive')
    if bbox is not None:
        x0, y0, x1, y1 = bbox
        if collision_only or not all(math.isfinite(n) for n in bbox) or x0 >= x1 or y0 >= y1:
            raise ValueError('bbox requires a grid build and finite, ordered x/y bounds')
    source = ngp_root / map_id / f'{map_id}.ngp'
    if not decoder.is_file() or not source.is_file():
        raise FileNotFoundError(f'local decoder or extracted NGP missing: {decoder}, {source}')
    output.mkdir(parents=True, exist_ok=True)
    names = [f'{map_id}_tris.npy']
    if not collision_only:
        names.append(f'{map_id}_nav.npz')

    env = os.environ.copy()
    env.update(OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1',
               NUMEXPR_NUM_THREADS='1', BLIS_NUM_THREADS='1')
    priority = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
    with tempfile.TemporaryDirectory(prefix=f'.{map_id}-', dir=output) as staging:
        command = [sys.executable, '-B', '-c', _DECODE, str(decoder.parent.resolve()), str(source.resolve()),
                   staging, map_id, 'collision' if collision_only else str(cell)]
        if bbox is not None:
            command.extend(map(str, bbox))
        subprocess.run(command, check=True, env=env, creationflags=priority)
        files = [Path(staging) / name for name in names]
        for path in files:
            if not path.is_file() or path.stat().st_size == 0:
                raise RuntimeError(f'decoder did not produce {path.name}')
        for path in files:
            path.replace(output / path.name)
    return tuple(output / name for name in names)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ngp-root', required=True, type=Path,
                        help='private extracted directory with <map>/<map>.ngp')
    parser.add_argument('--out-dir', required=True, type=Path, help='private sidecar directory')
    parser.add_argument('--source-root', type=Path, default=Path(__file__).resolve().parents[2],
                        help='checkout containing the local NGP decoder')
    parser.add_argument('--map', required=True, action='append', choices=MAP_IDS,
                        help='local map ID, can be repeated for serial work at the same resolution')
    parser.add_argument('--cell', type=float, default=2.0, help='routing grid cell size in world feet')
    parser.add_argument('--collision-only', action='store_true')
    parser.add_argument('--bbox', type=float, nargs=4, metavar=('X0', 'Y0', 'X1', 'Y1'),
                        help='bounded detail grid and its collision subset; give it a separate output directory')
    args = parser.parse_args(argv)
    decoder = args.source_root / 'work/re/data-pass/ngp/collision_grid.py'
    try:
        for map_id in dict.fromkeys(args.map):
            files = build_map(map_id, args.ngp_root, args.out_dir, decoder,
                              cell=args.cell, collision_only=args.collision_only, bbox=args.bbox)
            print(f'{map_id}: {", ".join(map(str, files))}', flush=True)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
