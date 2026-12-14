r"""Deriva pesos MCE a partir de transiciones observadas.

Ajusta una regresión logística de la pérdida de bosque 2014->2019 (MapBiomas)
sobre cinco drivers: vías, urbanos, ríos, borde forestal 2014 y pendiente
Copernicus. Los coeficientes estandarizados se normalizan como pesos para la
superficie de presión del MCE.

Sin áreas protegidas (no están en el MGN).

Uso:
    .\.venv\Scripts\python.exe mce_weights.py
"""

import argparse
import json
from pathlib import Path

import numpy as np
import rasterio

PROJECT_ROOT = Path(__file__).resolve().parent
DRIVER_DIR = (
    PROJECT_ROOT / "datos" / "processed" / "recortes_tibu" / "mce" / "drivers"
)
OUTPUT_PATH = (
    PROJECT_ROOT / "datos" / "processed" / "recortes_tibu" / "mce" / "weights.json"
)
MAPBIOMAS_DIR = PROJECT_ROOT / "datos" / "input" / "mapbiomas_2014_2024"
MAPBIOMAS_PATTERN = "mapbiomas_tibu_{year}.tif"
DISTANCE_DRIVERS = ("roads", "urban", "hydro", "edge_2014")
DRIVERS = (*DISTANCE_DRIVERS, "slope")
DRIVER_TYPES = {
    "roads": "distance",
    "urban": "distance",
    "hydro": "distance",
    "edge_2014": "edge",
    "slope": "slope",
}
EDGE_DRIVER = "edge_2014"
SAMPLE_SIZE = 300_000
VALIDATION_SAMPLE_SIZE = 150_000
RANDOM_SEED = 42


def _read(path):
    with rasterio.open(path) as dataset:
        return dataset.read(1)


def _proximity(distance_pixels, maximum_distance):
    distance_m = distance_pixels.astype(np.float32) * 30.0
    values = 255.0 * (1.0 - np.clip(distance_m / maximum_distance, 0.0, 1.0))
    return values.astype(np.float32)


def _driver_maxima(forest_mask):
    maxima = {}
    for name in DISTANCE_DRIVERS:
        values = _read(DRIVER_DIR / f"{name}_dist.tif")
        sample = values[forest_mask & (values > 0)]
        maxima[name] = float(np.percentile(sample, 99) * 30.0)
    return maxima


def _fit_logistic(features, target, iterations=50):
    design = np.column_stack([np.ones(features.shape[0]), features])
    beta = np.zeros(design.shape[1])
    for _ in range(iterations):
        eta = np.clip(design @ beta, -30.0, 30.0)
        probability = 1.0 / (1.0 + np.exp(-eta))
        weights = np.clip(probability * (1.0 - probability), 1e-8, None)
        hessian = design.T @ (weights[:, None] * design)
        gradient = design.T @ (target - probability)
        hessian += np.eye(hessian.shape[0]) * 1e-6
        delta = np.linalg.solve(hessian, gradient)
        beta += delta
        if np.linalg.norm(delta) < 1e-6:
            break
    return beta


def _auc(scores, target):
    order = np.argsort(scores)
    ranks = np.empty_like(order, dtype=np.float64)
    ranks[order] = np.arange(1, scores.size + 1)
    positives = int(target.sum())
    negatives = scores.size - positives
    if positives == 0 or negatives == 0:
        return None
    return float(
        (ranks[target == 1].sum() - positives * (positives + 1) / 2)
        / (positives * negatives)
    )


def _find_mapbiomas(directories, pattern, year):
    filename = pattern.format(year=year)
    for directory in directories:
        path = Path(directory) / filename
        if path.is_file():
            return path
    raise FileNotFoundError(
        "No se encontró el mapa MapBiomas "
        f"{filename} en {', '.join(str(path) for path in directories)}."
    )


