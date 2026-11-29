import math
import unittest

from tools.game_control.spatial import StaticPatch, project_ladder_end, project_spawn
from tools.game_control.world import World


def floor(x0, x1, z=0):
    a, b, c, d = (x0, -5, z), (x1, -5, z), (x1, 10, z), (x0, 10, z)
    return [(a, b, c), (a, c, d)]


def wall(x):
    return [((x, -3, 0), (x, 4, 0), (x, 4, 8)), ((x, -3, 0), (x, 4, 8), (x, -3, 8))]


class Grid:
    cell = 2
    F_WATER = 4

    def __init__(self, cells):
        self.cells = cells

    def cell_of(self, x, y):
        return math.floor(y / 2), math.floor(x / 2)

    def spans(self, j, i):
        return self.cells.get((j, i), ())

    def centre(self, k, j, i):
        return (i * 2 + 1, j * 2 + 1, next(z for s, z, _ in self.cells[(j, i)] if s == k))

    def span_at(self, x, y, z):
        j, i = self.cell_of(x, y)
        spans = [(h, k) for k, h, _ in self.spans(j, i) if z - 12 <= h <= z + 3]
        return (max(spans)[1], j, i) if spans else None

    def is_open(self, span):
        k, j, i = span
        return any(s == k and not f & 2 for s, _, f in self.spans(j, i))


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.neighbor = Grid({(0, 1): [(0, 0, 1)]})

    def test_continuous_floor_through_two_triangles_recovers_missing_cell(self):
        patch = StaticPatch(floor(-2, 8))
        result = project_spawn(self.neighbor, patch, (1, 1, 0))
        self.assertEqual(result.status, 'verified_local_attachment')
        self.assertEqual((result.surface, result.waypoint, result.span), ((1, 1, 0), (3, 1, 0), (0, 0, 1)))
        self.assertEqual(project_spawn(self.neighbor, patch, (3, 1, 0)).status, 'native_grid_snap')

    def test_gap_between_plausible_endpoints_blocks_attachment(self):
        patch = StaticPatch(floor(-2, 1.25) + floor(1.75, 8))
        result = project_spawn(self.neighbor, patch, (1, 1, 0))
        self.assertEqual(result.status, 'surface_without_verified_attachment')
        self.assertIsNone(result.span)

    def test_wall_in_corridor_or_source_blocks_attachment(self):
        patch = StaticPatch(floor(-2, 8) + wall(2.2))
        self.assertEqual(project_spawn(self.neighbor, patch, (1, 1, 0)).status,
                         'surface_without_verified_attachment')
        patch = StaticPatch(floor(-2, 8) + wall(1))
        self.assertEqual(project_spawn(self.neighbor, patch, (1, 1, 0)).status, 'source_body_intersection')

    def test_water_span_and_shelf_cannot_replace_same_floor(self):
        patch = StaticPatch(floor(-2, 8) + floor(2, 8, 10))
        grid = Grid({(0, 1): [(0, 0, 5), (1, 10, 1)]})
        self.assertIsNone(project_spawn(grid, patch, (1, 1, 0)).span)
        self.assertEqual(project_spawn(grid, patch, (1, 1, 20)).status, 'no_support_in_spawn_window')

    def test_body_outside_aabb_does_not_occlude_inside_segment(self):
        # A triangle whose AABB overlaps the corridor but slopes away in Y.
        triangle = ((2.5, 5, 1), (2.5, 0, 20), (2.5, 5, 9))
        patch = StaticPatch(floor(-2, 8) + [triangle])
        self.assertTrue(patch.clear_ground_connection((1, 1, 0), (3, 1, 0)))

    def test_ladder_uses_rotated_authored_endpoint_footprint(self):
        matrix = ((0, 1, 0), (-1, 0, 0), (0, 0, 1), (5, 5, 10))
        grid = Grid({(2, 3): [(0, 0, 1)]})
        result = project_ladder_end(grid, StaticPatch(floor(5, 10)), matrix,
                                    ((-.5, .5), (-2, -1), (-11, 1)), top=False)
        self.assertEqual(result.status, 'verified_local_attachment')
        self.assertGreater(result.surface[0], 6)
        self.assertEqual(result.waypoint, (7, 5, 0))
        self.assertEqual(project_ladder_end(grid, StaticPatch([]), matrix, None, top=True).status,
                         'missing_landing_volume')

    def test_world_exposes_native_and_unavailable_cases_without_loading_geometry(self):
        world = World('multi02', nav_grid=self.neighbor, collision=object())
        self.assertEqual(world.project_spawn((3, 1, 0)).status, 'native_grid_snap')
        self.assertEqual(world.project_spawn((1, 1, 0)).status, 'collision_geometry_unavailable')
        self.assertEqual(World('multi02').project_spawn((1, 1, 0)).status, 'navigation_unavailable')


if __name__ == '__main__':
    unittest.main()
