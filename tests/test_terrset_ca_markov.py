import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from terrset_ca_markov import (
    AnalysisJob,
    create_mapbiomas_class_mapping,
    find_ideam_change_test_window,
    find_ideam_test_window,
    find_mapbiomas_test_window,
    idrisi_raster_needs_import,
    normalize_idrisi_reference,
    parse_ideam_change_archive_name,
    reclassify_ideam_annual_values,
    reclassify_ideam_change_values,
    reclassify_mapbiomas_values,
    validate_idrisi_output,
)


class IdrisiRasterRefreshTests(unittest.TestCase):
    def test_imports_when_source_geotiff_is_newer_than_idrisi_raster(self):
        with TemporaryDirectory() as temporary_directory:
            source_path = Path(temporary_directory) / "map.tif"
            idrisi_raster_path = Path(temporary_directory) / "map.rst"
            source_path.touch()
            idrisi_raster_path.touch()
            os.utime(source_path, ns=(2_000_000_000, 2_000_000_000))
            os.utime(idrisi_raster_path, ns=(1_000_000_000, 1_000_000_000))

            self.assertTrue(
                idrisi_raster_needs_import(source_path, idrisi_raster_path)
            )

    def test_does_not_import_when_idrisi_raster_is_newer(self):
        with TemporaryDirectory() as temporary_directory:
            source_path = Path(temporary_directory) / "map.tif"
            idrisi_raster_path = Path(temporary_directory) / "map.rst"
            source_path.touch()
            idrisi_raster_path.touch()
            os.utime(source_path, ns=(1_000_000_000, 1_000_000_000))
            os.utime(idrisi_raster_path, ns=(2_000_000_000, 2_000_000_000))

            self.assertFalse(
                idrisi_raster_needs_import(source_path, idrisi_raster_path)
            )


class IdeamWindowSelectionTests(unittest.TestCase):
    class Dataset:
        width = 4
        height = 4

        def __init__(self, values):
            self.values = np.array(values, dtype=np.uint8)

        def read(self, band, window):
            row = int(window.row_off)
            col = int(window.col_off)
            height = int(window.height)
            width = int(window.width)
            return self.values[row : row + height, col : col + width]

    def test_selects_window_valid_for_all_three_years(self):
        from rasterio.windows import Window

        cover_2013 = self.Dataset(
            [
                [1, 2, 1, 1],
                [3, 1, 1, 1],
                [1, 2, 0, 0],
                [1, 2, 0, 0],
            ]
        )
        change_2018 = self.Dataset(
            [
                [1, 2, 1, 1],
                [4, 3, 1, 1],
                [1, 2, 0, 0],
                [4, 5, 0, 0],
            ]
        )
        cover_2023 = self.Dataset(
            [
                [1, 2, 1, 1],
                [1, 0, 1, 1],
                [1, 2, 0, 0],
                [1, 2, 0, 0],
            ]
        )

        window = find_ideam_test_window(
            cover_2013,
            change_2018,
            cover_2023,
            2,
        )

        self.assertEqual(window, Window(0, 2, 2, 2))


class IdeamChangeArchiveTests(unittest.TestCase):
    def test_parses_change_archive_interval(self):
        archive = Path("Cambio_Cobertura_Bosque_No_Bosque_2010_2012.zip")

        self.assertEqual(parse_ideam_change_archive_name(archive), (2010, 2012))

    def test_rejects_duplicate_download_suffix(self):
        archive = Path(
            "Cambio_Cobertura_Bosque_No_Bosque_2014_2015 (1).zip"
        )

        with self.assertRaisesRegex(ValueError, "nombre del archivo"):
            parse_ideam_change_archive_name(archive)

    def test_finds_common_window_with_both_states_for_each_change_map(self):
        from rasterio.windows import Window

        class Dataset:
            width = 6
            height = 6

            def __init__(self):
                self.values = np.ones((6, 6), dtype=np.uint8)
                self.values[2:4, 2:4] = [[1, 2], [4, 5]]

            def read(self, band, window):
                row = int(window.row_off)
                col = int(window.col_off)
                height = int(window.height)
                width = int(window.width)
                return self.values[row : row + height, col : col + width]

        window = find_ideam_change_test_window(
            [Dataset(), Dataset()],
            2,
        )

        self.assertEqual(window, Window(2, 2, 2, 2))


