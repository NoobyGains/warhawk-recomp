import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from tools.game_control.map_view import load_grid, render, to_pixel


class MapViewTests(unittest.TestCase):
    def test_extent_elevation_and_orientation(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'grid.npz'
            meta = {'origin': [-10, 20], 'cell': 2, 'nx': 2, 'ny': 2,
                    'flags': {'span': 1, 'blocked': 2}}
            z = np.array([[[1, 2], [3, 4]], [[5, 6], [7, 8]]], dtype=np.float32)
            flags = np.array([[[1, 1], [0, 1]], [[1, 3], [0, 0]]], dtype=np.uint8)
            np.savez(p, meta=json.dumps(meta), z=z, flags=flags)
            surface, bounds = load_grid(p)
            self.assertEqual(bounds, (-10, -6, 20, 24))
            self.assertEqual(surface[0, 0], 5)
            self.assertEqual(surface[0, 1], 2)  # higher blocked span ignored
            self.assertTrue(np.isnan(surface[1, 0]))
            self.assertEqual(to_pixel(-10, 20, bounds, (0, 0, 100, 100)), (0, 100))
            self.assertEqual(to_pixel(-6, 24, bounds, (0, 0, 100, 100)), (100, 0))
            out = Path(tmp) / 'map.png'
            report = render(surface, bounds, {'vehicles': [{'x': -8, 'y': 22}, {'x': 0, 'y': 0}]},
                            {'segments': [[[-9, 21, 0], [1, 1, 0], [-7, 23, 0]]]}, out, 'fixture')
            self.assertEqual(report['placements']['vehicles'], 1)
            self.assertEqual(report['path_samples'], 2)
            with Image.open(out) as im:
                self.assertEqual(im.size, (1536, 1040))
            report = render(surface, bounds,
                            {'vehicles': [{'x': -8, 'y': 22, 'kind': 'aircraft'},
                                          {'x': -9, 'y': 21, 'kind': 'jeep'}]},
                            None, out, 'filtered', objects={'vehicles'}, vehicle_kinds={'aircraft'})
            self.assertEqual(report['placements']['vehicles'], 1)
            self.assertEqual(report['placements']['spawn_points'], 0)

    def test_bad_bounds_rejected(self):
        with self.assertRaises(ValueError):
            render(np.ones((1, 1)), (0, 0, 0, 1), {}, None, 'unused.png', 'bad')


if __name__ == '__main__':
    unittest.main()
