"""Build an offline comparison report for completed calibration runs."""

import argparse
import csv
import html
import json
import math
import re
import struct
import zlib
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling

from case_config import load_case_config

PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_RESULTS_DIR = PROJECT_ROOT / "datos" / "processed" / "recortes_tibu"


def _read_json(path):
    with path.open(encoding="utf-8") as source:
        return json.load(source)


def _evaluation_role(validation_year):
    if validation_year == 2024:
        return "Holdout 2024"
    if validation_year == 2023:
        return "Holdout 2023"
    return "Calibración"


def collect_results(results_dir):
    results_dir = Path(results_dir)
    results = []
    projection_reports = sorted(
        results_dir.rglob("validation/projection_vs_observed/summary.json")
    )
    for projection_path in projection_reports:
        job_dir = projection_path.parents[2]
        persistence_path = (
            job_dir / "validation" / "persistence_vs_observed" / "summary.json"
        )
        manifest_path = job_dir / "experiment.json"
        if not persistence_path.is_file():
            raise FileNotFoundError(
                f"Falta el informe de persistencia: {persistence_path}."
            )
        if not manifest_path.is_file():
            raise FileNotFoundError(
                f"Falta el manifiesto del ensayo: {manifest_path}."
            )

        projection = _read_json(projection_path)
        persistence = _read_json(persistence_path)
        manifest = _read_json(manifest_path)
        parameters = manifest["parameters"]
        class_f1 = {
            entry["code"]: entry["f1_percent"]
            for entry in projection["class_metrics"]
        }
        projection_accuracy = projection["overall_accuracy_percent"]
        persistence_accuracy = persistence["overall_accuracy_percent"]
        validation_year = manifest["validation_year"]
        interval = manifest["interval"]
        job_name = manifest["job"]
        source = "IDEAM" if job_name.startswith("ideam_") else "MapBiomas"
        results.append(
            {
                "run_label": manifest["run_label"],
                "job": job_name,
                "source": source,
                "interval": "_".join(map(str, interval)),
                "validation_year": validation_year,
                "evaluation_role": _evaluation_role(validation_year),
                "proportional_error": parameters["proportional_error"],
                "ca_iterations": parameters["ca_iterations"],
                "ca_filter_type": parameters["ca_filter_type"],
                "valid_pixels": projection["valid_pixels"],
                "model_accuracy_percent": projection_accuracy,
                "persistence_accuracy_percent": persistence_accuracy,
                "accuracy_delta_percent_points": (
                    projection_accuracy - persistence_accuracy
                ),
                "quantity_disagreement_percent": projection.get(
                    "quantity_disagreement_percent"
                ),
                "allocation_disagreement_percent": projection.get(
                    "allocation_disagreement_percent"
                ),
                "figure_of_merit_percent": (
                    projection["change_metrics"]["figure_of_merit_percent"]
                    if projection.get("change_metrics")
                    else None
                ),
                "forest_f1_percent": class_f1.get(1),
                "nonforest_f1_percent": class_f1.get(2),
                "prediction": projection.get("prediction"),
                "reference": projection.get("reference"),
                "baseline": projection.get("baseline"),
                "disagreement_map": str(
                    (projection_path.parent / "disagreement_map.tif").resolve()
                ),
                "confusion_matrix": projection.get("confusion_matrix"),
                "class_metrics": projection.get("class_metrics"),
                "change_metrics": projection.get("change_metrics"),
                "projection_report": str(projection_path.resolve()),
                "persistence_report": str(persistence_path.resolve()),
            }
        )

    from terrset_ca_markov import (
        CA_FILTER_TYPE,
        CA_ITERATIONS,
        PROPORTIONAL_ERROR,
    )

    legacy_pattern = re.compile(
        r"validacion_mapbiomas_binario_(\d{4})_(\d{4})_vs_(\d{4})"
    )
    for projection_path in sorted(
        results_dir.glob(
            "validacion_mapbiomas_binario_*_vs_*/summary.json"
        )
    ):
        match = legacy_pattern.fullmatch(projection_path.parent.name)
        if match is None:
            continue
        start_year, end_year, validation_year = map(int, match.groups())
        persistence_path = (
            results_dir
            / (
                "validacion_mapbiomas_persistencia_"
                f"{end_year}_vs_{validation_year}"
            )
            / "summary.json"
        )
        if not persistence_path.is_file():
            raise FileNotFoundError(
                f"Falta el informe de persistencia: {persistence_path}."
            )
        projection = _read_json(projection_path)
        persistence = _read_json(persistence_path)
        class_f1 = {
            entry["code"]: entry["f1_percent"]
            for entry in projection["class_metrics"]
        }
        projection_accuracy = projection["overall_accuracy_percent"]
        persistence_accuracy = persistence["overall_accuracy_percent"]
        results.append(
            {
                "run_label": "parámetros actuales",
                "job": f"mapbiomas_forest_no_forest_{start_year}_{end_year}",
                "source": "MapBiomas",
                "interval": f"{start_year}_{end_year}",
                "validation_year": validation_year,
                "evaluation_role": _evaluation_role(validation_year),
                "proportional_error": PROPORTIONAL_ERROR,
                "ca_iterations": CA_ITERATIONS,
                "ca_filter_type": CA_FILTER_TYPE,
                "valid_pixels": projection["valid_pixels"],
                "model_accuracy_percent": projection_accuracy,
                "persistence_accuracy_percent": persistence_accuracy,
                "accuracy_delta_percent_points": (
                    projection_accuracy - persistence_accuracy
                ),
                "quantity_disagreement_percent": projection.get(
                    "quantity_disagreement_percent"
                ),
                "allocation_disagreement_percent": projection.get(
                    "allocation_disagreement_percent"
                ),
                "figure_of_merit_percent": (
                    projection["change_metrics"]["figure_of_merit_percent"]
                    if projection.get("change_metrics")
                    else None
                ),
                "forest_f1_percent": class_f1.get(1),
                "nonforest_f1_percent": class_f1.get(2),
                "prediction": projection.get("prediction"),
                "reference": projection.get("reference"),
                "baseline": projection.get("baseline"),
                "disagreement_map": str(
                    (projection_path.parent / "disagreement_map.tif").resolve()
                ),
                "confusion_matrix": projection.get("confusion_matrix"),
                "class_metrics": projection.get("class_metrics"),
                "change_metrics": projection.get("change_metrics"),
                "projection_report": str(projection_path.resolve()),
                "persistence_report": str(persistence_path.resolve()),
            }
        )
    if not results:
        raise FileNotFoundError(
            "No se encontraron informes completos en "
            f"{results_dir}. Ejecuta ensayos con --run-label y genera sus "
            "informes automáticos, o conserva los informes binarios previos "
            "junto a sus comparaciones de persistencia."
        )
    return results


