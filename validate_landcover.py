"""Compare categorical land-cover rasters without modifying the inputs."""

import argparse
import csv
import json
from pathlib import Path

import numpy as np
import rasterio


def parse_class_label(value):
    code_text, separator, label = value.partition("=")
    if not separator or not label:
        raise argparse.ArgumentTypeError(
            "La etiqueta debe tener el formato CODIGO=nombre."
        )
    try:
        code = int(code_text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "El código de clase debe ser un entero."
        ) from exc
    return code, label


def _read_raster(path):
    path = Path(path)
    with rasterio.open(path) as dataset:
        if dataset.count != 1:
            raise ValueError(
                f"{path} tiene {dataset.count} bandas; se requiere un ráster "
                "categórico de una banda."
            )
        if not np.issubdtype(np.dtype(dataset.dtypes[0]), np.integer):
            raise ValueError(
                f"{path} no usa códigos de clase enteros "
                f"(tipo {dataset.dtypes[0]})."
            )
        if dataset.crs is None:
            raise ValueError(f"{path} no declara un CRS.")
        values = dataset.read(1)
        metadata = {
            "path": str(path.resolve()),
            "nodata": dataset.nodata,
            "crs": dataset.crs,
            "transform": dataset.transform,
            "height": dataset.height,
            "width": dataset.width,
        }
    return values, metadata


def _validate_grid(rasters):
    reference_name, reference = rasters[0]
    reference_shape = reference["height"], reference["width"]
    reference_transform = np.asarray(tuple(reference["transform"]))

    for name, metadata in rasters[1:]:
        if (metadata["height"], metadata["width"]) != reference_shape:
            raise ValueError(
                f"{name} y {reference_name} tienen dimensiones distintas."
            )
        if metadata["crs"] != reference["crs"]:
            raise ValueError(
                f"{name} y {reference_name} tienen CRS distintos."
            )
        if not np.allclose(
            tuple(metadata["transform"]),
            reference_transform,
            rtol=0.0,
            atol=1e-9,
        ):
            raise ValueError(
                f"{name} y {reference_name} tienen transformaciones "
                "espaciales distintas; no se remuestrean automáticamente."
            )


def _valid_pixels(values, nodata, excluded_values):
    valid = np.ones(values.shape, dtype=bool)
    if nodata is not None:
        if isinstance(nodata, (float, np.floating)) and np.isnan(nodata):
            valid &= ~np.isnan(values)
        else:
            valid &= values != nodata
    for value in excluded_values:
        valid &= values != value
    return valid


def _compute_confusion_metrics(prediction, reference, valid, class_labels):
    predicted = prediction[valid]
    observed = reference[valid]
    if predicted.size == 0:
        raise ValueError(
            "No quedan píxeles válidos para comparar. Revisa NoData y "
            "--exclude-value."
        )

    classes = np.union1d(np.unique(observed), np.unique(predicted))
    observed_indices = np.searchsorted(classes, observed)
    predicted_indices = np.searchsorted(classes, predicted)
    matrix = np.zeros((classes.size, classes.size), dtype=np.int64)
    np.add.at(matrix, (observed_indices, predicted_indices), 1)

    total = int(matrix.sum())
    correct = int(np.trace(matrix))
    accuracy = correct / total
    quantity_disagreement = (
        np.abs(matrix.sum(axis=1) - matrix.sum(axis=0)).sum() / (2 * total)
    )
    overall_disagreement = 1.0 - accuracy
    allocation_disagreement = max(
        0.0, overall_disagreement - quantity_disagreement
    )

    class_metrics = []
    for index, class_code_value in enumerate(classes):
        class_code = int(class_code_value)
        reference_count = int(matrix[index, :].sum())
        predicted_count = int(matrix[:, index].sum())
        true_positives = int(matrix[index, index])
        precision = (
            true_positives / predicted_count if predicted_count else None
        )
        recall = true_positives / reference_count if reference_count else None
        f1_denominator = predicted_count + reference_count
        f1 = (
            2 * true_positives / f1_denominator
            if f1_denominator
            else None
        )
        class_metrics.append(
            {
                "code": class_code,
                "label": class_labels.get(class_code, str(class_code)),
                "reference_pixels": reference_count,
                "predicted_pixels": predicted_count,
                "true_positives": true_positives,
                "precision_percent": (
                    100 * precision if precision is not None else None
                ),
                "recall_percent": 100 * recall if recall is not None else None,
                "f1_percent": 100 * f1 if f1 is not None else None,
            }
        )

    return {
        "valid_pixels": total,
        "correct_pixels": correct,
        "overall_accuracy_percent": 100 * accuracy,
        "overall_error_percent": 100 * overall_disagreement,
        "quantity_disagreement_percent": 100 * quantity_disagreement,
        "allocation_disagreement_percent": 100 * allocation_disagreement,
        "class_codes": [int(value) for value in classes],
        "confusion_matrix": matrix.tolist(),
        "class_metrics": class_metrics,
    }