class MapbiomasWindowSelectionTests(unittest.TestCase):
    def test_skips_windows_with_background_or_only_one_class(self):
        from rasterio.windows import Window

        class Dataset:
            width = 4
            height = 4

            def __init__(self):
                self.values = np.array(
                    [
                        [1, 1, 0, 0],
                        [1, 1, 0, 0],
                        [2, 3, 0, 0],
                        [4, 5, 0, 0],
                    ],
                    dtype=np.uint8,
                )

            def read(self, band, window):
                row = int(window.row_off)
                col = int(window.col_off)
                height = int(window.height)
                width = int(window.width)
                return self.values[row : row + height, col : col + width]

        window = find_mapbiomas_test_window(
            [Dataset(), Dataset(), Dataset()],
            2,
        )

        self.assertEqual(window, Window(0, 2, 2, 2))


class MapbiomasClassMappingTests(unittest.TestCase):
    def test_remaps_sparse_source_codes_to_consecutive_shared_codes(self):
        first = np.array([[3, 9, 81]], dtype=np.uint8)
        second = np.array([[3, 21, 0]], dtype=np.uint8)
        mapping = create_mapbiomas_class_mapping((first, second))

        self.assertEqual(mapping, {3: 1, 9: 2, 21: 3, 81: 4})
        np.testing.assert_array_equal(
            reclassify_mapbiomas_values(first, mapping),
            [[1, 2, 4]],
        )
        np.testing.assert_array_equal(
            reclassify_mapbiomas_values(second, mapping),
            [[1, 3, 0]],
        )

    def test_rejects_unknown_mapbiomas_code(self):
        with self.assertRaisesRegex(ValueError, "códigos no reconocidos"):
            reclassify_mapbiomas_values(
                np.array([[99]], dtype=np.uint8),
                {3: 1},
            )


class IdeamReclassificationTests(unittest.TestCase):
    def test_annual_map_keeps_only_forest_and_nonforest(self):
        source = np.array([[1, 2, 3, 0, 255]], dtype=np.uint8)

        result = reclassify_ideam_annual_values(source)

        np.testing.assert_array_equal(result, [[1, 2, 255, 255, 255]])

    def test_initial_state_mapping(self):
        source = np.array([[1, 2, 3, 4, 5, 255]], dtype=np.uint8)

        result = reclassify_ideam_change_values(source, "start")

        np.testing.assert_array_equal(result, [[1, 1, 255, 2, 2, 255]])

    def test_final_state_mapping(self):
        source = np.array([[1, 2, 3, 4, 5, 255]], dtype=np.uint8)

        result = reclassify_ideam_change_values(source, "end")

        np.testing.assert_array_equal(result, [[1, 2, 255, 1, 2, 255]])

    def test_rejects_unknown_class_code(self):
        with self.assertRaisesRegex(ValueError, "códigos no reconocidos"):
            reclassify_ideam_change_values(np.array([[6]], dtype=np.uint8), "start")

    def test_rejects_unknown_endpoint(self):
        with self.assertRaisesRegex(ValueError, "Extremo IDEAM no válido"):
            reclassify_ideam_change_values(
                np.array([[1]], dtype=np.uint8),
                "middle",
            )

    def test_normalizes_matching_custom_references_for_idrisi(self):
        with TemporaryDirectory() as temporary_directory:
            work_dir = Path(temporary_directory)
            job = AnalysisJob(
                name="ideam_test",
                map_t1="start.tif",
                map_t2="end.tif",
                periods_between_maps=10,
                work_dir=work_dir,
            )
            for raster_name, reference_name in (
                ("start", "start_ref"),
                ("end", "end_ref"),
            ):
                (work_dir / f"{raster_name}.rdc").write_text(
                    f"ref. system : {reference_name}\ncolumns : 2\n",
                    encoding="latin-1",
                )
                (work_dir / f"{reference_name}.ref").write_text(
                    "ref. system : Unknown\nprojection : none\ndatum : MAGNA\n",
                    encoding="latin-1",
                )

            normalize_idrisi_reference(job)

            self.assertIn(
                "ref. system : common_ideam_test",
                (work_dir / "start.rdc").read_text(encoding="latin-1"),
            )
            self.assertIn(
                "ref. system : common_ideam_test",
                (work_dir / "end.rdc").read_text(encoding="latin-1"),
            )
            self.assertTrue((work_dir / "common_ideam_test.ref").is_file())


class IdrisiOutputValidationTests(unittest.TestCase):
    def test_rejects_raster_without_descriptor_file(self):
        with TemporaryDirectory() as temporary_directory:
            raster_path = Path(temporary_directory) / "projection.rst"
            raster_path.touch()

            with self.assertRaisesRegex(FileNotFoundError, "ráster está incompleto"):
                validate_idrisi_output(raster_path, "CA_MARKOV")

            raster_path.with_suffix(".rdc").touch()
            validate_idrisi_output(raster_path, "CA_MARKOV")


if __name__ == "__main__":
    unittest.main()
