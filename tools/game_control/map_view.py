"""Offline plots of private navigation grids and decoded placements.

Example: python -B -m tools.game_control.map_view --grid D:/.../multi02_nav.npz
  --placements D:/.../multi02/dm4.json --path D:/.../path.json --output D:/.../map.png

The optional path is JSON: {"label": "...", "segments": [[[x,y,z], ...], ...]}.
Each segment is independent; do not join across respawns or uncertain samples.
Plots the highest open navigation span, not terrain imagery or a flight map.
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def load_grid(path):
    with np.load(path, allow_pickle=False) as data:
        meta = json.loads(str(data['meta']))
        flags, z = data['flags'], data['z']
    ny, nx = int(meta['ny']), int(meta['nx'])
    if flags.shape != z.shape or flags.ndim != 3 or flags.shape[1:] != (ny, nx):
        raise ValueError('invalid grid array dimensions')
    x0, y0 = map(float, meta['origin'])
    cell = float(meta['cell'])
    if not all(map(math.isfinite, (x0, y0, cell))) or cell <= 0:
        raise ValueError('invalid grid origin or cell size')
    mask = meta['flags']
    surface = np.full((ny, nx), np.nan, dtype=np.float32)
    # Highest open span is deliberate: other floors can be hidden.
    for layer in range(z.shape[0]):
        ok = ((flags[layer] & mask['span']) != 0) & ((flags[layer] & mask['blocked']) == 0) & np.isfinite(z[layer])
        surface[ok] = np.fmax(surface[ok], z[layer][ok])
    return surface, (x0, x0 + nx*cell, y0, y0 + ny*cell)


def to_pixel(x, y, bounds, rect):
    xmin, xmax, ymin, ymax = bounds
    left, top, right, bottom = rect
    return (left + (x-xmin)/(xmax-xmin)*(right-left), bottom - (y-ymin)/(ymax-ymin)*(bottom-top))


def _font(size):
    try:
        return ImageFont.truetype('arial.ttf', size)
    except OSError:
        return ImageFont.load_default()


def render(surface, bounds, placements, path, output, title, *, objects=None, vehicle_kinds=None):
    if surface.ndim != 2 or not np.isfinite(surface).any():
        raise ValueError('grid has no open finite navigation spans')
    xmin, xmax, ymin, ymax = bounds
    if not all(map(math.isfinite, bounds)) or xmax <= xmin or ymax <= ymin:
        raise ValueError('invalid plot bounds')
    # Preserve scale and leave room for title, axes and a right-hand legend.
    scale = min(1040/(xmax-xmin), 800/(ymax-ymin))
    width, height = round((xmax-xmin)*scale), round((ymax-ymin)*scale)
    rect = (100, 105, 100+width, 105+height)
    canvas = Image.new('RGB', (1536, 1040), '#f5f5f1')
    draw = ImageDraw.Draw(canvas)
    valid = np.isfinite(surface)
    low, high = float(np.nanmin(surface)), float(np.nanmax(surface))
    normalized = np.zeros_like(surface)
    normalized[valid] = (surface[valid] - low) / max(high-low, 1e-9)
    # Simple continuous blue-to-sand elevation ramp. Blank cells remain dark.
    rgb = np.full((*surface.shape, 3), (21, 33, 43), dtype=np.uint8)
    for c, (a, b) in enumerate(((49, 234), (112, 210), (133, 145))):
        channel = rgb[:, :, c]
        channel[valid] = (a + normalized[valid]*(b-a)).astype(np.uint8)
    raster = Image.fromarray(rgb).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    canvas.paste(raster.resize((width, height), Image.Resampling.NEAREST), rect[:2])
    draw.rectangle(rect, outline='#26343c', width=2)
    draw.text((100, 25), title, fill='#172a38', font=_font(28))
    draw.text((100, 62), 'Highest open infantry navigation span; blank = no open span, not water or surveyed terrain', fill='#52616a', font=_font(15))
    for i in range(6):
        x = xmin+(xmax-xmin)*i/5
        y = ymin+(ymax-ymin)*i/5
        px, _ = to_pixel(x, ymin, bounds, rect)
        _, py = to_pixel(xmin, y, bounds, rect)
        draw.line((px, rect[3], px, rect[3]+6), fill='#26343c', width=2)
        draw.text((px-25, rect[3]+10), f'{x:.0f}', fill='#26343c', font=_font(13))
        draw.line((rect[0]-6, py, rect[0], py), fill='#26343c', width=2)
        draw.text((15, py-8), f'{y:.0f}', fill='#26343c', font=_font(13))
    draw.text((rect[0]+width//2-45, rect[3]+37), 'World X (feet)', fill='#26343c', font=_font(16))
    draw.text((10, rect[1]-25), 'World Y (feet)', fill='#26343c', font=_font(16))
    styles = {'spawn_points': ('#f8fafb', 2), 'vehicles': ('#ffcf64', 3), 'territories': ('#ff7591', 5)}
    objects = set(styles) if objects is None else set(objects)
    unknown = objects - set(styles)
    if unknown:
        raise ValueError(f'unknown placement categories: {sorted(unknown)}')
    vehicle_kinds = None if vehicle_kinds is None else set(vehicle_kinds)
    counts = {}
    for kind, (color, radius) in styles.items():
        counts[kind] = 0
        if kind not in objects:
            continue
        for p in placements.get(kind, []):
            if kind == 'vehicles' and vehicle_kinds is not None and p.get('kind') not in vehicle_kinds:
                continue
            try:
                x, y = float(p['x']), float(p['y'])
            except (KeyError, TypeError, ValueError):
                continue
            if not (xmin <= x <= xmax and ymin <= y <= ymax):
                continue
            px, py = to_pixel(x, y, bounds, rect)
            draw.ellipse((px-radius, py-radius, px+radius, py+radius), fill=color, outline='#19252c')
            counts[kind] += 1
    points = 0
    if path:
        for segment in path.get('segments', []):
            last = None
            for item in segment:
                if len(item) < 2 or not all(math.isfinite(float(v)) for v in item[:2]):
                    raise ValueError('invalid path coordinate')
                x, y = map(float, item[:2])
                # Do not clamp points or connect across out-of-bounds gaps.
                if not (xmin <= x <= xmax and ymin <= y <= ymax):
                    last = None
                    continue
                point = to_pixel(x, y, bounds, rect)
                if last is not None:
                    draw.line((*last, *point), fill='#ff4ced', width=4)
                last = point
                points += 1
                draw.ellipse((point[0]-2, point[1]-2, point[0]+2, point[1]+2), fill='#fff3ff')
    lx = 1180
    draw.text((lx, 110), 'MAP KEY', fill='#172a38', font=_font(23))
    keys = [(label, col) for kind, label, col in (
        ('spawn_points', 'Spawn point', '#b4b8b9'),
        ('vehicles', 'Vehicle placement', '#dda83a'),
        ('territories', 'Territory marker', '#ff7591')) if kind in objects]
    if path:
        keys.append(('Observed path', '#db21c7'))
    for i, (label, col) in enumerate(keys):
        yy = 160 + i*39
        draw.ellipse((lx, yy, lx+14, yy+14), fill=col)
        draw.text((lx+25, yy-2), label, fill='#26343c', font=_font(16))
    draw.text((lx, 355), 'Floor elevation (feet)', fill='#26343c', font=_font(16))
    for i in range(220):
        t = i / 219
        col = tuple(round(a+t*(b-a)) for a, b in ((49,234),(112,210),(133,145)))
        draw.line((lx+i, 385, lx+i, 398), fill=col)
    draw.text((lx, 405), f'{low:.0f}', fill='#26343c', font=_font(14))
    draw.text((lx+185, 405), f'{high:.0f}', fill='#26343c', font=_font(14))
    draw.text((lx, 460), f"Placements in extent\n{counts['spawn_points']} spawns\n{counts['vehicles']} vehicles\n{counts['territories']} territories", fill='#26343c', font=_font(16), spacing=7)
    if path:
        draw.text((lx, 610), f"{path.get('label', 'Path')}\n{points} plotted samples\nGaps are not connected", fill='#26343c', font=_font(16), spacing=7)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output)
    return {'bounds': bounds, 'z_range': (low, high), 'placements': counts, 'path_samples': points, 'rect': rect}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--grid', required=True, type=Path)
    p.add_argument('--placements', type=Path)
    p.add_argument('--path', type=Path)
    p.add_argument('--objects', nargs='*', choices=('spawn_points', 'vehicles', 'territories'),
                   help='Placement categories to display; default all, pass with no values for none')
    p.add_argument('--vehicle-kinds', nargs='+', help='Optional exact vehicle kind filter, e.g. aircraft tank')
    p.add_argument('--title', default='Offline world navigation map')
    p.add_argument('--output', required=True, type=Path)
    a = p.parse_args(argv)
    surface, bounds = load_grid(a.grid)
    placement = json.loads(a.placements.read_text(encoding='utf-8')) if a.placements else {}
    path = json.loads(a.path.read_text(encoding='utf-8')) if a.path else None
    print(json.dumps(render(surface, bounds, placement, path, a.output, a.title,
                            objects=a.objects, vehicle_kinds=a.vehicle_kinds)))


if __name__ == '__main__':
    main()
