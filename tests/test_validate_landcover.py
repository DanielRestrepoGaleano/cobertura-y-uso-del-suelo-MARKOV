import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio
from rasterio.transform import from_origin

from validate_landcover import validate_maps


class LandCoverValidationTests(unittest.TestCase):
    def write_raster(self, path, values, transform=None):
        values = np.asarray(values, dtype=np.uint8)
        with rasterio.open(
            path,
            "w",
            driver="GTiff",
            height=values.shape[0],
            width=values.shape[1],
            count=1,
            dtype="uint8",
            crs="EPSG:3116",
            transform=transform or from_origin(1_000, 2_000, 30, 30),
            nodata=255,
        ) as dataset:
            dataset.write(values, 1)

    def test_computes_metrics_excluding_background_and_writes_outputs(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            prediction_path = root / "prediction.tif"
            reference_path = root / "reference.tif"
            output_dir = root / "report"
            self.write_raster(
                prediction_path,
                [[1, 1, 2], [2, 0, 1]],
            )
            self.write_raster(
                reference_path,
                [[1, 2, 2], [1, 0, 2]],
            )

            report = validate_maps(
                prediction_path,
                reference_path,
                output_dir,
                excluded_values=(0,),
                class_labels={1: "Bosque", 2: "No bosque"},
                write_error_map=True,
                write_class_pair_map=True,
            )

            self.assertEqual(report["valid_pixels"], 5)
            self.assertAlmostEqual(report["overall_accuracy_percent"], 40.0)
            self.assertAlmostEqual(
                report["quantity_disagreement_percent"],
                20.0,
            )
            self.assertAlmostEqual(
                report["allocation_disagreement_percent"],
                40.0,
            )
            self.assertEqual(
                report["confusion_matrix"]["values"],
                [[1, 1], [2, 1]],
            )
            self.assertEqual(
                report["class_metrics"][0]["label"],
                "Bosque",
            )
            self.assertTrue((output_dir / "summary.json").is_file())
            self.assertTrue((output_dir / "confusion_matrix.csv").is_file())
            self.assertTrue((output_dir / "class_metrics.csv").is_file())

            with (output_dir / "summary.json").open(encoding="utf-8") as file:
                saved_report = json.load(file)
            self.assertEqual(saved_report["valid_pixels"], 5)

            with (output_dir / "confusion_matrix.csv").open(
                encoding="utf-8-sig",
                newline="",
            ) as file:
                rows = list(csv.reader(file))
            self.assertEqual(rows[1], ["1", "1", "1"])
            self.assertEqual(rows[2], ["2", "2", "1"])

            with rasterio.open(output_dir / "disagreement_map.tif") as dataset:
                disagreement = dataset.read(1)
                self.assertEqual(dataset.nodata, 255)
            np.testing.assert_array_equal(
                disagreement,
                [[0, 1, 0], [1, 255, 1]],
            )

            with rasterio.open(output_dir / "class_pair_map.tif") as dataset:
                pair_map = dataset.read(1)
                self.assertEqual(dataset.nodata, 0)
            np.testing.assert_array_equal(
                pair_map,
                [[1, 3, 4], [2, 0, 3]],
            )
            with (output_dir / "class_pair_legend.csv").open(
                encoding="utf-8-sig",
                newline="",
            ) as file:
                pair_legend = list(csv.DictReader(file))
            self.assertEqual(
                [
                    (
                        row["reference_code"],
                        row["prediction_code"],
                        row["pixel_count"],
                        row["agreement"],
                    )
                    for row in pair_legend
                ],
                [
                    ("1", "1", "1", "True"),
                    ("1", "2", "1", "False"),
                    ("2", "1", "2", "False"),
                    ("2", "2", "1", "True"),
                ],
            )

    def test_calculates_change_figure_of_merit_with_baseline(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            prediction_path = root / "prediction.tif"
            reference_path = root / "reference.tif"
            baseline_path = root / "baseline.tif"
            self.write_raster(
                prediction_path,
                [[1, 1, 2], [2, 0, 1]],
            )
            self.write_raster(
                reference_path,
                [[1, 2, 2], [1, 0, 2]],
            )
            self.write_raster(
                baseline_path,
                [[1, 1, 1], [1, 0, 1]],
            )

            report = validate_maps(
                prediction_path,
                reference_path,
                root / "report",
                baseline_path=baseline_path,
                excluded_values=(0,),
            )

            self.assertEqual(report["change_metrics"]["hits"], 1)
            self.assertEqual(report["change_metrics"]["false_alarms"], 1)
            self.assertEqual(report["change_metrics"]["missed_changes"], 2)
            self.assertAlmostEqual(
                report["change_metrics"]["figure_of_merit_percent"],
                25.0,
            )

    def test_rejects_rasters_with_different_grids(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            prediction_path = root / "prediction.tif"
            reference_path = root / "reference.tif"
            self.write_raster(prediction_path, [[1, 2]])
            self.write_raster(
                reference_path,
                [[1, 2]],
                transform=from_origin(1_030, 2_000, 30, 30),
            )

            with self.assertRaisesRegex(ValueError, "transformaciones"):
                validate_maps(
                    prediction_path,
                    reference_path,
                    root / "report",
                )

    def test_excludes_nodata_declared_in_raster_metadata(self):
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            prediction_path = root / "prediction.tif"
            reference_path = root / "reference.tif"
            self.write_raster(prediction_path, [[1, 255]])
            self.write_raster(reference_path, [[2, 255]])

            report = validate_maps(
                prediction_path,
                reference_path,
                root / "report",
            )

            self.assertEqual(report["valid_pixels"], 1)
            self.assertEqual(report["excluded_pixels"], 1)
            self.assertEqual(report["nodata_values"]["prediction"], 255.0)


if __name__ == "__main__":
    unittest.main()
