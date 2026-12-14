import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import rasterio
from rasterio.transform import from_origin

import terrset_ca_markov
from case_config import load_case_config

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _minimal_case(path, *, classes=None, paths=None):
    payload = {
        "name": "test",
        "study_area": "Área de prueba",
        "base_dir": ".",
        "classes": classes
        or [
            {"code": 1, "label": "Bosque"},
            {"code": 2, "label": "No bosque"},
        ],
        "paths": paths
        or {
            "input": "input",
            "mapbiomas": "input/mapbiomas",
            "mapbiomas_historical": "input/mapbiomas_historical",
            "mapbiomas_annual": "input/mapbiomas_annual",
            "ideam": "input/ideam",
            "processed": "processed",
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return payload


class CaseConfigTests(unittest.TestCase):
    def test_loads_tibu_case_and_matches_current_paths(self):
        config = load_case_config(PROJECT_ROOT / "configs" / "tibu_case.json")

        self.assertEqual(config.name, "tibu")
        self.assertEqual(config.study_area, "Tibú")
        self.assertEqual(config.class_labels, {1: "Bosque", 2: "No bosque"})
        self.assertEqual(
            config.paths["processed"],
            PROJECT_ROOT / "datos" / "processed" / "recortes_tibu",
        )
        self.assertEqual(
            config.paths["processed"],
            terrset_ca_markov.PROCESSED_DIR,
        )
        self.assertEqual(
            config.class_mapping,
            PROJECT_ROOT / "config" / "forest_no_forest.csv",
        )
        self.assertEqual(
            config.mapbiomas_pattern,
            "mapbiomas_tibu_{year}.tif",
        )
        self.assertEqual(
            config.ideam_annual_pattern,
            "ideam_tibu_{year}.tif",
        )
        self.assertEqual(
            config.ideam_legacy_intervals,
            ((2013, 2018), (2018, 2023)),
        )

    def test_loads_quindio_case_without_legacy_intervals(self):
        config = load_case_config(
            PROJECT_ROOT / "configs" / "quindio_case.json"
        )

        self.assertEqual(config.name, "quindio")
        self.assertEqual(config.study_area, "Quindío")
        self.assertEqual(config.class_labels, {1: "Bosque", 2: "No bosque"})
        self.assertEqual(config.ideam_legacy_intervals, ())
        self.assertEqual(
            config.mapbiomas_pattern,
            "mapbiomas_quindio_{year}.tif",
        )
        self.assertEqual(
            config.paths["processed"],
            PROJECT_ROOT / "datos" / "processed" / "recortes_quindio",
        )

    def test_resolves_paths_relative_to_base_dir(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            config_path = root / "config.json"
            _minimal_case(config_path)
            config = load_case_config(config_path)

            self.assertEqual(config.paths["processed"], root / "processed")
            self.assertEqual(config.paths["input"], root / "input")

    def test_rejects_duplicate_class_codes(self):
        with TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "config.json"
            _minimal_case(
                config_path,
                classes=[
                    {"code": 1, "label": "Bosque"},
                    {"code": 1, "label": "No bosque"},
                ],
            )

            with self.assertRaisesRegex(ValueError, "duplicado"):
                load_case_config(config_path)

    def test_rejects_pattern_without_year(self):
        with TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "config.json"
            _minimal_case(config_path)
            payload = json.loads(config_path.read_text(encoding="utf-8"))
            payload["file_patterns"] = {"mapbiomas": "mapbiomas_fijo.tif"}
            config_path.write_text(json.dumps(payload), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "year"):
                load_case_config(config_path)

    def test_rejects_missing_required_path(self):
        with TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "config.json"
            _minimal_case(
                config_path,
                paths={
                    "input": "input",
                    "mapbiomas": "input/mapbiomas",
                    "mapbiomas_historical": "input/mapbiomas_historical",
                    "mapbiomas_annual": "input/mapbiomas_annual",
                    "processed": "processed",
                },
            )

            with self.assertRaisesRegex(ValueError, "ideam"):
                load_case_config(config_path)

    def test_filename_pattern_captures_year(self):
        pattern = terrset_ca_markov.filename_pattern_regex(
            "cubierta_{year}.tif"
        )

        match = pattern.fullmatch("cubierta_2015.tif")

        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), "2015")
        self.assertIsNone(pattern.fullmatch("cubierta_2015_final.tif"))

    def test_discovers_ideam_annual_all_without_legacy(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            ideam_dir = root / "ideam"
            ideam_dir.mkdir()
            transform = from_origin(1_000, 2_000, 30, 30)
            for year, value in ((2014, 2), (2019, 1), (2024, 1)):
                with rasterio.open(
                    ideam_dir / f"ideam_tibu_{year}.tif",
                    "w",
                    driver="GTiff",
                    height=4,
                    width=4,
                    count=1,
                    dtype="uint8",
                    crs="EPSG:3116",
                    transform=transform,
                    nodata=0,
                ) as dataset:
                    dataset.write(
                        np.full((4, 4), value, dtype=np.uint8),
                        1,
                    )
            with (
                patch.object(terrset_ca_markov, "IDEAM_DIR", ideam_dir),
                patch.object(
                    terrset_ca_markov,
                    "PROCESSED_DIR",
                    root / "processed",
                ),
                patch.object(
                    terrset_ca_markov,
                    "IDEAM_LEGACY_INTERVALS",
                    (),
                ),
            ):
                jobs = terrset_ca_markov.discover_ideam_jobs(
                    period_filter="all"
                )

            self.assertEqual(
                [job.name for job in jobs],
                ["ideam_2014_2019", "ideam_2019_2024"],
            )
            self.assertEqual(jobs[0].validation_year, 2024)
            self.assertIsNone(jobs[1].validation_year)

    def test_apply_case_config_updates_engine_paths(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            config_path = root / "config.json"
            _minimal_case(config_path)
            config = load_case_config(config_path)
            original = {
                name: getattr(terrset_ca_markov, name)
                for name in (
                    "DATA_DIR",
                    "INPUT_DIR",
                    "PROCESSED_DIR",
                    "MAPBIOMAS_DIR",
                    "MAPBIOMAS_HISTORICAL_DIR",
                    "MAPBIOMAS_ANNUAL_DIR",
                    "IDEAM_DIR",
                    "IDEAM_FILENAMES",
                    "MAPBIOMAS_FILENAME_PATTERN",
                    "IDEAM_ANNUAL_FILENAME_PATTERN",
                    "IDEAM_CHANGE_FILENAME",
                    "IDEAM_LEGACY_INTERVALS",
                )
            }
            try:
                terrset_ca_markov.apply_case_config(config)
                self.assertEqual(terrset_ca_markov.PROCESSED_DIR, root / "processed")
                self.assertEqual(terrset_ca_markov.IDEAM_DIR, root / "input" / "ideam")
                self.assertEqual(
                    terrset_ca_markov.IDEAM_FILENAMES[2013],
                    "ideam_tibu_2013.tif",
                )
                self.assertEqual(terrset_ca_markov.IDEAM_LEGACY_INTERVALS, ())
            finally:
                for name, value in original.items():
                    setattr(terrset_ca_markov, name, value)


if __name__ == "__main__":
    unittest.main()