def _compute_change_metrics(
    prediction,
    reference,
    baseline,
    valid,
):
    pixel_count = int(valid.sum())
    if pixel_count == 0:
        raise ValueError(
            "No quedan píxeles válidos para evaluar el cambio. Revisa "
            "NoData y --exclude-value."
        )

    predicted_change = prediction[valid] != baseline[valid]
    observed_change = reference[valid] != baseline[valid]
    predicted_values = prediction[valid]
    observed_values = reference[valid]

    hits = predicted_change & observed_change & (
        predicted_values == observed_values
    )
    false_alarms = predicted_change & ~observed_change
    missed_changes = ~predicted_change & observed_change
    wrong_transitions = (
        predicted_change
        & observed_change
        & (predicted_values != observed_values)
    )
    hit_count = int(hits.sum())
    false_alarm_count = int(false_alarms.sum())
    missed_count = int(missed_changes.sum())
    wrong_transition_count = int(wrong_transitions.sum())
    denominator = (
        hit_count
        + false_alarm_count
        + missed_count
        + wrong_transition_count
    )

    return {
        "valid_pixels": pixel_count,
        "hits": hit_count,
        "false_alarms": false_alarm_count,
        "missed_changes": missed_count,
        "wrong_transitions": wrong_transition_count,
        "figure_of_merit_percent": (
            100 * hit_count / denominator if denominator else None
        ),
    }


