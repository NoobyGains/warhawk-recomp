import unittest

from .frame_pacing import analyze, parse


def simulated(rate, *, capped=None, seconds=41, log_every=10, include_pacer=True, long_frame=False,
              pacer_at=None, copies=1):
    lines = []
    if capped:
        lines.append(f"[fps0140] PORT_FPS_LIMIT={capped}: host limiter at {capped} fps ({1000 / capped:.3f} ms)")
    period = 1000 / rate
    pacer_frames = {second * rate + 1 for second in (pacer_at if pacer_at is not None else range(5, seconds + 1, 5))}
    for ordinal in range(1, seconds * rate + 2):
        if capped and include_pacer and ordinal in pacer_frames:
            worst = 65.0 if long_frame else period
            row = (f"[fps0140] 5.0 s: {rate * 5} frames, {rate:.2f} fps, frame ms mean {period:.3f} "
                   f"p1 {period:.3f} p50 {period:.3f} p99 {period:.3f} worst {worst:.3f}; "
                   "limiter wait 4.000 ms/frame, work 12.667 ms/frame (host limiter)")
            lines.extend([row] * copies)
        if (ordinal - 1) % log_every == 0 or ordinal == seconds * rate + 1:
            lines.append(f"[flip] {ordinal} at {round((ordinal - 1) * period)} ms")
    return parse(lines)