def _svg_text(value):
    return html.escape(str(value), quote=True)


_CLASS_COLORS = {
    0: (238, 238, 238),
    1: (46, 125, 50),
    2: (214, 196, 168),
    255: (200, 200, 200),
}


def _write_png(path, rgb):
    height, width, _ = rgb.shape
    raw = bytearray()
    for row in rgb:
        raw.append(0)
        raw.extend(row.tobytes())

    def chunk(tag, data):
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    with Path(path).open("wb") as output:
        output.write(b"\x89PNG\r\n\x1a\n")
        output.write(
            chunk(
                b"IHDR",
                struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0),
            )
        )
        output.write(chunk(b"IDAT", zlib.compress(bytes(raw), 9)))
        output.write(chunk(b"IEND", b""))


def _color_rgb(value):
    if not isinstance(value, str):
        return None
    text = value.strip().lstrip("#")
    if len(text) == 3:
        text = "".join(character * 2 for character in text)
    if len(text) != 6:
        return None
    try:
        return tuple(int(text[index : index + 2], 16) for index in (0, 2, 4))
    except ValueError:
        return None


def _class_rgb(values, class_colors=None):
    colors = dict(_CLASS_COLORS)
    for code, value in (class_colors or {}).items():
        rgb = _color_rgb(value)
        if rgb is not None:
            colors[int(code)] = rgb
    rgb = np.full((*values.shape, 3), 120, dtype=np.uint8)
    for code, color in colors.items():
        rgb[values == code] = color
    return rgb


