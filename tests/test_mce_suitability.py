import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import rasterio
from rasterio.transform import from_origin

from mce_suitability import (
    _forest_edge,
    _proximity,
    _write_uint8,
    build_features,
    probability,
)


class SuitabilityTests(unittest.TestCase):
    def test_probability_uses_standardized_coefficients(self):
        weights = {
            "drivers": ["x"],
            "intercept": 0.0,
            "standardization": {"mean": [0.0], "std": [1.0]},
            "coefficients": {"x": 1.0},
        }
        features = np.array([[0.0], [1.0]], dtype=np.float32)

        result = probability(features, weights)

        self.assertAlmostEqual(float(result[0]), 0.5, places=6)
        self.assertAlmostEqual(float(result[1]), 0.7310586, places=5)

    def test_forest_edge_marks_only_boundary_cells(self):
        forest = np.ones((3, 3), dtype=np.uint8)

        edge = _forest_edge(forest)

        self.assertEqual(int(edge.sum()), 8)
        self.assertEqual(int(edge[1, 1]), 0)
        self.assertEqual(int(edge[0, 0]), 1)

    def test_proximity_is_255_at_feature_and_zero_at_maximum(self):
        distances = np.array([[0, 1, 2]], dtype=np.float32)

        values = _proximity(distances, maximum_distance=60.0)

        self.assertAlmostEqual(float(values[0, 0]), 255.0, places=3)
        self.assertAlmostEqual(float(values[0, 1]), 127.5, places=3)
        self.assertAlmostEqual(float(values[0, 2]), 0.0, places=3)

    def test_write_uint8_ignores_invalid_rst_block_sizes(self):
        profile = {
            "driver": "RST",
            "width": 4,
            "height": 4,
            "count": 1,
            "dtype": "uint8",
            "crs": "EPSG:3116",
            "transform": from_origin(1_000, 2_000, 30, 30),
            "tiled": True,
            "blockxsize": 4,
            "blockysize": 4,
        }
        with TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "edge.tif"

            _write_uint8(path, np.ones((4, 4), dtype=np.uint8), profile)

            with rasterio.open(path) as dataset:
                self.assertEqual(dataset.driver, "GTiff")
                self.assertEqual(dataset.read(1).sum(), 16)

    def test_build_features_uses_declared_driver_types(self):
        with TemporaryDirectory() as temporary_directory:
            driver_dir = Path(temporary_directory)
            transform = from_origin(1_000, 2_000, 30, 30)
            for name, values in (
                ("roads_dist", np.zeros((4, 4), dtype=np.float32)),
                ("slope", np.full((4, 4), 10.0, dtype=np.float32)),
            ):
                with rasterio.open(
                    driver_dir / f"{name}.tif",
                    "w",
                    driver="GTiff",
                    height=4,
                    width=4,
                    count=1,
                    dtype="float32",
                    crs="EPSG:3116",
                    transform=transform,
                ) as dataset:
                    dataset.write(values, 1)
            weights = {
                "drivers": ["roads", "edge_2014", "slope"],
                "driver_types": {
                    "roads": "distance",
                    "edge_2014": "edge",
                    "slope": "slope",
                },
                "edge_driver": "edge_2014",
                "max_distance_m": {"roads": 300.0, "edge_2014": 300.0},
                "standardization": {"mean": [0.0] * 3, "std": [1.0] * 3},
                "coefficients": {
                    "roads": 1.0,
                    "edge_2014": 1.0,
                    "slope": 1.0,
                },
            }
            job = SimpleNamespace(map_t1="t1.rst")

            with patch(
                "mce_suitability._edge_distance",
                return_value=np.zeros((4, 4), dtype=np.float32),
            ):
                features = build_features(
                    job,
                    np.ones((4, 4), dtype=np.uint8),
                    {},
                    weights,
                    driver_dir,
                    driver_dir,
                )

            self.assertEqual(features.shape, (4, 4, 3))
            self.assertAlmostEqual(float(features[0, 0, 0]), 255.0, places=3)
            self.assertAlmostEqual(float(features[0, 0, 1]), 255.0, places=3)
            self.assertAlmostEqual(float(features[0, 0, 2]), 10.0, places=3)


if __name__ == "__main__":
    unittest.main()