class FramePacingTests(unittest.TestCase):
    def test_low_cap_does_not_require_contiguous_flip_logging(self):
        result = analyze(simulated(16, capped=16), (0, 40), phase="menu", expected_cap=16)
        self.assertEqual(result["numeric_cap_result"], "verified_numeric_cap")
        self.assertAlmostEqual(result["guest_fps"], 16)
        self.assertEqual(result["max_flip_ordinal_gap"], 10)
        self.assertIsNone(result["guest_interval_p99_ms"])

    def test_sixty_requires_gameplay_and_frame_time_detail(self):
        trace = simulated(60, capped=60)
        menu = analyze(trace, (0, 40), phase="menu", expected_cap=60)
        self.assertEqual(menu["numeric_cap_result"], "verified_numeric_cap")
        self.assertEqual(menu["numeric_gameplay_60_result"], "outside_gameplay_scope")
        game = analyze(trace, (0, 40), phase="training")
        self.assertEqual(game["numeric_gameplay_60_result"], "verified_numeric_60_fps")
        sparse = analyze(simulated(60, include_pacer=False), (0, 40), phase="training")
        self.assertEqual(sparse["numeric_gameplay_60_result"], "insufficient_frame_detail")

    def test_sustained_sixty_rejects_short_dips_detail_and_hitches(self):
        below = analyze(simulated(55, capped=60), (0, 40), phase="match", expected_cap=60)
        self.assertEqual(below["numeric_cap_result"], "outside_target_band")
        self.assertEqual(below["numeric_gameplay_60_result"], "below_required_cadence")
        hitch = analyze(simulated(60, capped=60, long_frame=True), (0, 40), phase="match")
        self.assertEqual(hitch["numeric_gameplay_60_result"], "outside_frame_time_limits")
        short = analyze(simulated(60, log_every=1), (5, 30), phase="match")
        self.assertEqual(short["numeric_gameplay_60_result"], "insufficient_steady_duration")

    def test_only_enclosed_pacing_buckets_are_counted(self):
        result = analyze(simulated(60, capped=60), (10.2, 26), phase="training", expected_cap=60)
        self.assertEqual(len(result["pacer_windows"]), 2)
        self.assertEqual(result["numeric_cap_result"], "verified_numeric_cap")

    def test_contiguous_guest_timestamps_can_supply_frame_time_detail(self):
        result = analyze(simulated(60, log_every=1), (0, 40), phase="match")
        self.assertEqual(result["guest_interval_p99_ms"], 17)
        self.assertEqual(result["numeric_gameplay_60_result"], "verified_numeric_60_fps")

    def test_average_and_pacer_do_not_replace_subsecond_flip_resolution(self):
        trace = simulated(60, capped=60, log_every=60)
        result = analyze(trace, (0, 40), phase="training")
        self.assertAlmostEqual(result["guest_fps"], 60)
        self.assertEqual(result["max_flip_timestamp_gap_ms"], 1000)
        self.assertEqual(result["numeric_gameplay_60_result"], "insufficient_flip_resolution")

    def test_duplicate_pacer_bucket_does_not_count_as_additional_evidence(self):
        result = analyze(simulated(60, capped=60, pacer_at=[10], copies=8), (0, 40),
                         phase="training", expected_cap=60)
        self.assertLess(result["pacer_sample_fraction_lower_bound"], 0.125)
        self.assertEqual(result["pacer_disjoint_windows"], 1)
        self.assertEqual(result["numeric_cap_result"], "insufficient_evidence")
        self.assertEqual(result["numeric_gameplay_60_result"], "insufficient_frame_detail")

    def test_overlapping_pacer_buckets_only_count_their_union(self):
        result = analyze(simulated(60, capped=60, pacer_at=range(10, 18)), (0, 40),
                         phase="training", expected_cap=60)
        self.assertGreater(result["pacer_sample_fraction_lower_bound"], 0.25)
        self.assertLess(result["pacer_sample_fraction_lower_bound"], 0.30)
        self.assertEqual(result["pacer_disjoint_windows"], 2)
        self.assertEqual(result["numeric_cap_result"], "verified_numeric_cap")
        self.assertEqual(result["numeric_gameplay_60_result"], "insufficient_frame_detail")

        result = analyze(simulated(60, capped=60, pacer_at=range(10, 14)), (0, 40),
                         phase="training", expected_cap=60)
        self.assertEqual(result["pacer_disjoint_windows"], 1)
        self.assertEqual(result["numeric_cap_result"], "insufficient_evidence")

    def test_malformed_or_incomplete_flip_trace_rejected(self):
        with self.assertRaisesRegex(ValueError, "unordered"):
            parse(["[flip] 1 at 2 ms", "[flip] 2 at 1 ms"])
        with self.assertRaisesRegex(ValueError, "complete requested window"):
            analyze(simulated(60, seconds=40), (25, 45), phase="training")

    def test_pacer_summary_requires_nonnegative_ordered_frame_times(self):
        for mean, p1, p50, p99, worst, wait, work in (
            (17, -1, -1, -1, -1, 4, 13),
            (17, 16, 17, 16, 19, 4, 13),
            (17, 16, 17, 19, 18, 4, 13),
            (20, 16, 17, 18, 19, 4, 16),
            (17, 16, 17, 18, 19, -1, 18),
            (17, 16, 17, 18, 19, 19, -2),
        ):
            with self.subTest(mean=mean, p1=p1, p50=p50, p99=p99, worst=worst, wait=wait, work=work):
                invalid = (f"[fps0140] 5.0 s: 300 frames, 60.00 fps, frame ms mean {mean} "
                           f"p1 {p1} p50 {p50} p99 {p99} worst {worst}; "
                           f"limiter wait {wait} ms/frame, work {work} ms/frame (host limiter)")
                with self.assertRaisesRegex(ValueError, "invalid pacer summary"):
                    parse(["[flip] 1 at 0 ms", invalid, "[flip] 301 at 5000 ms"])

    def test_limiter_startup_requires_positive_rate_and_period(self):
        for rate, period in ((-60, 16.667), (60, 0)):
            with self.subTest(rate=rate, period=period):
                startup = f"[fps0140] PORT_FPS_LIMIT=60: host limiter at {rate} fps ({period} ms)"
                with self.assertRaisesRegex(ValueError, "invalid limiter startup rate or period"):
                    parse([startup, "[flip] 1 at 0 ms", "[flip] 2 at 17 ms"])
