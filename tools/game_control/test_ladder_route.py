from dataclasses import replace
import math
from types import SimpleNamespace
import unittest

from .boarding_route import WalkingActor
from .ladder_route import LadderClimb, LadderSite


class LadderRouteTests(unittest.TestCase):
    world = SimpleNamespace(map_id='test')
    site = LadderSite('test', (0, 0, 100), (0, -4.5, 130))

    def actor(self, sample=0, *, x=0, y=0, z=100, life=(0x10000, 1, 2, 0, 1)):
        return WalkingActor(10+sample, 1000+500*sample, 1, life, 'test', (x, y, z), -math.pi)

    def test_needs_staged_actor_and_exact_square_edge(self):
        policy = LadderClimb(self.site)
        self.assertEqual(policy.step(self.world, self.actor(x=50)).action, 'approach_required')
        result = policy.step(self.world, self.actor(1))
        self.assertEqual((result.action, result.command.line()), ('attach', '0x8000 8 128 128 128 128'))
        self.assertEqual(policy.step(self.world, self.actor(1), admitted=True).action, 'wait_fresh')
        self.assertEqual(policy.step(self.world, self.actor(2)).action, 'wait_admission')
        self.assertEqual(policy.step(self.world, self.actor(2), admitted=True).action, 'wait_attach')

    def test_observed_axis_progress_and_native_exit_are_distinct(self):
        for known in (True, None):
            with self.subTest(known=known):
                policy = LadderClimb(self.site)
                policy.step(self.world, self.actor())
                for sample, z in enumerate((100, 102, 107, 113, 119, 125, 128), 2):
                    result = policy.step(self.world, self.actor(sample, z=z), admitted=True, ladder_active=known)
                    self.assertEqual((result.action, result.command.sticks), ('climb', (128, 0, 128, 128)))
                result = policy.step(self.world, self.actor(9, y=-4.5, z=130), admitted=True,
                                     ladder_active=False if known else None)
                self.assertEqual((result.action, result.evidence),
                                 ('landed', 'native_ladder_exit' if known else 'axis_traversal'))
                self.assertIsNone(result.command)

    def test_flat_probe_and_sideways_rise_fail_closed(self):
        for x, z in ((0, 100), (3, 102)):
            policy = LadderClimb(self.site)
            policy.step(self.world, self.actor())
            policy.step(self.world, self.actor(2), admitted=True)
            result = policy.step(self.world, self.actor(3, x=x, z=z), admitted=True)
            self.assertEqual((result.action, result.command), ('stopped', None))

    def test_passive_rise_during_attach_does_not_confirm_forward_probe(self):
        for semantic in (True, None):
            policy = LadderClimb(self.site)
            policy.step(self.world, self.actor())
            self.assertEqual(policy.step(self.world, self.actor(2, z=102), admitted=True,
                                         ladder_active=semantic).action, 'climb')
            stopped = policy.step(self.world, self.actor(3, z=102), admitted=True, ladder_active=semantic)
            self.assertEqual((stopped.action, stopped.command), ('stopped', None))
            self.assertIn('probe showed no axial rise', stopped.evidence)

    def test_missing_native_state_before_landing_downgrades_exit(self):
        policy = LadderClimb(self.site)
        policy.step(self.world, self.actor())
        for sample, z in enumerate((100, 102, 107, 113, 119, 125, 128), 2):
            result = policy.step(self.world, self.actor(sample, z=z), admitted=True,
                                 ladder_active=True if sample == 2 else None)
            self.assertEqual(result.action, 'climb')
        result = policy.step(self.world, self.actor(9, y=-4.5, z=130), admitted=True, ladder_active=False)
        self.assertEqual((result.action, result.evidence), ('landed', 'axis_traversal'))

    def test_landing_requires_shaft_samples_and_same_identity(self):
        for candidate in (self.actor(1, y=-4.5, z=130), self.actor(1, life=(0x10000, 1, 2, 0, 2)),
                          replace(self.actor(1), map_id='wrong')):
            policy = LadderClimb(self.site)
            policy.step(self.world, self.actor())
            self.assertEqual(policy.step(self.world, candidate, admitted=True).action, 'stopped')
