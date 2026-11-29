import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.game_control import world as world_module
from tools.game_control.world import World, load_local_world


class Grid:
    spans = ((0, 0, 0), (0, 0, 1), (1, 1, 1), (0, 1, 2))
    points = ((1, 1, 10), (3, 1, 10), (3, 3, 40), (5, 3, 12))
    comp = dict(zip(spans, (2, 2, 2, 3)))
    clear = dict(zip(spans, (3, 2, 1, 0)))

    def span_at(self, x, y, z):
        return next((s for s, p in zip(self.spans, self.points) if p == (x, y, z)), None)

    def centre(self, *span):
        return self.points[self.spans.index(span)]

    def is_open(self, span):
        return span in self.spans

    def waypoints(self, start, goal, **kwargs):
        self.options = kwargs
        if start != self.points[0] or goal != self.points[-1]:
            return None
        self.last_spans = self.spans
        self.last_clear = 0
        return self.points

    def is_ladder(self, a, b):
        return (a, b) == self.spans[1:3]

    def is_drop(self, a, b):
        return (a, b) == self.spans[2:4]


class StackedSurfaces:
    """Two horizontal squares from x/y 0 through 10, inside a synthetic map."""

    def first_hit(self, start, end):
        if start[2] == end[2]:
            return None
        candidates = []
        for index, height in enumerate((10, 30)):
            t = (height - start[2]) / (end[2] - start[2])
            point = [a + (b - a) * t for a, b in zip(start[:2], end[:2])]
            if 0 <= t <= 1 and all(0 <= v <= 10 for v in point):
                candidates.append((t, index))
        return min(candidates, default=None)


class WorldTests(unittest.TestCase):
    def test_no_data_queries_are_unknown(self):
        world = World('multi02')
        self.assertEqual((world.map_name, world.units, world.up_axis), ('Island Outpost', 'feet', 'z'))
        self.assertFalse(world.has_navigation)
        self.assertFalse(world.has_collision)
        self.assertIsNone(world.locate((0, 0, 0)))
        self.assertIsNone(world.route((0, 0, 0), (0, 0, 1)))
        self.assertIsNone(world.line_of_sight((0, 0, 0), (0, 0, 1)))
        self.assertIsNone(world.ground_height((0, 0, 0)))
        self.assertIsNone(world.altitude_agl((0, 0, 0)))

    def test_locate_exposes_geometry_and_component(self):
        grid = Grid()
        world = World('synthetic', nav_grid=grid)
        location = world.locate((3, 3, 40))
        self.assertEqual(location.map_id, 'synthetic')
        self.assertEqual(location.surface_position, (3, 3, 40))
        self.assertEqual((location.span, location.component_id, location.clearance_cells, location.walkable),
                         ((1, 1, 1), 2, 1, True))
        self.assertIsNone(world.locate((3, 3, 25)))
        self.assertIsNone(world.ground_height((3, 3, 40)), 'grid is not evidence of exact static surface')

    def test_route_exposes_walk_ladder_drop_and_options(self):
        grid = Grid()
        world = World('synthetic', nav_grid=grid)
        start, goal = grid.points[0], grid.points[-1]
        route = world.route(start, goal, min_clear=2, fallback=True, max_expand=600)
        self.assertEqual(route.waypoints, grid.points)
        self.assertEqual(tuple(leg.mode for leg in route.legs), ('walk', 'ladder', 'drop'))
        self.assertEqual((route.start_component, route.goal_component, route.clearance_cells), (2, 3, 0))
        self.assertEqual(grid.options, {'min_clear': 2, 'fallback': True, 'max_expand': 600})
        self.assertIsNone(world.route(goal, start))

    def test_ground_uses_first_surface_under_exact_position(self):
        world = World('synthetic', collision=StackedSurfaces())
        self.assertAlmostEqual(world.ground_height((2.1, 3.2, 25)), 10)
        self.assertAlmostEqual(world.altitude_agl((2.1, 3.2, 25)), 15)
        self.assertAlmostEqual(world.ground_height((2.1, 3.2, 41)), 30)
        self.assertAlmostEqual(world.ground_height((2.1, 3.2, 30)), 30)
        self.assertIsNone(world.ground_height((2.1, 3.2, 25), max_drop_ft=10))
        self.assertIsNone(world.ground_height((2.1, 3.2, 5)))
        self.assertIsNone(world.ground_height((10.1, 3.2, 41)))
        self.assertIsNone(world.altitude_agl((10.1, 3.2, 41)))

    def test_visibility_reports_obstruction_only_on_the_segment(self):
        world = World('synthetic', collision=StackedSurfaces())
        self.assertFalse(world.line_of_sight((5, 5, 5), (5, 5, 25)))
        self.assertTrue(world.line_of_sight((5, 5, 12), (5, 5, 25)))

    def test_invalid_coordinates_or_cast_length_rejected(self):
        world = World('synthetic')
        with self.assertRaises(ValueError):
            world.locate((0, math.inf, 0))
        with self.assertRaises(ValueError):
            world.ground_height((0, 0, 1), max_drop_ft=0)

    def test_local_loader_uses_only_requested_map_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            helpers = root / 'work/re/data-pass/ngp'
            helpers.mkdir(parents=True)
            (helpers / 'navgrid.py').write_text(
                'class NavGrid:\n'
                '    @classmethod\n'
                '    def load(cls, path):\n'
                '        assert path.name == "multi02_nav.npz"\n'
                '        return cls()\n', encoding='utf8')
            (root / 'multi02_nav.npz').touch()
            world = load_local_world('Island-Outpost', data_dir=root, source_root=root)
            self.assertEqual(world.map_id, 'multi02')
            self.assertTrue(world.has_navigation)
            self.assertFalse(world.has_collision)
            self.assertFalse(load_local_world('multi01', data_dir=root, source_root=root).has_navigation)
            self.assertFalse(load_local_world('multi02', data_dir=root, source_root=root,
                                              load_navigation=False).has_navigation)
            with self.assertRaises(ValueError):
                load_local_world('../multi02', data_dir=root, source_root=root)


class LocalCacheDiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.atlas = self.root / 'atlas'
        self.legacy = self.root / 'legacy'
        self.explicit = self.root / 'explicit'
        for path, class_name in (('work/re/data-pass/ngp/navgrid.py', 'NavGrid'),
                                 ('work/team/lead-20261128/harness/los.py', 'LineOfSight')):
            helper = self.root / path
            helper.parent.mkdir(parents=True)
            helper.write_text(
                f'class {class_name}:\n'
                '    @classmethod\n'
                '    def load(cls, path):\n'
                '        source = path.read_text(encoding="utf8")\n'
                '        if source == "invalid":\n'
                '            raise ValueError("invalid cache at " + str(path))\n'
                '        result = cls()\n'
                '        result.source = source\n'
                '        return result\n', encoding='utf8')
        defaults = patch.multiple(world_module, DEFAULT_NAVIGATION_ROOT=self.atlas, DEFAULT_NAV_DATA=self.legacy)
        defaults.start()
        self.addCleanup(defaults.stop)

    def write(self, root, filename, data):
        root.mkdir(parents=True, exist_ok=True)
        path = root / filename
        path.write_text(data, encoding='utf8')
        return path

    def load(self, **kwargs):
        return load_local_world('The Badlands', source_root=self.root, **kwargs)

    def test_atlas_wins_independently_for_each_backend(self):
        self.write(self.legacy, 'multi03_nav.npz', 'legacy grid')
        self.write(self.legacy, 'multi03_tris.npy', 'legacy triangles')
        self.write(self.atlas, 'multi03_nav.npz', 'atlas grid')
        world = self.load()
        self.assertEqual(world._grid.source, 'atlas grid')
        self.assertEqual(world._collision.source, 'legacy triangles')
        self.write(self.atlas, 'multi03_tris.npy', 'atlas triangles')
        world = self.load()
        self.assertEqual(world._grid.source, 'atlas grid')
        self.assertEqual(world._collision.source, 'atlas triangles')

    def test_absent_and_transitional_files_leave_backend_unavailable(self):
        world = self.load()
        self.assertFalse(world.has_navigation)
        self.assertFalse(world.has_collision)
        partial = self.write(self.atlas, 'multi03_nav.npz.part', 'staged grid')
        self.write(self.atlas, 'multi07_tris.npy', 'other map')
        # A directory with the final filename is not a cache file.
        (self.atlas / 'multi03_tris.npy').mkdir()
        world = self.load()
        self.assertIsNone(world.locate((0, 0, 0)))
        self.assertIsNone(world.ground_height((0, 0, 10)))
        self.write(self.legacy, 'multi03_nav.npz', 'legacy grid')
        self.write(self.legacy, 'multi03_tris.npy', 'legacy triangles')
        self.assertEqual(self.load()._grid.source, 'legacy grid')
        self.assertEqual(self.load()._collision.source, 'legacy triangles')
        partial.replace(self.atlas / 'multi03_nav.npz')
        self.assertEqual(self.load()._grid.source, 'staged grid')

    def test_explicit_directory_uses_only_its_files(self):
        self.write(self.atlas, 'multi03_nav.npz', 'atlas grid')
        self.write(self.legacy, 'multi03_tris.npy', 'legacy triangles')
        world = self.load(data_dir=self.explicit)
        self.assertFalse(world.has_navigation)
        self.assertFalse(world.has_collision)
        self.write(self.explicit, 'multi03_tris.npy', 'explicit triangles')
        world = self.load(data_dir=str(self.explicit))
        self.assertFalse(world.has_navigation)
        self.assertEqual(world._collision.source, 'explicit triangles')

    def test_invalid_preferred_file_is_visible_and_disabled_backend_is_skipped(self):
        invalid = self.write(self.atlas, 'multi03_nav.npz', 'invalid')
        self.write(self.legacy, 'multi03_nav.npz', 'legacy grid')
        self.write(self.legacy, 'multi03_tris.npy', 'legacy triangles')
        with self.assertRaises(ValueError) as error:
            self.load()
        self.assertIn(str(invalid), str(error.exception))
        world = self.load(load_navigation=False)
        self.assertFalse(world.has_navigation)
        self.assertTrue(world.has_collision)
        self.assertFalse(self.load(load_navigation=False, load_collision=False).has_collision)

    def test_expansion_aliases_resolve_before_any_files_are_installed(self):
        for alias, key, name in (('Omega', 'multi06', 'Omega Factory'),
                                 (13, 'multi08', 'Vaporfield Glacier'),
                                 ('Operation: Fallen Star', 'multi09', 'Tau Crater')):
            with self.subTest(alias=alias):
                world = load_local_world(alias, source_root=self.root)
                self.assertEqual((world.map_id, world.map_name), (key, name))
                self.assertFalse(world.has_navigation)
                self.assertFalse(world.has_collision)
        self.write(self.atlas, 'multi06_tris.npy', 'recovered Omega triangles')
        world = load_local_world('Omega Factory', source_root=self.root)
        self.assertTrue(world.has_collision)
        self.assertFalse(world.has_navigation)


if __name__ == '__main__':
    unittest.main()
