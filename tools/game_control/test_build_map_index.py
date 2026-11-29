import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.game_control.build_map_index import build_map


class BuildMapIndexTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / 'out'
        self.decoder = self.root / 'collision_grid.py'
        source = self.root / 'multi01'
        source.mkdir()
        (source / 'multi01.ngp').touch()

    def test_uses_local_decoder_and_publishes_only_the_indexes(self):
        self.decoder.write_text(
            'import os\n'
            'from pathlib import Path\n'
            'def build(path, out, cs, name):\n'
            '    assert Path(path).name == "multi01.ngp"\n'
            '    assert os.environ["OMP_NUM_THREADS"] == "1"\n'
            '    Path(out, name + "_nav.npz").write_text(str(cs))\n'
            '    Path(out, name + "_tris.npy").write_text("triangles")\n'
            '    Path(out, "ancillary.txt").write_text("private tmp")\n', encoding='utf8')
        triangle, navigation = build_map('multi01', self.root, self.output, self.decoder, cell=2.5)
        self.assertEqual(triangle.read_text(), 'triangles')
        self.assertEqual(navigation.read_text(), '2.5')
        self.assertEqual({p.name for p in self.output.iterdir()}, {triangle.name, navigation.name})

    def test_incomplete_result_does_not_replace_existing_pair(self):
        self.output.mkdir()
        triangle = self.output / 'multi01_tris.npy'
        triangle.write_text('existing triangles')
        self.decoder.write_text(
            'from pathlib import Path\n'
            'def build(path, out, cs, name):\n'
            '    Path(out, name + "_tris.npy").write_text("incomplete build")\n', encoding='utf8')
        with self.assertRaisesRegex(RuntimeError, 'multi01_nav.npz'):
            build_map('multi01', self.root, self.output, self.decoder)
        self.assertEqual(triangle.read_text(), 'existing triangles')
        self.assertEqual(list(self.output.iterdir()), [triangle])

    def test_failed_decoder_does_not_publish_generated_files(self):
        self.decoder.write_text('raise SystemExit(7)\n', encoding='utf8')
        with self.assertRaises(subprocess.CalledProcessError) as failed:
            build_map('multi01', self.root, self.output, self.decoder)
        self.assertEqual(failed.exception.returncode, 7)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_collision_only_preserves_navigation(self):
        self.output.mkdir()
        navigation = self.output / 'multi01_nav.npz'
        navigation.write_text('existing navigation')
        self.decoder.write_text(
            'HERO = {"query_mask": 72}\n'
            'class Triangles:\n'
            '    def astype(self, dtype): return b"exact test triangles"\n'
            '    def __len__(self): return 1\n'
            'def hero_triangles(path, mask):\n'
            '    assert mask == 72\n'
            '    return None, Triangles()\n', encoding='utf8')
        (self.root / 'numpy.py').write_text(
            'float32 = None\n'
            'def save(path, data, allow_pickle):\n'
            '    assert not allow_pickle\n'
            '    path.write_bytes(data)\n', encoding='utf8')
        (triangle,) = build_map('multi01', self.root, self.output, self.decoder, collision_only=True)
        self.assertEqual(triangle.read_bytes(), b'exact test triangles')
        self.assertEqual(navigation.read_text(), 'existing navigation')

    def test_bounded_detail_delegates_bounds_to_the_local_decoder(self):
        self.decoder.write_text(
            'from pathlib import Path\n'
            'def build(path, out, cs, name, bbox):\n'
            '    assert bbox == (-20, -10, 30, 40) and cs == 2\n'
            '    Path(out, name + "_nav.npz").write_text("bounded grid")\n'
            '    Path(out, name + "_tris.npy").write_text("bounded triangles")\n', encoding='utf8')
        _, navigation = build_map('multi01', self.root, self.output, self.decoder,
                                  bbox=(-20, -10, 30, 40))
        self.assertEqual(navigation.read_text(), 'bounded grid')
        with self.assertRaises(ValueError):
            build_map('multi01', self.root, self.output, self.decoder,
                      bbox=(-20, -10, 30, 40), collision_only=True)


if __name__ == '__main__':
    unittest.main()