def _disagreement_rgb(values):
    rgb = np.full((*values.shape, 3), 200, dtype=np.uint8)
    rgb[values == 0] = (46, 125, 50)
    rgb[values == 1] = (198, 40, 40)
    rgb[values == 255] = (200, 200, 200)
    return rgb


def _pair_rgb(prediction, reference):
    rgb = np.full((*prediction.shape, 3), 200, dtype=np.uint8)
    rgb[(reference == 1) & (prediction == 1)] = (46, 125, 50)
    rgb[(reference == 1) & (prediction == 2)] = (198, 40, 40)
    rgb[(reference == 2) & (prediction == 1)] = (21, 101, 192)
    rgb[(reference == 2) & (prediction == 2)] = (214, 196, 168)
    return rgb


def _read_preview(path, width=600):
    with rasterio.open(path) as dataset:
        height = max(1, round(width * dataset.height / dataset.width))
        values = dataset.read(
            1,
            out_shape=(height, width),
            resampling=Resampling.nearest,
        )
    return np.asarray(values)


def _map_filename(result, kind):
    raw = (
        f"{result.get('source', 'fuente')}_"
        f"{result.get('interval', 'intervalo')}_"
        f"{result.get('run_label', 'etiqueta')}_{kind}"
    )
    return re.sub(r"[^A-Za-z0-9_-]+", "_", raw).strip("_") + ".png"


def _generate_maps(results, output_dir, class_colors=None):
    maps_dir = Path(output_dir) / "maps"
    maps_dir.mkdir(parents=True, exist_ok=True)

    def preview(path):
        if not path:
            return None
        candidate = Path(path)
        if not candidate.is_file():
            return None
        try:
            return _read_preview(candidate)
        except (OSError, rasterio.errors.RasterioError):
            return None

    for result in results:
        maps = {}
        prediction = preview(result.get("prediction"))
        reference = preview(result.get("reference"))
        baseline = preview(result.get("baseline"))

        if prediction is not None:
            name = _map_filename(result, "proyeccion")
            _write_png(
                maps_dir / name,
                _class_rgb(prediction, class_colors),
            )
            maps["projection"] = f"maps/{name}"
        if reference is not None:
            name = _map_filename(result, "observado")
            _write_png(
                maps_dir / name,
                _class_rgb(reference, class_colors),
            )
            maps["reference"] = f"maps/{name}"
        if baseline is not None:
            name = _map_filename(result, "inicial")
            _write_png(
                maps_dir / name,
                _class_rgb(baseline, class_colors),
            )
            maps["baseline"] = f"maps/{name}"

        disagreement_path = result.get("disagreement_map")
        if disagreement_path and Path(disagreement_path).is_file():
            disagreement = preview(disagreement_path)
        elif prediction is not None and reference is not None:
            disagreement = np.where(prediction == reference, 0, 1)
            disagreement[(prediction == 0) | (reference == 0)] = 255
        else:
            disagreement = None
        if disagreement is not None:
            name = _map_filename(result, "desacuerdo")
            _write_png(maps_dir / name, _disagreement_rgb(disagreement))
            maps["disagreement"] = f"maps/{name}"

        if prediction is not None and reference is not None:
            name = _map_filename(result, "pares")
            _write_png(maps_dir / name, _pair_rgb(prediction, reference))
            maps["pair"] = f"maps/{name}"

        result["maps"] = maps


