import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio
from rasterio.transform import from_origin

from mce_suitability import _forest_edge, _proximity, _write_uint8, probability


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


if __name__ == "__main__":
    unittest.main()
