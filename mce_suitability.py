r"""Construye la superficie de idoneidad logística para un trabajo CA-MARKOV.

La idoneidad se calcula con la regresión logística de ``mce_weights.py``:
probabilidad de pérdida de bosque a partir de vías, urbanos, ríos, borde
forestal y pendiente. Se escribe una imagen por clase (bosque = 1 - p,
no bosque = p) y un grupo ``.rgf`` para CA_MARKOV.

La probabilidad se entrena con MapBiomas 2014->2019 y se mantiene fija para
ambas fuentes; solo cambia la distancia al borde según el mapa inicial de cada
trabajo.

Uso interno desde ``terrset_ca_markov.py --mce``. Requiere TerrSet/COM para
importar las imágenes a IDRISI.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import rasterio

DEFAULT_WEIGHTS = (
    Path(__file__).resolve().parent
    / "datos"
    / "processed"
    / "recortes_tibu"
    / "mce"
    / "weights.json"
)
DEFAULT_DRIVERS = (
    Path(__file__).resolve().parent
    / "datos"
    / "processed"
    / "recortes_tibu"
    / "mce"
    / "drivers"
)
QGIS_PROXIMITY = (
    Path(r"C:\Program Files\QGIS 4.2.2")
    / "apps"
    / "Python312"
    / "Scripts"
    / "gdal_proximity.exe"
)


def load_weights(path=DEFAULT_WEIGHTS):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read(path):
    with rasterio.open(path) as dataset:
        return dataset.read(1)


def _write_uint8(path, values, profile):
    output_profile = profile.copy()
    for key in ("blockxsize", "blockysize", "tiled", "compress"):
        output_profile.pop(key, None)
    output_profile.update(
        driver="GTiff",
        dtype="uint8",
        count=1,
        nodata=0,
        compress="LZW",
        tiled=False,
    )
    with rasterio.open(path, "w", **output_profile) as dataset:
        dataset.write(values.astype(np.uint8), 1)


def _proximity(distance_pixels, maximum_distance):
    distance_m = distance_pixels.astype(np.float32) * 30.0
    return (
        255.0 * (1.0 - np.clip(distance_m / maximum_distance, 0.0, 1.0))
    ).astype(np.float32)


def _proximity_executable():
    executable = shutil.which("gdal_proximity")
    if executable:
        return executable
    if QGIS_PROXIMITY.is_file():
        return str(QGIS_PROXIMITY)
    raise FileNotFoundError(
        "No se encontró gdal_proximity. Instala GDAL/QGIS o define "
        "GDAL_PROXIMITY en el PATH."
    )


def _forest_edge(t1):
    forest = t1 == 1
    padded = np.pad(forest, 1, constant_values=False)
    interior = (
        padded[:-2, 1:-1]
        & padded[2:, 1:-1]
        & padded[1:-1, :-2]
        & padded[1:-1, 2:]
    )
    return (forest & ~interior).astype(np.uint8)


def _edge_distance(job, t1, profile, driver_dir, work_dir):
    path = Path(job.map_t1).name
    if job.name.startswith("mapbiomas_") and "2014" in path:
        return _read(Path(driver_dir) / "edge_2014_dist.tif")

    edge_path = Path(work_dir) / "mce_edge.tif"
    distance_path = Path(work_dir) / "mce_edge_dist.tif"
    _write_uint8(edge_path, _forest_edge(t1), profile)
    for stale in (distance_path,):
        if stale.exists():
            stale.unlink()
    subprocess.run(
        [
            _proximity_executable(),
            str(edge_path),
            str(distance_path),
            "-distunits",
            "PIXEL",
        ],
        check=True,
    )
    return _read(distance_path)


def build_features(job, t1, profile, weights, driver_dir, work_dir):
    driver_dir = Path(driver_dir)
    maxima = weights["max_distance_m"]
    columns = []
    for name in ("roads", "urban", "hydro"):
        distance = _read(driver_dir / f"{name}_dist.tif")
        columns.append(_proximity(distance, maxima[name]))
    edge_distance = _edge_distance(job, t1, profile, driver_dir, work_dir)
    columns.append(_proximity(edge_distance, maxima["edge_2014"]))
    slope = _read(driver_dir / "slope.tif").astype(np.float32)
    slope[slope < 0] = 0.0
    columns.append(slope)
    return np.stack(columns, axis=-1)


def probability(features, weights):
    mean = np.asarray(weights["standardization"]["mean"], dtype=np.float32)
    deviation = np.asarray(
        weights["standardization"]["std"],
        dtype=np.float32,
    )
    coefficients = np.asarray(
        [weights["coefficients"][name] for name in weights["drivers"]],
        dtype=np.float32,
    )
    standardized = (features - mean) / deviation
    eta = weights["intercept"] + standardized @ coefficients
    return 1.0 / (1.0 + np.exp(-np.clip(eta, -30.0, 30.0)))


def import_group(idrisi, work_dir, forest_tif, nonforest_tif):
    from terrset_ca_markov import run_module, validate_idrisi_output

    work_dir = Path(work_dir)
    idrisi.SetWorkingDir(str(work_dir.resolve()) + os.sep)
    for source in (forest_tif, nonforest_tif):
        source = Path(source)
        target = source.with_suffix(".rst")
        for stale in (target, target.with_suffix(".rdc"), target.with_suffix(".ref")):
            if stale.exists():
                stale.unlink()
        run_module(
            idrisi,
            "GEOTIFF",
            f"1*{source.name}*{target.name}",
        )
        validate_idrisi_output(target, "GEOTIFF")
    group = work_dir / "mce_suitability.rgf"
    group.write_text(
        "2\nmce_forest\nmce_nonforest\n",
        encoding="ascii",
    )
    return group.name


def build_suitability_group(
    idrisi,
    job,
    weights_path=DEFAULT_WEIGHTS,
    driver_dir=DEFAULT_DRIVERS,
):
    weights = load_weights(weights_path)
    t1_path = Path(job.work_dir) / job.map_t1
    with rasterio.open(t1_path) as dataset:
        t1 = dataset.read(1)
        profile = dataset.profile.copy()

    features = build_features(
        job,
        t1,
        profile,
        weights,
        driver_dir,
        job.work_dir,
    )
    loss_probability = probability(features, weights)
    forest = np.clip((1.0 - loss_probability) * 255.0, 1, 255)
    nonforest = np.clip(loss_probability * 255.0, 1, 255)

    forest_tif = Path(job.work_dir) / "mce_forest.tif"
    nonforest_tif = Path(job.work_dir) / "mce_nonforest.tif"
    _write_uint8(forest_tif, forest, profile)
    _write_uint8(nonforest_tif, nonforest, profile)

    summary = {
        "mode": "logistic_suitability",
        "weights": str(Path(weights_path).resolve()),
        "drivers": weights["drivers"],
        "source": "MapBiomas 2014->2019",
        "forest_mean": float(forest.mean()),
        "nonforest_mean": float(nonforest.mean()),
        "edge_method": (
            "precomputed edge_2014_dist"
            if job.name.startswith("mapbiomas_")
            else "computed from job t1"
        ),
        "notes": (
            "Suitability fija entrenada con MapBiomas; el borde se recalcula "
            "para el mapa inicial de cada fuente."
        ),
    }
    (Path(job.work_dir) / "mce_suitability.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return import_group(idrisi, job.work_dir, forest_tif, nonforest_tif)