def _maps_html(results, class_labels=None, class_colors=None):
    class_labels = class_labels or {1: "Bosque", 2: "No bosque"}
    class_colors = class_colors or {1: "#2e7d32", 2: "#d6c4a8"}
    titles = (
        ("projection", "Proyección"),
        ("reference", "Observado"),
        ("baseline", "Mapa inicial"),
        ("disagreement", "Desacuerdo"),
        ("pair", "Pares observado / predicho"),
    )
    blocks = []
    for result in results:
        maps = result.get("maps") or {}
        if not maps:
            continue
        figures = [
            f'<figure><img src="{_svg_text(maps[key])}" '
            f'alt="{title}"><figcaption>{title}</figcaption></figure>'
            for key, title in titles
            if key in maps
        ]
        open_attr = (
            " open"
            if result.get("evaluation_role") == "Holdout 2024"
            else ""
        )
        blocks.append(
            f'<details{open_attr}><summary>'
            f'{_svg_text(result.get("source", ""))} | '
            f'{_svg_text(result.get("interval", ""))} → '
            f'{_svg_text(result.get("validation_year", ""))}'
            f'</summary><div class="maps">{"".join(figures)}</div></details>'
        )
    if not blocks:
        return ""
    legend = (
        '<p class="legend">'
        f'<span><span class="swatch" style="background:{_svg_text(class_colors.get(1, "#2e7d32"))}"></span>'
        f'{_svg_text(class_labels.get(1, "Bosque"))}</span>'
        f'<span><span class="swatch" style="background:{_svg_text(class_colors.get(2, "#d6c4a8"))}"></span>'
        f'{_svg_text(class_labels.get(2, "No bosque"))}</span>'
        '<span><span class="swatch" style="background:#c62828"></span>Desacuerdo</span>'
        '<span><span class="swatch" style="background:#1565c0"></span>Cambio inverso</span>'
        '</p>'
    )
    label1 = _svg_text(class_labels.get(1, "Bosque"))
    label2 = _svg_text(class_labels.get(2, "No bosque"))
    explanation = (
        '<div class="note legend-note">'
        "<p><strong>Proyección:</strong> salida de CA_MARKOV. "
        "<strong>Observado:</strong> producto de referencia. "
        "<strong>Mapa inicial:</strong> estado de partida del intervalo.</p>"
        f'<p><strong>Clases:</strong> <span class="swatch" style="background:'
        f'{_svg_text(class_colors.get(1, "#2e7d32"))}"></span>{label1} y '
        f'<span class="swatch" style="background:'
        f'{_svg_text(class_colors.get(2, "#d6c4a8"))}"></span>{label2}. '
        "El gris es NoData o queda fuera del polígono válido.</p>"
        "<p><strong>Desacuerdo:</strong> verde = la proyección y el observado "
        "coinciden; rojo = no coinciden; gris = excluido.</p>"
        "<p><strong>Pares observado/predicho:</strong> verde = ambos "
        f"{label1}; beige = ambos {label2}; rojo = observado {label1} y "
        f"predicho {label2}; azul = observado {label2} y predicho {label1}.</p>"
        "</div>"
    )
    return (
        "<h2>Mapas</h2>"
        '<p class="note">Vista previa a 600 px; los rásteres completos están '
        "en las carpetas de validación.</p>"
        + explanation
        + legend
        + "".join(blocks)
    )


def _matrix_html(results):
    blocks = []
    for result in results:
        matrix = result.get("confusion_matrix") or {}
        codes = matrix.get("class_codes") or []
        values = matrix.get("values") or []
        if not codes or not values:
            continue
        labels = {
            entry["code"]: entry.get("label", str(entry["code"]))
            for entry in result.get("class_metrics") or []
        }
        max_value = max(max(row) for row in values) or 1
        header = "".join(
            f"<th>Pred {_svg_text(labels.get(code, code))}</th>"
            for code in codes
        )
        rows = []
        for code, row in zip(codes, values):
            cells = []
            for count in row:
                alpha = 0.06 + 0.55 * (count / max_value)
                cells.append(
                    f'<td style="background:rgba(31,78,120,{alpha:.2f})">'
                    f"{count:,}</td>"
                )
            rows.append(
                f"<tr><th>Obs {_svg_text(labels.get(code, code))}</th>"
                f"{''.join(cells)}</tr>"
            )
        matrix_table = (
            '<table class="matrix"><thead><tr><th>Observado \\ Predicho</th>'
            f"{header}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
        )

        metric_rows = []
        for entry in result.get("class_metrics") or []:
            metric_rows.append(
                "<tr>"
                f"<td>{entry.get('code')}</td>"
                f"<td>{_svg_text(entry.get('label', ''))}</td>"
                f"<td>{entry.get('reference_pixels', 0):,}</td>"
                f"<td>{entry.get('predicted_pixels', 0):,}</td>"
                f"<td>{_format_percent(entry.get('precision_percent'))}</td>"
                f"<td>{_format_percent(entry.get('recall_percent'))}</td>"
                f"<td>{_format_percent(entry.get('f1_percent'))}</td>"
                "</tr>"
            )
        class_table = ""
        if metric_rows:
            class_table = (
                '<table class="matrix"><thead><tr><th>Código</th>'
                "<th>Clase</th><th>Ref.</th><th>Pred.</th>"
                "<th>Precisión</th><th>Recall</th><th>F1</th>"
                f"</tr></thead><tbody>{''.join(metric_rows)}</tbody></table>"
            )
        open_attr = (
            " open"
            if result.get("evaluation_role") == "Holdout 2024"
            else ""
        )
        blocks.append(
            f'<details{open_attr}><summary>'
            f'{_svg_text(result.get("source", ""))} | '
            f'{_svg_text(result.get("interval", ""))} → '
            f'{_svg_text(result.get("validation_year", ""))}'
            f"</summary>{matrix_table}{class_table}</details>"
        )
    if not blocks:
        return ""
    return "<h2>Matrices de confusión</h2>" + "".join(blocks)