def _write_outputs(
    output_dir,
    report,
    write_error_map,
    write_class_pair_map,
    prediction,
    reference,
    valid,
    reference_metadata,
):
    output_dir.mkdir(parents=True, exist_ok=True)

    with (output_dir / "summary.json").open("w", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2)
        output.write("\n")

    class_codes = report["confusion_matrix"]["class_codes"]
    matrix = report["confusion_matrix"]["values"]
    with (output_dir / "confusion_matrix.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as output:
        writer = csv.writer(output)
        writer.writerow(
            ["observed_class"]
            + [f"predicted_{code}" for code in class_codes]
        )
        for code, row in zip(class_codes, matrix):
            writer.writerow([code] + row)

    with (output_dir / "class_metrics.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as output:
        fields = (
            "code",
            "label",
            "reference_pixels",
            "predicted_pixels",
            "true_positives",
            "precision_percent",
            "recall_percent",
            "f1_percent",
        )
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(report["class_metrics"])

    if write_error_map:
        error_map = np.full(valid.shape, 255, dtype=np.uint8)
        error_map[valid] = (
            prediction[valid] != reference[valid]
        ).astype(np.uint8)
        with rasterio.open(
            output_dir / "disagreement_map.tif",
            "w",
            driver="GTiff",
            height=reference_metadata["height"],
            width=reference_metadata["width"],
            count=1,
            dtype="uint8",
            crs=reference_metadata["crs"],
            transform=reference_metadata["transform"],
            nodata=255,
            compress="lzw",
        ) as dataset:
            dataset.write(error_map, 1)

    if write_class_pair_map:
        pair_values = np.column_stack(
            (reference[valid], prediction[valid])
        )
        unique_pairs, pair_indices, pair_counts = np.unique(
            pair_values,
            axis=0,
            return_inverse=True,
            return_counts=True,
        )
        pair_map = np.zeros(valid.shape, dtype=np.uint32)
        pair_map[valid] = pair_indices.astype(np.uint32) + 1
        with rasterio.open(
            output_dir / "class_pair_map.tif",
            "w",
            driver="GTiff",
            height=reference_metadata["height"],
            width=reference_metadata["width"],
            count=1,
            dtype="uint32",
            crs=reference_metadata["crs"],
            transform=reference_metadata["transform"],
            nodata=0,
            compress="lzw",
        ) as dataset:
            dataset.write(pair_map, 1)

        class_labels = {
            entry["code"]: entry["label"]
            for entry in report["class_metrics"]
        }
        with (output_dir / "class_pair_legend.csv").open(
            "w", encoding="utf-8-sig", newline=""
        ) as output:
            fields = (
                "pair_code",
                "reference_code",
                "reference_label",
                "prediction_code",
                "prediction_label",
                "pixel_count",
                "agreement",
            )
            writer = csv.DictWriter(output, fieldnames=fields)
            writer.writeheader()
            for pair_index, ((reference_code, prediction_code), count) in enumerate(
                zip(unique_pairs, pair_counts),
                start=1,
            ):
                reference_code = int(reference_code)
                prediction_code = int(prediction_code)
                writer.writerow(
                    {
                        "pair_code": pair_index,
                        "reference_code": reference_code,
                        "reference_label": class_labels.get(
                            reference_code,
                            str(reference_code),
                        ),
                        "prediction_code": prediction_code,
                        "prediction_label": class_labels.get(
                            prediction_code,
                            str(prediction_code),
                        ),
                        "pixel_count": int(count),
                        "agreement": reference_code == prediction_code,
                    }
                )


def validate_maps(
    prediction_path,
    reference_path,
    output_dir,
    baseline_path=None,
    excluded_values=(),
    class_labels=None,
    write_error_map=False,
    write_class_pair_map=False,
):
    class_labels = class_labels or {}
    prediction, prediction_metadata = _read_raster(prediction_path)
    reference, reference_metadata = _read_raster(reference_path)
    rasters = [
        ("predicción", prediction_metadata),
        ("referencia", reference_metadata),
    ]

    baseline = None
    baseline_metadata = None
    if baseline_path is not None:
        baseline, baseline_metadata = _read_raster(baseline_path)
        rasters.append(("mapa inicial", baseline_metadata))
    _validate_grid(rasters)

    prediction_valid = _valid_pixels(
        prediction,
        prediction_metadata["nodata"],
        excluded_values,
    )
    reference_valid = _valid_pixels(
        reference,
        reference_metadata["nodata"],
        excluded_values,
    )
    valid = prediction_valid & reference_valid
    metrics = _compute_confusion_metrics(
        prediction,
        reference,
        valid,
        class_labels,
    )

    total_pixels = int(valid.size)
    report = {
        "prediction": prediction_metadata["path"],
        "reference": reference_metadata["path"],
        "baseline": (
            baseline_metadata["path"] if baseline_metadata is not None else None
        ),
        "nodata_values": {
            "prediction": prediction_metadata["nodata"],
            "reference": reference_metadata["nodata"],
            "baseline": (
                baseline_metadata["nodata"]
                if baseline_metadata is not None
                else None
            ),
        },
        "grid": {
            "width": reference_metadata["width"],
            "height": reference_metadata["height"],
            "crs": str(reference_metadata["crs"]),
            "transform": [
                float(value)
                for value in tuple(reference_metadata["transform"])[:6]
            ],
        },
        "excluded_values": [int(value) for value in excluded_values],
        "total_pixels": total_pixels,
        "valid_pixels": metrics["valid_pixels"],
        "excluded_pixels": total_pixels - metrics["valid_pixels"],
        "overall_accuracy_percent": metrics["overall_accuracy_percent"],
        "overall_error_percent": metrics["overall_error_percent"],
        "quantity_disagreement_percent": (
            metrics["quantity_disagreement_percent"]
        ),
        "allocation_disagreement_percent": (
            metrics["allocation_disagreement_percent"]
        ),
        "class_metrics": metrics["class_metrics"],
        "confusion_matrix": {
            "class_codes": metrics["class_codes"],
            "values": metrics["confusion_matrix"],
        },
        "change_metrics": None,
    }

    if baseline is not None:
        baseline_valid = _valid_pixels(
            baseline,
            baseline_metadata["nodata"],
            excluded_values,
        )
        change_valid = valid & baseline_valid
        report["change_metrics"] = _compute_change_metrics(
            prediction,
            reference,
            baseline,
            change_valid,
        )

    _write_outputs(
        Path(output_dir),
        report,
        write_error_map,
        write_class_pair_map,
        prediction,
        reference,
        valid,
        reference_metadata,
    )
    return report


def build_parser():
    parser = argparse.ArgumentParser(
        description=(
            "Compara una proyección categórica con el mapa observado, "
            "sin modificar los rásteres de entrada."
        )
    )
    parser.add_argument("--prediction", required=True, help="Ráster proyectado.")
    parser.add_argument("--reference", required=True, help="Ráster observado.")
    parser.add_argument(
        "--baseline",
        help=(
            "Mapa observado inicial opcional; al incluirlo se calcula "
            "Figure of Merit para los cambios."
        ),
    )
    parser.add_argument(
        "--exclude-value",
        type=int,
        action="append",
        default=[],
        help=(
            "Código adicional de fondo/NoData que se excluye. Se puede "
            "repetir; el NoData declarado por cada ráster siempre se excluye."
        ),
    )
    parser.add_argument(
        "--class-label",
        type=parse_class_label,
        action="append",
        default=[],
        metavar="CODIGO=NOMBRE",
        help="Etiqueta opcional para una clase; puede repetirse.",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Carpeta donde se escribirán los informes.",
    )
    parser.add_argument(
        "--write-error-map",
        action="store_true",
        help="Escribe disagreement_map.tif (1=desacuerdo, 0=acuerdo, 255=excluido).",
    )
    parser.add_argument(
        "--write-class-pair-map",
        action="store_true",
        help=(
            "Escribe class_pair_map.tif y su leyenda CSV para ver qué par "
            "de clases coincide o discrepa en cada píxel."
        ),
    )
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    labels = dict(args.class_label)
    if len(labels) != len(args.class_label):
        parser.error("--class-label no debe repetir códigos.")

    try:
        report = validate_maps(
            prediction_path=args.prediction,
            reference_path=args.reference,
            baseline_path=args.baseline,
            output_dir=args.output_dir,
            excluded_values=args.exclude_value,
            class_labels=labels,
            write_error_map=args.write_error_map,
            write_class_pair_map=args.write_class_pair_map,
        )
    except (OSError, ValueError, rasterio.errors.RasterioError) as exc:
        parser.error(str(exc))

    print(f"Píxeles válidos: {report['valid_pixels']:,}")
    print(
        "Exactitud general: "
        f"{report['overall_accuracy_percent']:.2f}% "
        f"(desacuerdo: {report['overall_error_percent']:.2f}%)."
    )
    if report["change_metrics"] is not None:
        figure_of_merit = report["change_metrics"]["figure_of_merit_percent"]
        if figure_of_merit is None:
            print("FoM no calculable: no hubo cambios en los píxeles válidos.")
        else:
            print(f"FoM de cambio: {figure_of_merit:.2f}%.")
    print(f"Informes guardados en: {Path(args.output_dir).resolve()}")


if __name__ == "__main__":
    main()
