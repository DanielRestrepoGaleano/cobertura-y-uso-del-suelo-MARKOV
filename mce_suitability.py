r"""Construye la superficie de idoneidad logística para un trabajo CA-MARKOV.

La idoneidad se calcula con la regresión logística de ``mce_weights.py``:
probabilidad de pérdida de bosque a partir de los drivers declarados en
``weights.json`` (vías, urbanos, ríos, borde forestal y pendiente en el caso
Tibú). Se escribe una imagen por clase (bosque = 1 - p, no bosque = p) y un
grupo ``.rgf`` para CA_MARKOV.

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
    configured = os.environ.get("GDAL_PROXIMITY")
    if configured:
        return configured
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


def build_features(job, edge_state, profile, weights, driver_dir, work_dir):
    driver_dir = Path(driver_dir)
    maxima = weights["max_distance_m"]
    drivers = weights["drivers"]
    driver_types = weights.get("driver_types")
    if not isinstance(driver_types, dict):
        driver_types = {
            name: (
                "slope"
                if name == "slope"
                else "edge"
                if name == "edge_2014"
                else "distance"
            )
            for name in drivers
        }

    edge_driver = weights.get("edge_driver") or next(
        (
            name
            for name in drivers
            if driver_types.get(name) == "edge"
        ),
        None,
    )
    edge_distance = None
    if edge_driver is not None:
        edge_distance = _edge_distance(
            job,
            edge_state,
            profile,
            driver_dir,
            work_dir,
        )

    slope_file = weights.get("slope_file", "slope.tif")
    columns = []
    for name in drivers:
        kind = driver_types.get(name, "distance")
        if kind == "slope":
            slope = _read(driver_dir / slope_file).astype(np.float32)
            slope[slope < 0] = 0.0
            columns.append(slope)
        elif kind == "edge":
            if edge_distance is None:
                raise ValueError(
                    f"El driver de borde {name} no tiene distancia calculada."
                )
            maximum = maxima.get(name) or maxima.get("edge_2014")
            if maximum is None:
                raise ValueError(
                    f"Falta max_distance_m para el driver de borde {name}."
                )
            columns.append(_proximity(edge_distance, maximum))
        elif kind == "distance":
            if name not in maxima:
                raise ValueError(
                    f"Falta max_distance_m para el driver {name}."
                )
            distance = _read(driver_dir / f"{name}_dist.tif")
            columns.append(_proximity(distance, maxima[name]))
        else:
            raise ValueError(
                f"Tipo de driver desconocido para {name}: {kind}."
            )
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
    edge_state_path = Path(job.work_dir) / job.map_t2
    with rasterio.open(edge_state_path) as dataset:
        edge_state = dataset.read(1)
        profile = dataset.profile.copy()

    features = build_features(
        job,
        edge_state,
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
        "edge_method": "computed from job t2 (projection start)",
        "training_source": weights.get("derived_from"),
        "notes": (
            "Suitability fija entrenada con MapBiomas; el borde se recalcula "
            "para el mapa de inicio de la proyección (t2) de cada fuente."
        ),
    }
    (Path(job.work_dir) / "mce_suitability.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return import_group(idrisi, job.work_dir, forest_tif, nonforest_tif)