def _draw_bar_chart(results, title, value_key, maximum, legend, height_per_row=68):
    width = 1200
    left = 380
    right = 95
    top = 70
    chart_height = max(125, len(results) * height_per_row)
    height = top + chart_height + 55
    plot_width = width - left - right
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {width} {height}" role="img">',
        "<style>text{font-family:Arial,sans-serif;fill:#25364a}"
        ".title{font-size:21px;font-weight:bold}.label{font-size:13px}"
        ".tick{font-size:12px}.value{font-size:12px}</style>",
        f'<text class="title" x="{left}" y="30">{_svg_text(title)}</text>',
    ]
    ticks = [0, 25, 50, 75, 100] if maximum == 100 else None
    if ticks is None:
        step = maximum / 4
        ticks = [step * index for index in range(5)]
    for tick in ticks:
        x = left + plot_width * tick / maximum
        svg.append(
            f'<line x1="{x:.1f}" y1="{top-8}" x2="{x:.1f}" '
            f'y2="{top+chart_height}" stroke="#d7dee7" stroke-width="1"/>'
        )
        svg.append(
            f'<text class="tick" x="{x:.1f}" y="{height-23}" '
            f'text-anchor="middle">{tick:g}%</text>'
        )

    colors = ("#2369a1", "#9aa7b4")
    row_height = chart_height / len(results)
    for index, result in enumerate(results):
        y = top + index * row_height
        label_line_1 = f"{result['source']} | {result['run_label']}"
        label_line_2 = (
            f"{result['interval']} → {result['validation_year']} "
            f"({result['evaluation_role']})"
        )
        svg.append(
            f'<text class="label" x="{left-12}" y="{y+row_height/2-4:.1f}" '
            f'text-anchor="end">{_svg_text(label_line_1)}</text>'
        )
        svg.append(
            f'<text class="label" x="{left-12}" y="{y+row_height/2+12:.1f}" '
            f'text-anchor="end">{_svg_text(label_line_2)}</text>'
        )
        for series_index, series_name in enumerate(legend):
            value = result[value_key[series_index]]
            color = colors[series_index]
            if value is None:
                continue
            bar_y = y + 8 + series_index * 23
            bar_width = max(0, min(plot_width, plot_width * value / maximum))
            svg.append(
                f'<rect x="{left}" y="{bar_y:.1f}" width="{bar_width:.1f}" '
                f'height="15" rx="2" fill="{color}"/>'
            )
            text_x = min(left + bar_width + 7, width - right + 5)
            svg.append(
                f'<text class="value" x="{text_x:.1f}" y="{bar_y+12:.1f}">'
                f'{series_name}: {value:.2f}%</text>'
            )

    svg.append("</svg>")
    return "\n".join(svg)


def _write_csv(path, results):
    fields = (
        "run_label",
        "source",
        "interval",
        "validation_year",
        "evaluation_role",
        "proportional_error",
        "ca_iterations",
        "ca_filter_type",
        "valid_pixels",
        "model_accuracy_percent",
        "persistence_accuracy_percent",
        "accuracy_delta_percent_points",
        "quantity_disagreement_percent",
        "allocation_disagreement_percent",
        "figure_of_merit_percent",
        "forest_f1_percent",
        "nonforest_f1_percent",
        "projection_report",
        "persistence_report",
    )
    with path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(
            {field: result[field] for field in fields} for result in results
        )