def main():
    global DRIVER_DIR, OUTPUT_PATH
    global DISTANCE_DRIVERS, DRIVERS, DRIVER_TYPES, EDGE_DRIVER
    parser = argparse.ArgumentParser(
        description="Deriva pesos MCE para un caso a partir de MapBiomas."
    )
    parser.add_argument(
        "--mapbiomas-dir",
        type=Path,
        action="append",
        default=None,
        help=(
            "Carpeta con los GeoTIFF MapBiomas del caso; puede repetirse "
            "para combinar series histórica y anual."
        ),
    )
    parser.add_argument(
        "--mapbiomas-pattern",
        default=MAPBIOMAS_PATTERN,
        help="Patrón de nombres MapBiomas con {year}.",
    )
    parser.add_argument(
        "--driver-dir",
        type=Path,
        default=DRIVER_DIR,
        help="Carpeta con drivers {name}_dist.tif, edge_2014_dist.tif y slope.tif.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=OUTPUT_PATH,
        help="Ruta del weights.json de salida.",
    )
    parser.add_argument(
        "--edge-driver",
        default="edge_2014",
        help="Nombre del driver de borde de entrenamiento.",
    )
    parser.add_argument(
        "--validation-edge-driver",
        default="edge_2019",
        help="Nombre del driver de borde para la validación externa.",
    )
    parser.add_argument("--start-year", type=int, default=2014)
    parser.add_argument("--end-year", type=int, default=2019)
    parser.add_argument("--validation-year", type=int, default=2024)
    args = parser.parse_args()

    DRIVER_DIR = args.driver_dir
    OUTPUT_PATH = args.output
    EDGE_DRIVER = args.edge_driver
    DISTANCE_DRIVERS = ("roads", "urban", "hydro", EDGE_DRIVER)
    DRIVERS = (*DISTANCE_DRIVERS, "slope")
    DRIVER_TYPES = {
        "roads": "distance",
        "urban": "distance",
        "hydro": "distance",
        EDGE_DRIVER: "edge",
        "slope": "slope",
    }
    mapbiomas_dirs = args.mapbiomas_dir or [MAPBIOMAS_DIR]
    pattern = args.mapbiomas_pattern

    first = _read(
        _find_mapbiomas(mapbiomas_dirs, pattern, args.start_year)
    )
    second = _read(
        _find_mapbiomas(mapbiomas_dirs, pattern, args.end_year)
    )
    valid = (
        (first == 3)
        & (second != 0)
        & (second != 255)
    )
    forest_index = np.flatnonzero(valid)
    response = np.where(second[valid] == 3, 0, 1).astype(np.float64)

    rng = np.random.default_rng(RANDOM_SEED)
    if forest_index.size > SAMPLE_SIZE:
        positions = rng.choice(forest_index.size, SAMPLE_SIZE, replace=False)
        forest_index = forest_index[positions]
        response = response[positions]

    maxima = _driver_maxima(first == 3)
    features_all = _build_features(first.shape, maxima, EDGE_DRIVER)
    features_raw = features_all.reshape(-1, features_all.shape[-1])[forest_index]
    target = response

    mean = features_raw.mean(axis=0)
    deviation = features_raw.std(axis=0)
    deviation[deviation == 0] = 1.0
    features = (features_raw - mean) / deviation

    beta = _fit_logistic(features, target)
    scores = np.column_stack([np.ones(features.shape[0]), features]) @ beta

    rng = np.random.default_rng(RANDOM_SEED + 1)
    holdout = rng.random(features.shape[0]) < 0.2
    auc_holdout = _auc(scores[holdout], target[holdout])

    coefficients = beta[1:]
    positive = np.clip(coefficients, 0.0, None)
    if positive.sum() == 0:
        positive = np.abs(coefficients)
    weights = positive / positive.sum()

    # Validación externa: pérdida del período siguiente con los mismos pesos.
    third = _read(
        _find_mapbiomas(mapbiomas_dirs, pattern, args.validation_year)
    )
    valid_2019 = (second == 3) & (third != 0) & (third != 255)
    index_2019 = np.flatnonzero(valid_2019)
    response_2019 = np.where(third[valid_2019] == 3, 0, 1).astype(np.float64)
    if index_2019.size > VALIDATION_SAMPLE_SIZE:
        positions = rng.choice(
            index_2019.size,
            VALIDATION_SAMPLE_SIZE,
            replace=False,
        )
        index_2019 = index_2019[positions]
        response_2019 = response_2019[positions]
    features_2019 = _build_features(
        second.shape,
        maxima,
        args.validation_edge_driver,
    )
    features_2019 = features_2019.reshape(-1, features_2019.shape[-1])[index_2019]
    features_2019 = (features_2019 - mean) / deviation
    scores_2019 = (
        np.column_stack([np.ones(features_2019.shape[0]), features_2019]) @ beta
    )
    auc_external = _auc(scores_2019, response_2019)

    payload = {
        "derived_from": (
            f"MapBiomas {args.start_year}->{args.end_year} forest loss"
        ),
        "drivers": list(DRIVERS),
        "driver_types": DRIVER_TYPES,
        "edge_driver": EDGE_DRIVER,
        "max_distance_m": maxima,
        "standardization": {
            "mean": mean.tolist(),
            "std": deviation.tolist(),
        },
        "coefficients": {
            name: float(value)
            for name, value in zip(DRIVERS, coefficients)
        },
        "intercept": float(beta[0]),
        "weights": {
            name: float(value)
            for name, value in zip(DRIVERS, weights)
        },
        "auc_holdout": auc_holdout,
        "auc_external": auc_external,
        "sample_size": int(forest_index.size),
        "validation_sample_size": int(index_2019.size),
        "loss_rate": float(target.mean()),
        "notes": (
            "Pendiente: Copernicus DEM GLO-30, pendiente Horn en %. "
            "Sin PNN/resguardo (no están en el MGN). Los pesos se normalizan "
            "con la parte positiva de los coeficientes estandarizados."
        ),
    }
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _build_features(shape, maxima, edge_name):
    columns = []
    for name in DISTANCE_DRIVERS:
        if name == EDGE_DRIVER:
            file_name = edge_name
            maximum = maxima[EDGE_DRIVER]
        else:
            file_name = name
            maximum = maxima[name]
        distance = _read(DRIVER_DIR / f"{file_name}_dist.tif")
        columns.append(_proximity(distance, maximum))
    slope = _read(DRIVER_DIR / "slope.tif").astype(np.float32)
    slope[slope < 0] = 0.0
    columns.append(slope)
    return np.stack(columns, axis=-1)


if __name__ == "__main__":
    main()
