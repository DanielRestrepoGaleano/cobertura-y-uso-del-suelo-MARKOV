import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio
from rasterio.transform import from_origin

from summarize_calibration import (
    _class_rgb,
    _generate_maps,
    _matrix_html,
    _write_png,
    build_report,
    collect_results,
)


class CalibrationSummaryTests(unittest.TestCase):
    def write_json(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def create_run(self, root, label, interval, validation_year, model_accuracy):
        job_name = f"mapbiomas_forest_{interval}"
        job_dir = root / label / job_name
        self.write_json(
            job_dir / "experiment.json",
            {
                "run_label": label,
                "job": job_name,
                "interval": [int(year) for year in interval.split("_")],
                "validation_year": validation_year,
                "parameters": {
                    "proportional_error": 0.15,
                    "ca_iterations": 10,
                    "ca_filter_type": 1,
                },
            },
        )
        self.write_json(
            job_dir / "validation" / "projection_vs_observed" / "summary.json",
            {
                "valid_pixels": 100,
                "overall_accuracy_percent": model_accuracy,
                "change_metrics": {"figure_of_merit_percent": 5.0},
                "class_metrics": [
                    {"code": 1, "f1_percent": 80.0},
                    {"code": 2, "f1_percent": 75.0},
                ],
            },
        )
        self.write_json(
            job_dir / "validation" / "persistence_vs_observed" / "summary.json",
            {"overall_accuracy_percent": 85.0},
        )
        return job_dir

    def test_builds_report_and_marks_2023_as_holdout(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "runs"
            self.create_run(root, "baseline", "2008_2013", 2018, 82.0)
            self.create_run(root, "candidate", "2013_2018", 2023, 83.0)
            output_dir = Path(temporary_directory) / "report"

            results = collect_results(root)
            html_path, csv_path = build_report(root, output_dir)

            self.assertEqual(len(results), 2)
            self.assertEqual(results[0]["evaluation_role"], "Calibración")
            holdout = next(
                row for row in results if row["validation_year"] == 2023
            )
            self.assertEqual(holdout["evaluation_role"], "Holdout 2023")
            self.assertEqual(holdout["accuracy_delta_percent_points"], -2.0)
            self.assertTrue(html_path.is_file())
            self.assertTrue(csv_path.is_file())
            self.assertTrue(
                (output_dir / "calibration_accuracy.svg").is_file()
            )
            self.assertTrue((output_dir / "calibration_fom.svg").is_file())
            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn("FoM mide el acuerdo en los cambios", html_text)
            self.assertIn("Holdout 2023", html_text)
            with csv_path.open(encoding="utf-8-sig", newline="") as source:
                rows = list(csv.DictReader(source))
            self.assertEqual(rows[1]["evaluation_role"], "Holdout 2023")

    def test_marks_2024_as_holdout(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "runs"
            self.create_run(root, "anual", "2014_2019", 2024, 80.0)

            results = collect_results(root)

            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]["evaluation_role"], "Holdout 2024")

    def test_requires_persistence_report_for_fair_comparison(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            job_dir = self.create_run(
                root,
                "incomplete",
                "2008_2013",
                2018,
                82.0,
            )
            (job_dir / "validation" / "persistence_vs_observed" / "summary.json").unlink()

            with self.assertRaisesRegex(FileNotFoundError, "persistencia"):
                collect_results(root)

    def test_reports_when_no_completed_calibration_runs_exist(self):
        with TemporaryDirectory() as temporary_directory:
            with self.assertRaisesRegex(FileNotFoundError, "No se encontraron"):
                collect_results(temporary_directory)

    def test_includes_existing_projection_and_persistence_reports(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            self.write_json(
                root
                / "validacion_mapbiomas_binario_2008_2013_vs_2018"
                / "summary.json",
                {
                    "valid_pixels": 100,
                    "overall_accuracy_percent": 83.0,
                    "change_metrics": {"figure_of_merit_percent": 6.0},
                    "class_metrics": [
                        {"code": 1, "f1_percent": 81.0},
                        {"code": 2, "f1_percent": 78.0},
                    ],
                },
            )
            self.write_json(
                root
                / "validacion_mapbiomas_persistencia_2013_vs_2018"
                / "summary.json",
                {"overall_accuracy_percent": 87.0},
            )

            results = collect_results(root)

            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]["run_label"], "parámetros actuales")
            self.assertEqual(results[0]["interval"], "2008_2013")
            self.assertAlmostEqual(
                results[0]["accuracy_delta_percent_points"],
                -4.0,
            )


    def test_class_colors_map_codes(self):
        values = np.array([[0, 1], [2, 255]], dtype=np.uint8)

        rgb = _class_rgb(values)

        self.assertEqual(tuple(rgb[0, 0]), (238, 238, 238))
        self.assertEqual(tuple(rgb[0, 1]), (46, 125, 50))
        self.assertEqual(tuple(rgb[1, 0]), (214, 196, 168))
        self.assertEqual(tuple(rgb[1, 1]), (200, 200, 200))

    def test_class_colors_accept_configured_hex_colors(self):
        values = np.array([[1, 2]], dtype=np.uint8)

        rgb = _class_rgb(values, {1: "#123456", 2: "#abcdef"})

        self.assertEqual(tuple(rgb[0, 0]), (18, 52, 86))
        self.assertEqual(tuple(rgb[0, 1]), (171, 205, 239))

    def test_write_png_roundtrip(self):
        with TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "map.png"
            rgb = np.array(
                [
                    [[255, 0, 0], [0, 255, 0]],
                    [[0, 0, 255], [10, 20, 30]],
                ],
                dtype=np.uint8,
            )

            _write_png(path, rgb)

            with rasterio.open(path) as dataset:
                self.assertEqual(dataset.count, 3)
                data = dataset.read()
            np.testing.assert_array_equal(data, rgb.transpose(2, 0, 1))

    def test_matrix_html_contains_counts_and_labels(self):
        result = {
            "source": "IDEAM",
            "interval": "2014_2019",
            "validation_year": 2024,
            "evaluation_role": "Holdout 2024",
            "confusion_matrix": {
                "class_codes": [1, 2],
                "values": [[5, 1], [2, 7]],
            },
            "class_metrics": [
                {
                    "code": 1,
                    "label": "Bosque",
                    "reference_pixels": 6,
                    "predicted_pixels": 7,
                    "precision_percent": 71.4,
                    "recall_percent": 83.3,
                    "f1_percent": 77.0,
                },
                {
                    "code": 2,
                    "label": "No bosque",
                    "reference_pixels": 9,
                    "predicted_pixels": 8,
                    "precision_percent": 87.5,
                    "recall_percent": 77.8,
                    "f1_percent": 82.0,
                },
            ],
        }

        content = _matrix_html([result])

        for expected in (
            "Obs Bosque",
            "Pred No bosque",
            "5",
            "7",
            "Precisión",
            "No bosque",
        ):
            self.assertIn(expected, content)

    def test_generate_maps_from_synthetic_rasters(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            transform = from_origin(1_000, 2_000, 30, 30)
            prediction = np.array(
                [
                    [1, 1, 2, 2],
                    [1, 2, 2, 2],
                    [1, 1, 2, 2],
                    [0, 1, 2, 0],
                ],
                dtype=np.uint8,
            )
            reference = np.array(
                [
                    [1, 1, 2, 2],
                    [1, 1, 2, 2],
                    [2, 1, 2, 2],
                    [0, 1, 2, 0],
                ],
                dtype=np.uint8,
            )
            disagreement = np.where(prediction == reference, 0, 1).astype(
                np.uint8
            )
            disagreement[(prediction == 0) | (reference == 0)] = 255

            def write_raster(name, values):
                with rasterio.open(
                    root / name,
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
                    dataset.write(values, 1)

            write_raster("prediction.tif", prediction)
            write_raster("reference.tif", reference)
            write_raster("baseline.tif", reference)
            write_raster("disagreement.tif", disagreement)

            result = {
                "source": "Test",
                "interval": "2010_2015",
                "run_label": "synthetic",
                "evaluation_role": "Calibración",
                "validation_year": 2020,
                "prediction": str(root / "prediction.tif"),
                "reference": str(root / "reference.tif"),
                "baseline": str(root / "baseline.tif"),
                "disagreement_map": str(root / "disagreement.tif"),
            }

            _generate_maps([result], root / "report")

            self.assertEqual(
                set(result["maps"]),
                {
                    "projection",
                    "reference",
                    "baseline",
                    "disagreement",
                    "pair",
                },
            )
            for relative_path in result["maps"].values():
                self.assertTrue((root / "report" / relative_path).is_file())

    def test_build_report_uses_configured_class_labels(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "runs"
            self.create_run(root, "baseline", "2010_2015", 2020, 80.0)
            output = Path(temporary_directory) / "report"

            build_report(
                root,
                output,
                class_labels={1: "Forest", 2: "Nonforest"},
            )

            content = (output / "index.html").read_text(encoding="utf-8")
            self.assertIn("F1 Forest", content)
            self.assertIn("F1 Nonforest", content)

    def test_build_report_is_reproducible(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "runs"
            self.create_run(root, "baseline", "2010_2015", 2020, 80.0)
            first = Path(temporary_directory) / "first"
            second = Path(temporary_directory) / "second"

            build_report(root, first)
            build_report(root, second)

            for name in ("calibration_summary.csv", "index.html"):
                self.assertEqual(
                    (first / name).read_bytes(),
                    (second / name).read_bytes(),
                )


if __name__ == "__main__":
    unittest.main()