def build_report(
    results_dir,
    output_dir,
    class_labels=None,
    class_colors=None,
):
    class_labels = class_labels or {1: "Bosque", 2: "No bosque"}
    class_colors = class_colors or {1: "#2e7d32", 2: "#d6c4a8"}
    results = collect_results(results_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _generate_maps(results, output_dir, class_colors)
    maps_html = _maps_html(results, class_labels, class_colors)
    matrices_html = _matrix_html(results)
    csv_path = output_dir / "calibration_summary.csv"
    accuracy_svg = _draw_bar_chart(
        results,
        "Exactitud general: modelo vs. persistencia",
        (
            "model_accuracy_percent",
            "persistence_accuracy_percent",
        ),
        100,
        ("Modelo", "Persistencia"),
    )
    maximum_fom = max(
        10,
        int(math.ceil(max(
            result["figure_of_merit_percent"] or 0
            for result in results
        ) / 10) * 10),
    )
    fom_svg = _draw_bar_chart(
        results,
        f"Figura de mérito (FoM) de cambio (eje hasta {maximum_fom}%)",
        ("figure_of_merit_percent",),
        maximum_fom,
        ("FoM",),
    )
    table_rows = []
    for result in results:
        delta = result["accuracy_delta_percent_points"]
        delta_class = "negative" if delta < 0 else "positive"
        table_rows.append(
            "<tr>"
            f"<td>{_svg_text(result['source'])}</td>"
            f"<td>{_svg_text(result['run_label'])}</td>"
            f"<td>{_svg_text(result['interval'])}</td>"
            f"<td>{_svg_text(result['validation_year'])}</td>"
            f"<td>{_svg_text(result['evaluation_role'])}</td>"
            f"<td>{result['proportional_error']:.3f}</td>"
            f"<td>{result['ca_iterations']}</td>"
            f"<td>{result['ca_filter_type']}</td>"
            f"<td>{result['model_accuracy_percent']:.2f}%</td>"
            f"<td>{result['persistence_accuracy_percent']:.2f}%</td>"
            f'<td class="{delta_class}">{delta:+.2f}</td>'
            f"<td>{_format_percent(result['quantity_disagreement_percent'])}</td>"
            f"<td>{_format_percent(result['allocation_disagreement_percent'])}</td>"
            f"<td>{_format_percent(result['figure_of_merit_percent'])}</td>"
            f"<td>{_format_percent(result['forest_f1_percent'])}</td>"
            f"<td>{_format_percent(result['nonforest_f1_percent'])}</td>"
            "</tr>"
        )
    html_content = f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Comparación de ensayos CA-MARKOV</title>
<style>
body{{font-family:Arial,sans-serif;max-width:1200px;margin:2rem auto;padding:0 1rem;color:#25364a}}
h1,h2{{color:#1f4e78}}.chart{{overflow-x:auto;border:1px solid #d7dee7;margin:1rem 0 2rem}}
svg{{width:100%;min-width:850px;height:auto}}table{{border-collapse:collapse;width:100%;font-size:.92rem}}
th,td{{border:1px solid #c8d2de;padding:.55rem;text-align:right}}th{{background:#1f4e78;color:white}}
th:nth-child(-n+5),td:nth-child(-n+5){{text-align:left}}.negative{{color:#a32626;font-weight:bold}}
.positive{{color:#16713b;font-weight:bold}}.note{{background:#f1f5f9;padding:1rem}}
details{{margin:1rem 0}}summary{{cursor:pointer;font-weight:bold;color:#1f4e78}}
.maps{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:1rem}}
.maps figure{{margin:0;border:1px solid #d7dee7;padding:.4rem;background:#fff}}
.maps img{{width:100%;height:auto;display:block}}
.maps figcaption{{font-size:.8rem;text-align:center;padding-top:.3rem}}
.legend{{display:flex;gap:1rem;flex-wrap:wrap;font-size:.85rem}}
.swatch{{display:inline-block;width:14px;height:14px;margin-right:.3rem;vertical-align:middle;border:1px solid #999}}
.matrix{{width:auto;margin:.5rem 0}}.matrix th,.matrix td{{padding:.4rem .6rem;text-align:center}}
.legend-note p{{margin:.35rem 0}}
</style>
</head>
<body>
<h1>Comparación de ensayos CA-MARKOV</h1>
<p class="note">Una diferencia negativa indica que el modelo tuvo menor exactitud
general que mantener el mapa inicial. FoM mide el acuerdo en los cambios, no es
un porcentaje de error. Use los períodos de calibración para elegir parámetros;
no seleccione parámetros con el holdout de 2024 (o el de 2023 en el legado).
El orden de las filas es el de las corridas; no es una serie temporal y por eso
no se dibuja una tendencia lineal.</p>
<p class="note"><strong>Cómo leer las métricas:</strong> la exactitud global es
el porcentaje de píxeles válidos bien clasificados; la persistencia es la
exactitud de dejar el mapa inicial sin cambios. <strong>Q</strong> (desacuerdo
de cantidad) mide cuánto difieren los totales de cada clase; <strong>A</strong>
(desacuerdo de localización) mide cuánto difieren los píxeles dentro de esos
totales; <strong>FoM</strong> mide aciertos de cambio frente a falsas alarmas,
cambios omitidos y transiciones equivocadas. Un FoM bajo no es un error de
cálculo: indica poca habilidad espacial para localizar cambios.</p>
<h2>Exactitud general</h2><div class="chart">{accuracy_svg}</div>
<h2>Detección de cambios</h2><div class="chart">{fom_svg}</div>
<h2>Métricas y parámetros</h2>
<table><thead><tr><th>Fuente</th><th>Ensayo</th><th>Intervalo</th><th>Referencia</th>
<th>Uso</th><th>Error proporcional</th><th>Iteraciones CA</th><th>Filtro</th>
<th>Modelo</th><th>Persistencia</th><th>Diferencia (pp)</th>
<th>Q</th><th>A</th><th>FoM</th><th>F1 {_svg_text(class_labels.get(1, "Bosque"))}</th><th>F1 {_svg_text(class_labels.get(2, "No bosque"))}</th></tr></thead>
<tbody>{''.join(table_rows)}</tbody></table>
{maps_html}
{matrices_html}
<p>Archivos: <a href="calibration_summary.csv">CSV</a>,
<a href="calibration_accuracy.svg">gráfico de exactitud</a> y
<a href="calibration_fom.svg">gráfico FoM</a>.</p>
</body></html>"""
    _write_csv(csv_path, results)
    html_path = output_dir / "index.html"
    html_path.write_text(html_content, encoding="utf-8")
    (output_dir / "calibration_accuracy.svg").write_text(
        accuracy_svg,
        encoding="utf-8",
    )
    (output_dir / "calibration_fom.svg").write_text(
        fom_svg,
        encoding="utf-8",
    )
    return html_path, csv_path


def _format_percent(value):
    return "N/D" if value is None else f"{value:.2f}%"


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Resume ensayos MapBiomas, compara exactitud con persistencia "
            "y genera un informe HTML/SVG offline."
        )
    )
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=DEFAULT_RESULTS_DIR,
        help="Carpeta raíz que contiene calibration_runs.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help=(
            "Carpeta del informe; por defecto usa "
            "<results-dir>\\calibration_report."
        ),
    )
    parser.add_argument(
        "--case-config",
        type=Path,
        help=(
            "Configuración del caso para etiquetas y colores de clases; "
            "por defecto usa Bosque/No bosque."
        ),
    )
    return parser.parse_args()


def main():
    args = parse_args()
    class_labels = None
    class_colors = None
    if args.case_config is not None:
        case_config = load_case_config(args.case_config)
        class_labels = case_config.class_labels
        class_colors = case_config.class_colors
    output_dir = args.output_dir or args.results_dir / "calibration_report"
    html_path, csv_path = build_report(
        args.results_dir,
        output_dir,
        class_labels=class_labels,
        class_colors=class_colors,
    )
    print(f"Informe visual: {html_path.resolve()}")
    print(f"Resumen tabular: {csv_path.resolve()}")


if __name__ == "__main__":
    main()
