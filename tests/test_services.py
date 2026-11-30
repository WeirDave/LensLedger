import isolated_data  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import ExifTags, Image, PngImagePlugin

import library_config
# Importing the reader also registers the HEIC opener used below.
from metadata_reader import pixel_hash, read_embedded_metadata


class ServiceModuleTests(unittest.TestCase):
    def test_pixel_hash_ignores_metadata_and_reader_handles_unsupported_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plain = root / "plain.png"
            tagged = root / "tagged.png"
            image = Image.new("RGB", (8, 6), (12, 34, 56))
            image.save(plain)
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text("Comment", "private catalog note")
            image.save(tagged, pnginfo=metadata)

            self.assertEqual(pixel_hash(plain), pixel_hash(tagged))
            self.assertEqual(
                read_embedded_metadata(root / "clip.mp4"),
                {"descriptive": [], "capture": [], "description": ""},
            )

    def test_reader_shows_accented_exif_text_as_it_was_written(self):
        written = {
            "Description": (0x010E, "Zoë on the café steps"),
            "Creator": (0x013B, "Łucja Brandt"),
            "Copyright": (0x8298, "© Marta Quill"),
        }
        with tempfile.TemporaryDirectory() as directory:
            for suffix in (".png", ".webp", ".jpg"):
                for encoding, fields in (
                    ("utf-8", written),
                    # Older software stores Western European bytes, which
                    # cannot spell "Ł".
                    ("cp1252", {k: v for k, v in written.items() if k != "Creator"}),
                ):
                    with self.subTest(suffix=suffix, encoding=encoding):
                        photo = Path(directory) / f"{encoding}{suffix}"
                        exif = Image.Exif()
                        for tag, text in fields.values():
                            exif[tag] = text.encode(encoding)
                        Image.new("RGB", (8, 6), (12, 34, 56)).save(photo, exif=exif)

                        found = read_embedded_metadata(photo)

                        shown = {item["label"]: item["value"] for item in found["descriptive"]}
                        self.assertEqual(shown, {k: v for k, (_, v) in fields.items()})
                        self.assertEqual(found["description"], fields["Description"][1])

    def test_reader_shows_location_and_description_for_every_publishable_type(self):
        with tempfile.TemporaryDirectory() as directory:
            for suffix in (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"):
                with self.subTest(suffix=suffix):
                    photo = Path(directory) / f"located{suffix}"
                    exif = Image.Exif()
                    exif[0x010E] = "A synthetic caption"
                    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
                    gps[1], gps[2] = "S", (10.0, 30.0, 0.0)
                    gps[3], gps[4] = "E", (20.0, 15.0, 0.0)
                    Image.new("RGB", (64, 48), (12, 34, 56)).save(photo, exif=exif)

                    found = read_embedded_metadata(photo)

                    shown = {item["label"]: item for item in found["capture"]}
                    self.assertEqual(shown["GPS"]["value"], "-10.500000, 20.250000")
                    self.assertEqual(shown["GPS"]["href"], "/map?lat=-10.500000&lon=20.250000")
                    self.assertEqual(found["description"], "A synthetic caption")

    def test_reader_survives_a_damaged_exif_header_in_a_heic_photo(self):
        with tempfile.TemporaryDirectory() as directory:
            photo = Path(directory) / "damaged.heic"
            exif = Image.Exif()
            exif[0x010E] = "A synthetic caption"
            Image.new("RGB", (64, 48), (12, 34, 56)).save(photo, exif=exif)
            data = photo.read_bytes()
            # Overwriting from just before the EXIF block into its first two
            # letters leaves a header Pillow rejects.
            start = data.index(b"Exif\x00\x00MM")
            photo.write_bytes(data[:start - 6] + b"\xff" * 8 + data[start + 2:])

            self.assertEqual(read_embedded_metadata(photo)["description"], "")

    def test_library_config_is_atomic_and_databases_are_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / "settings" / "libraries.json"
            databases = root / "databases"
            default = root / "default-library"
            other = root / "Vacation 2026"
            default.mkdir()
            other.mkdir()
            databases.mkdir()

            with patch.object(library_config, "library_state_file", return_value=state), \
                 patch.object(library_config, "library_database_root", return_value=databases), \
                 patch.object(library_config, "default_library", return_value=default):
                default_db = library_config.library_db_path(default)
                self.assertEqual(default_db.parent, default.resolve() / ".LensLedger")
                self.assertEqual(default_db.name, "LensLedger-default-library.sqlite3")
                other_database = library_config.library_db_path(other)
                self.assertEqual(other_database.parent, other.resolve() / ".LensLedger")
                self.assertEqual(other_database.name, "LensLedger-Vacation 2026.sqlite3")
                library_config.save_library_state(other)
                self.assertEqual(library_config.load_library_state(), other.resolve())
                self.assertEqual(library_config.load_library_config()["libraries"], [str(other.resolve())])


if __name__ == "__main__":
    unittest.main()
