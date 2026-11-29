import unittest

from .menu_viewport import MenuViewport, same_menu_viewport, select_menu_viewport


class MenuViewportTests(unittest.TestCase):
    def test_uses_bounded_measurement_after_wide_resize(self):
        result = select_menu_viewport((2400, 1350), (2400, 31), (66, 56, 2334, 1290),
                                      (73, 92, 2327, 1390))
        self.assertEqual(result, MenuViewport((2400, 1350), (66, 56, 2334, 1290), 'measured'))

    def test_legacy_caption_and_picture_in_larger_desktop_capture(self):
        result = select_menu_viewport((1944, 1139), (1296, 30), (40, 49, 1256, 734),
                                      (40, 48, 1256, 735))
        self.assertEqual(result.rect, (40, 49, 1256, 733))
        fallback = select_menu_viewport((1944, 1139), (1296, 30), None, (40, 48, 1256, 735))
        self.assertEqual(fallback.source, 'legacy')

    def test_rejects_unverified_novel_geometry(self):
        size, caption = (2400, 1350), (2400, 31)
        provisional = (70, 55, 2330, 1320)
        for box in (None, (20, 61, 2170, 1250), (0, 45, 2400, 1310), (65, 14, 2335, 1310),
                    (65, 200, 2335, 750), (65, 55, 2335, 1351), (65, 260, 2335, 1330)):
            with self.subTest(box=box):
                self.assertIsNone(select_menu_viewport(size, caption, box, provisional))
        self.assertIsNone(select_menu_viewport(size, None, (65, 55, 2335, 1300), provisional))

    def test_rejects_legacy_crop_outside_frame(self):
        self.assertIsNone(select_menu_viewport((1296, 740), (1296, 31), None, (40, 48, 1256, 741)))

    def test_legacy_crop_must_match_supported_capture(self):
        self.assertIsNone(select_menu_viewport((1296, 69), (1296, 31), None, (0, 31, 1296, 69)))
        self.assertIsNone(select_menu_viewport((1296, 759), (1296, 31), None, (0, 31, 1296, 100)))
        self.assertIsNone(select_menu_viewport((1920, 1080), (1296, 31), None, (40, 48, 1256, 735)))

    def test_geometry_agreement_controls_streak(self):
        initial = MenuViewport((2400, 1350), (66, 57, 2334, 1290), 'measured')
        within = MenuViewport((2400, 1350), (68, 57, 2332, 1287), 'measured')
        shifted = MenuViewport((2400, 1350), (66, 70, 2334, 1290), 'measured')
        moved = MenuViewport((2400, 1345), within.rect, 'measured')
        downgrade = MenuViewport(initial.frame_size, initial.rect, 'legacy')
        self.assertTrue(same_menu_viewport(initial, within))
        self.assertFalse(same_menu_viewport(initial, shifted))
        self.assertFalse(same_menu_viewport(initial, moved))
        self.assertFalse(same_menu_viewport(initial, downgrade))
        self.assertFalse(same_menu_viewport(initial, None))


if __name__ == '__main__':
    unittest.main()
