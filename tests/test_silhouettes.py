import os
import sys
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree

from PIL import Image, ImageDraw

import make_silhouettes as generator


class TestSilhouettes(unittest.TestCase):
    def test_create_retouch_and_restore(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "demo"
            folder.mkdir()
            source = folder / "red.jpg"
            Image.new("RGB", (160, 120), "white").save(source)
            cutout = Image.new("RGBA", (160, 120))
            ImageDraw.Draw(cutout).ellipse((20, 20, 140, 100), fill="red")
            data = BytesIO()
            cutout.save(data, format="PNG")
            with patch.dict(sys.modules, rembg=unittest.mock.Mock()), patch.object(
                generator, "_get_session", return_value=None
            ):
                sys.modules["rembg"].remove.return_value = data.getvalue()
                jpg = generator.update_silhouette(source)
            svg = jpg.with_suffix(".svg")
            self.assertEqual(jpg.name, "demo_silhouette.jpg")
            self.assertTrue(ElementTree.parse(svg).getroot()[0].get("d"))
            original = svg.read_bytes()
            retouched = Image.new("RGB", (120, 120), generator.BG_COLOR)
            ImageDraw.Draw(retouched).rectangle((25, 30, 95, 90), fill=generator.FILL_COLOR)
            retouched.save(jpg)
            saved = jpg.read_bytes()
            os.utime(svg, (1000, 1000))
            generator.update_silhouette(source)
            self.assertNotEqual(svg.read_bytes(), original)
            after = svg.read_bytes()
            svg.unlink()
            generator.update_silhouette(source)
            self.assertEqual(svg.read_bytes(), after)
            self.assertEqual(jpg.read_bytes(), saved)
