import argparse
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import rasterio
from rasterio.transform import from_origin

from terrset_ca_markov import (
    AnalysisJob,
    create_mapbiomas_class_mapping,
    discover_mapbiomas_jobs,
    ideam_reclass_rules,
    idrisi_raster_needs_import,
    normalize_idrisi_reference,
    parse_period_argument,
    prepare_mapbiomas_validation_raster,
    prepare_ideam_raster,
    read_mapbiomas_class_mapping,
    reclassify_ideam_annual_values,
    reclassify_ideam_change_values,
    reclassify_mapbiomas_values,
    validate_mapbiomas_class_mapping,
    validate_idrisi_output,
)


class PeriodArgumentTests(unittest.TestCase):
    def test_accepts_dynamic_period_and_all(self):
        self.assertEqual(parse_period_argument("2003_2008"), "2003_2008")
        self.assertEqual(parse_period_argument("all"), "all")

    def test_rejects_invalid_or_reversed_periods(self):
        for value in ("2003-2008", "2008_2003", "2003_2003"):
            with self.subTest(value=value):
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_period_argument(value)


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

    def test_excludes_zero_and_geotiff_nodata_from_shared_class_mapping(self):
        first = np.array([[3, 255, 0]], dtype=np.uint8)
        second = np.array([[21, 255, 0]], dtype=np.uint8)

        mapping = create_mapbiomas_class_mapping((first, second))

        self.assertEqual(mapping, {3: 1, 21: 2})
        np.testing.assert_array_equal(
            reclassify_mapbiomas_values(first, mapping),
            [[1, 0, 0]],
        )

    def test_reads_many_to_one_mapping_and_reclassifies_binary_classes(self):
        with TemporaryDirectory() as temporary_directory:
            mapping_path = Path(temporary_directory) / "classes.csv"
            mapping_path.write_text(
                "source_code,target_code,description\n"
                "3,1,Forest\n"
                "13,2,Other\n"
                "21,2,Agriculture\n",
                encoding="utf-8",
            )

            mapping = read_mapbiomas_class_mapping(mapping_path)
            source = np.array([[3, 13, 21, 0, 255]], dtype=np.uint8)
            validate_mapbiomas_class_mapping(mapping, (source,))

            self.assertEqual(mapping, {3: 1, 13: 2, 21: 2})
            np.testing.assert_array_equal(
                reclassify_mapbiomas_values(source, mapping),
                [[1, 2, 2, 0, 0]],
            )

    def test_project_forest_nonforest_table_matches_confirmed_codes(self):
        project_root = Path(__file__).resolve().parents[1]

        mapping = read_mapbiomas_class_mapping(
            project_root / "config" / "forest_no_forest.csv"
        )

        self.assertEqual(
            mapping,
            {
                3: 1,
                13: 2,
                21: 2,
                23: 2,
                24: 2,
                25: 2,
                30: 2,
                33: 2,
                35: 2,
            },
        )

    def test_rejects_mapping_that_omits_an_observed_source_class(self):
        source = np.array([[3, 13]], dtype=np.uint8)

        with self.assertRaisesRegex(ValueError, "Faltan códigos MapBiomas"):
            validate_mapbiomas_class_mapping({3: 1}, (source,))

    def test_custom_map_generates_only_requested_interval_and_retains_2023(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            input_dir = root / "input"
            input_dir.mkdir()
            processed_dir = root / "processed"
            mapping_path = root / "forest.csv"
            mapping_path.write_text(
                "source_code,target_code\n3,1\n13,2\n",
                encoding="utf-8",
            )
            samples = {
                2013: np.array([[3, 13], [0, 255]], dtype=np.uint8),
                2018: np.array([[13, 3], [3, 0]], dtype=np.uint8),
                2023: np.array([[3, 13], [13, 255]], dtype=np.uint8),
            }
            for year, values in samples.items():
                with rasterio.open(
                    input_dir / f"mapbiomas_tibu_{year}.tif",
                    "w",
                    driver="GTiff",
                    height=2,
                    width=2,
                    count=1,
                    dtype="uint8",
                    crs="EPSG:3116",
                    transform=from_origin(1_000, 2_000, 30, 30),
                    nodata=255,
                ) as dataset:
                    dataset.write(values, 1)

            with (
                patch("terrset_ca_markov.MAPBIOMAS_DIR", input_dir),
                patch(
                    "terrset_ca_markov.MAPBIOMAS_HISTORICAL_DIR",
                    root / "historical",
                ),
                patch("terrset_ca_markov.PROCESSED_DIR", processed_dir),
            ):
                jobs = discover_mapbiomas_jobs(
                    class_mapping_path=mapping_path,
                    period_filter="2013_2018",
                )

            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0].name, "mapbiomas_forest_2013_2018")
            self.assertTrue((jobs[0].work_dir / "mapbiomas_2023.tif").is_file())
            self.assertFalse(
                (processed_dir / "mapbiomas_forest_2018_2023").exists()
            )
            with rasterio.open(jobs[0].work_dir / "mapbiomas_2013.tif") as ds:
                np.testing.assert_array_equal(ds.read(1), [[1, 2], [0, 0]])
            with rasterio.open(jobs[0].work_dir / "mapbiomas_2023.tif") as ds:
                np.testing.assert_array_equal(ds.read(1), [[1, 2], [2, 0]])
            self.assertEqual(jobs[0].validation_year, 2023)

    def test_discovers_consecutive_years_in_current_and_historical_folders(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            input_dir = root / "input"
            historical_dir = root / "historical"
            input_dir.mkdir()
            historical_dir.mkdir()
            processed_dir = root / "processed"
            mapping_path = root / "forest.csv"
            mapping_path.write_text(
                "source_code,target_code\n3,1\n13,2\n",
                encoding="utf-8",
            )
            samples = {
                2003: np.array([[3, 13], [0, 255]], dtype=np.uint8),
                2008: np.array([[13, 3], [3, 0]], dtype=np.uint8),
                2013: np.array([[3, 13], [13, 255]], dtype=np.uint8),
                2018: np.array([[13, 13], [3, 3]], dtype=np.uint8),
                2023: np.array([[3, 3], [13, 13]], dtype=np.uint8),
            }
            for year, values in samples.items():
                directory = historical_dir if year < 2013 else input_dir
                with rasterio.open(
                    directory / f"mapbiomas_tibu_{year}.tif",
                    "w",
                    driver="GTiff",
                    height=2,
                    width=2,
                    count=1,
                    dtype="uint8",
                    crs="EPSG:3116",
                    transform=from_origin(1_000, 2_000, 30, 30),
                    nodata=255,
                ) as dataset:
                    dataset.write(values, 1)

            with (
                patch("terrset_ca_markov.MAPBIOMAS_DIR", input_dir),
                patch(
                    "terrset_ca_markov.MAPBIOMAS_HISTORICAL_DIR",
                    historical_dir,
                ),
                patch("terrset_ca_markov.PROCESSED_DIR", processed_dir),
            ):
                jobs = discover_mapbiomas_jobs(
                    class_mapping_path=mapping_path,
                )
                selected_job = discover_mapbiomas_jobs(
                    class_mapping_path=mapping_path,
                    period_filter="2003_2008",
                )

            self.assertEqual(
                [job.name for job in jobs],
                [
                    "mapbiomas_forest_2003_2008",
                    "mapbiomas_forest_2008_2013",
                    "mapbiomas_forest_2013_2018",
                    "mapbiomas_forest_2018_2023",
                ],
            )
            self.assertEqual(
                [job.validation_year for job in jobs],
                [2013, 2018, 2023, None],
            )
            self.assertEqual(
                [job.periods_between_maps for job in jobs],
                [5, 5, 5, 5],
            )
            self.assertEqual(
                [job.name for job in selected_job],
                ["mapbiomas_forest_2003_2008"],
            )
            with rasterio.open(
                jobs[0].work_dir / "mapbiomas_2013.tif"
            ) as dataset:
                np.testing.assert_array_equal(
                    dataset.read(1),
                    [[1, 2], [2, 0]],
                )
            self.assertFalse(
                (jobs[-1].work_dir / "mapbiomas_2028.tif").exists()
            )

    def test_imports_binary_observed_map_for_validation(self):
        class FakeIdrisi:
            def __init__(self, work_dir):
                self.work_dir = work_dir
                self.calls = []

            def SetWorkingDir(self, working_dir):
                self.working_dir = working_dir
                return True

            def RunModule(self, module_name, parameters, *args):
                self.calls.append((module_name, parameters))
                output_name = parameters.split("*")[2]
                output_path = self.work_dir / output_name
                output_path.write_bytes(b"raster")
                output_path.with_suffix(".rdc").write_text(
                    "file format : IDRISI Raster A.1\n",
                    encoding="latin-1",
                )
                return 1

        with TemporaryDirectory() as temporary_directory:
            work_dir = Path(temporary_directory)
            source_path = work_dir / "mapbiomas_2023.tif"
            source_path.touch()
            idrisi = FakeIdrisi(work_dir)
            job = AnalysisJob(
                name="mapbiomas_forest_2013_2018",
                map_t1="mapbiomas_2013.tif",
                map_t2="mapbiomas_2018.tif",
                periods_between_maps=5,
                work_dir=work_dir,
            )

            output_path = prepare_mapbiomas_validation_raster(
                idrisi,
                job,
                2023,
            )

            self.assertEqual(output_path.name, "mapbiomas_2023.rst")
            self.assertEqual(
                idrisi.calls,
                [
                    (
                        "GEOTIFF",
                        "1*mapbiomas_2023.tif*mapbiomas_2023.rst",
                    )
                ],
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

    def test_terrset_rules_group_change_classes_into_binary_endpoints(self):
        self.assertEqual(
            ideam_reclass_rules("annual"),
            "1 1 1\n2 2 2\n0 3 3\n-9999\n",
        )
        self.assertEqual(
            ideam_reclass_rules("change_start"),
            "1 1 1\n1 2 2\n2 4 4\n2 5 5\n0 3 3\n-9999\n",
        )
        self.assertEqual(
            ideam_reclass_rules("change_end"),
            "1 1 1\n2 2 2\n1 4 4\n2 5 5\n0 3 3\n-9999\n",
        )

    def test_rejects_unknown_class_code(self):
        with self.assertRaisesRegex(ValueError, "códigos no reconocidos"):
            reclassify_ideam_change_values(np.array([[6]], dtype=np.uint8), "start")

    def test_rejects_unknown_endpoint(self):
        with self.assertRaisesRegex(ValueError, "Extremo IDEAM no válido"):
            reclassify_ideam_change_values(
                np.array([[1]], dtype=np.uint8),
                "middle",
            )

    def test_prepares_annual_layer_through_terrset_reclass(self):
        class FakeIdrisi:
            def __init__(self, work_dir):
                self.work_dir = work_dir
                self.calls = []

            def SetWorkingDir(self, working_dir):
                self.asserted_working_dir = working_dir
                return True

            def RunModule(self, module_name, parameters, *args):
                self.calls.append((module_name, parameters))
                parts = parameters.split("*")
                output_name = parts[2]
                output_path = self.work_dir / output_name
                output_path.write_bytes(b"raster")
                output_path.with_suffix(".rdc").write_text(
                    "file format : IDRISI Raster A.1\n",
                    encoding="latin-1",
                )
                return 1

        with TemporaryDirectory() as temporary_directory:
            work_dir = Path(temporary_directory)
            source_path = work_dir / "annual.tif"
            source_path.touch()
            idrisi = FakeIdrisi(work_dir)

            prepare_ideam_raster(
                idrisi,
                work_dir,
                source_path,
                "ideam_2013.rst",
                "annual",
            )

            self.assertEqual(
                [call[0] for call in idrisi.calls],
                ["GEOTIFF", "RECLASS"],
            )
            self.assertEqual(
                idrisi.calls[1][1],
                "I*ideam_2013_source.rst*ideam_2013.rst*3*ideam_2013.rcl*1",
            )
            self.assertTrue((work_dir / "ideam_2013.rst").is_file())
            self.assertEqual(
                (work_dir / "ideam_2013.rcl").read_text(encoding="ascii"),
                ideam_reclass_rules("annual"),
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
