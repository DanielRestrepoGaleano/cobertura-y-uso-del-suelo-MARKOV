import argparse
import json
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
    ModelParameters,
    align_suitability_reference,
    create_mapbiomas_class_mapping,
    discover_mapbiomas_jobs,
    discover_ideam_jobs,
    ideam_reclass_rules,
    idrisi_raster_needs_import,
    normalize_idrisi_reference,
    parse_proportional_error,
    positive_integer,
    parse_period_argument,
    prepare_mapbiomas_validation_raster,
    prepare_ideam_raster,
    prepare_ideam_job_inputs,
    read_mapbiomas_class_mapping,
    revalidate_existing_mapbiomas_runs,
    reclassify_ideam_annual_values,
    reclassify_ideam_change_values,
    reclassify_mapbiomas_values,
    run_analysis,
    validate_mapbiomas_class_mapping,
    validate_idrisi_output,
    validate_run_label,
    write_experiment_manifest,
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


class ExperimentParameterTests(unittest.TestCase):
    def test_validates_model_parameter_arguments(self):
        self.assertEqual(parse_proportional_error("0.2"), 0.2)
        self.assertEqual(positive_integer("25"), 25)
        self.assertEqual(validate_run_label("pe020_ca25_filter1"), "pe020_ca25_filter1")
        for value in ("nan", "-0.1", "1.1"):
            with self.subTest(value=value):
                with self.assertRaises(argparse.ArgumentTypeError):
                    parse_proportional_error(value)
        for value in ("0", "-1", "x"):
            with self.subTest(value=value):
                with self.assertRaises(argparse.ArgumentTypeError):
                    positive_integer(value)
        with self.assertRaises(argparse.ArgumentTypeError):
            validate_run_label("../overwrite")

    def test_markov_and_ca_markov_receive_selected_parameters(self):
        with TemporaryDirectory() as temporary_directory:
            work_dir = Path(temporary_directory)
            job = AnalysisJob(
                name="mapbiomas_forest_2003_2008",
                map_t1="mapbiomas_2003.tif",
                map_t2="mapbiomas_2008.tif",
                periods_between_maps=5,
                work_dir=work_dir,
            )
            (work_dir / job.map_t1).touch()
            (work_dir / job.map_t2).touch()
            calls = []

            class FakeIdrisi:
                def SetWorkingDir(self, working_dir):
                    return True

            def fake_run_module(idrisi, module_name, parameters):
                calls.append((module_name, parameters))
                if module_name == "MARKOV":
                    prefix = parameters.split("*")[2]
                    (work_dir / f"{prefix}transition_areas.txt").touch()
                    (work_dir / f"{prefix}.rgf").touch()
                elif module_name == "CA_MARKOV":
                    output_name = parameters.split("*")[3]
                    (work_dir / output_name).touch()
                return 1

            with (
                patch("terrset_ca_markov.idrisi_raster_needs_import", return_value=False),
                patch("terrset_ca_markov.validate_map_pair"),
                patch("terrset_ca_markov.normalize_idrisi_reference"),
                patch("terrset_ca_markov.validate_idrisi_output"),
                patch("terrset_ca_markov.run_module", side_effect=fake_run_module),
            ):
                run_analysis(
                    FakeIdrisi(),
                    job,
                    ModelParameters(
                        proportional_error=0.2,
                        ca_iterations=25,
                        ca_filter_type=3,
                    ),
                )

            self.assertEqual(calls[0][0], "MARKOV")
            self.assertTrue(calls[0][1].endswith("*0.2*5*5"))
            self.assertEqual(calls[1][0], "CA_MARKOV")
            self.assertTrue(calls[1][1].endswith("*25*3"))

    def test_writes_manifest_with_interval_parameters_and_reference_year(self):
        with TemporaryDirectory() as temporary_directory:
            job = AnalysisJob(
                name="mapbiomas_forest_no_forest_2008_2013",
                map_t1="mapbiomas_2008.tif",
                map_t2="mapbiomas_2013.tif",
                periods_between_maps=5,
                work_dir=Path(temporary_directory),
                validation_year=2018,
            )
            manifest = write_experiment_manifest(
                job,
                ModelParameters(0.2, 25, 3),
                "config/forest_no_forest.csv",
                "trial_02",
            )

            self.assertEqual(manifest["interval"], [2008, 2013])
            self.assertEqual(manifest["validation_year"], 2018)
            self.assertEqual(manifest["run_label"], "trial_02")
            self.assertEqual(
                manifest["parameters"],
                {
                    "proportional_error": 0.2,
                    "ca_iterations": 25,
                    "ca_filter_type": 3,
                },
            )
            self.assertTrue(
                (job.work_dir / "experiment.json").is_file()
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

    def test_discovers_explicit_annual_interval_from_annual_dir(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            legacy_dir = root / "legacy"
            historical_dir = root / "historical"
            annual_dir = root / "annual"
            legacy_dir.mkdir()
            historical_dir.mkdir()
            annual_dir.mkdir()
            processed_dir = root / "processed"
            mapping_path = root / "forest.csv"
            mapping_path.write_text(
                "source_code,target_code\n3,1\n13,2\n",
                encoding="utf-8",
            )
            samples = {
                2014: np.array([[3, 13], [0, 255]], dtype=np.uint8),
                2019: np.array([[13, 3], [3, 0]], dtype=np.uint8),
                2024: np.array([[3, 13], [13, 255]], dtype=np.uint8),
            }
            for year, values in samples.items():
                with rasterio.open(
                    annual_dir / f"mapbiomas_tibu_{year}.tif",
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
                patch("terrset_ca_markov.MAPBIOMAS_DIR", legacy_dir),
                patch(
                    "terrset_ca_markov.MAPBIOMAS_HISTORICAL_DIR",
                    historical_dir,
                ),
                patch("terrset_ca_markov.MAPBIOMAS_ANNUAL_DIR", annual_dir),
                patch("terrset_ca_markov.PROCESSED_DIR", processed_dir),
            ):
                jobs = discover_mapbiomas_jobs(
                    class_mapping_path=mapping_path,
                    period_filter="2014_2019",
                )

            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0].name, "mapbiomas_forest_2014_2019")
            self.assertEqual(jobs[0].validation_year, 2024)
            self.assertTrue(
                (jobs[0].work_dir / "mapbiomas_2014.tif").is_file()
            )
            self.assertTrue(
                (jobs[0].work_dir / "mapbiomas_2019.tif").is_file()
            )
            self.assertTrue(
                (jobs[0].work_dir / "mapbiomas_2024.tif").is_file()
            )
            with rasterio.open(jobs[0].work_dir / "mapbiomas_2014.tif") as dataset:
                np.testing.assert_array_equal(
                    dataset.read(1),
                    [[1, 2], [0, 0]],
                )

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

    def test_revalidates_run_using_aligned_idrisi_baseline_without_terrset(self):
        local_crs = (
            'LOCAL_CS["Unknown",UNIT["Meter",1],'
            'AXIS["Easting",EAST],AXIS["Northing",NORTH]]'
        )
        values = np.array([[1, 2], [2, 1]], dtype=np.uint8)
        transform = from_origin(1_000, 2_000, 30, 30)

        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            processed_dir = root / "processed"
            work_dir = (
                processed_dir
                / "calibration_runs"
                / "candidate"
                / "mapbiomas_forest_no_forest_2003_2008"
            )
            work_dir.mkdir(parents=True)

            raster_specs = (
                ("mapbiomas_2008.tif", "EPSG:3116"),
                ("mapbiomas_2008.rst", local_crs),
                ("mapbiomas_2013.tif", "EPSG:3116"),
                ("mapbiomas_2013.rst", local_crs),
                (
                    "proyeccion_mapbiomas_forest_no_forest_2003_2008.rst",
                    local_crs,
                ),
            )
            for name, crs in raster_specs:
                with rasterio.open(
                    work_dir / name,
                    "w",
                    driver="GTiff",
                    height=2,
                    width=2,
                    count=1,
                    dtype="uint8",
                    crs=crs,
                    transform=transform,
                    nodata=0,
                ) as dataset:
                    dataset.write(values, 1)
            for name in (
                "mapbiomas_2008.rst",
                "mapbiomas_2013.rst",
                "proyeccion_mapbiomas_forest_no_forest_2003_2008.rst",
            ):
                (work_dir / name).with_suffix(".rdc").write_text(
                    "file format : IDRISI Raster A.1\n",
                    encoding="latin-1",
                )

            manifest = {
                "job": "mapbiomas_forest_no_forest_2003_2008",
                "interval": [2003, 2008],
                "validation_year": 2013,
                "inputs": [
                    str(work_dir / "mapbiomas_2003.tif"),
                    str(work_dir / "mapbiomas_2008.tif"),
                ],
            }
            (work_dir / "experiment.json").write_text(
                json.dumps(manifest),
                encoding="utf-8",
            )

            with patch("terrset_ca_markov.PROCESSED_DIR", processed_dir):
                revalidate_existing_mapbiomas_runs("candidate", "2003_2008")

            projection_summary = (
                work_dir
                / "validation"
                / "projection_vs_observed"
                / "summary.json"
            )
            persistence_summary = (
                work_dir
                / "validation"
                / "persistence_vs_observed"
                / "summary.json"
            )
            self.assertTrue(projection_summary.is_file())
            self.assertTrue(persistence_summary.is_file())
            with projection_summary.open(encoding="utf-8") as source:
                report = json.load(source)
            self.assertEqual(
                Path(report["baseline"]).name,
                "mapbiomas_2008.rst",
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

    def test_2018_2023_job_starts_from_2018_end_state(self):
        job = AnalysisJob(
            name="ideam_2018_2023",
            map_t1="ideam_2018.rst",
            map_t2="ideam_2023.rst",
            periods_between_maps=5,
            work_dir=Path("."),
        )

        with patch("terrset_ca_markov.prepare_ideam_raster") as prepare:
            prepare_ideam_job_inputs(object(), job)

        specs = [
            (call.args[3], call.args[4])
            for call in prepare.call_args_list
        ]
        self.assertEqual(
            specs,
            [
                ("ideam_2018.rst", "change_end"),
                ("ideam_2023.rst", "annual"),
            ],
        )

    def test_discovers_explicit_ideam_annual_interval(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            ideam_dir = root / "ideam"
            ideam_dir.mkdir()
            processed_dir = root / "processed"
            samples = {
                2014: np.array([[1, 2], [0, 1]], dtype=np.uint8),
                2019: np.array([[2, 1], [1, 0]], dtype=np.uint8),
                2024: np.array([[1, 1], [2, 0]], dtype=np.uint8),
            }
            for year, values in samples.items():
                with rasterio.open(
                    ideam_dir / f"ideam_tibu_{year}.tif",
                    "w",
                    driver="GTiff",
                    height=2,
                    width=2,
                    count=1,
                    dtype="uint8",
                    crs="EPSG:3116",
                    transform=from_origin(1_000, 2_000, 30, 30),
                    nodata=0,
                ) as dataset:
                    dataset.write(values, 1)

            with (
                patch("terrset_ca_markov.IDEAM_DIR", ideam_dir),
                patch("terrset_ca_markov.PROCESSED_DIR", processed_dir),
            ):
                jobs = discover_ideam_jobs(period_filter="2014_2019")

            self.assertEqual(len(jobs), 1)
            job = jobs[0]
            self.assertEqual(job.name, "ideam_2014_2019")
            self.assertEqual(job.map_t1, "ideam_2014.rst")
            self.assertEqual(job.map_t2, "ideam_2019.rst")
            self.assertEqual(job.validation_year, 2024)

            with patch("terrset_ca_markov.prepare_ideam_raster") as prepare:
                prepare_ideam_job_inputs(object(), job)

            specs = [
                (call.args[3], call.args[4])
                for call in prepare.call_args_list
            ]
            self.assertEqual(
                specs,
                [
                    ("ideam_2014.rst", "annual"),
                    ("ideam_2019.rst", "annual"),
                    ("ideam_2024.rst", "annual"),
                ],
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


    def test_aligns_suitability_reference_to_t2(self):
        with TemporaryDirectory() as temporary_directory:
            work_dir = Path(temporary_directory)
            (work_dir / "t2.rdc").write_text(
                "ref. system : \nref. units : m\n",
                encoding="latin-1",
            )
            for name in ("suit_a", "suit_b"):
                (work_dir / f"{name}.rdc").write_text(
                    "ref. system : plane\nref. units : m\n",
                    encoding="latin-1",
                )
            (work_dir / "mce.rgf").write_text(
                "2\nsuit_a\nsuit_b\n",
                encoding="ascii",
            )
            job = AnalysisJob(
                name="ideam_2014_2019",
                map_t1="t1.rst",
                map_t2="t2.rst",
                periods_between_maps=5,
                work_dir=work_dir,
            )

            align_suitability_reference(job, "mce.rgf")

            for name in ("suit_a", "suit_b"):
                content = (work_dir / f"{name}.rdc").read_text(
                    encoding="latin-1"
                )
                self.assertIn("ref. system : \n", content)
                self.assertNotIn("ref. system : plane", content)


if __name__ == "__main__":
    unittest.main()
