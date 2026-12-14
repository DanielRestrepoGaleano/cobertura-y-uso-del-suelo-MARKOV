"""Configuración de un caso de modelado de coberturas.

Un caso describe el área de estudio, las clases, las rutas de entrada/salida y
el mapeo de clases. Todavía no sustituye todos los supuestos históricos del
flujo de Tibú; esta es la base para extraerlos de forma incremental.
"""

import json
from dataclasses import dataclass
from pathlib import Path

REQUIRED_PATH_KEYS = (
    "input",
    "mapbiomas",
    "mapbiomas_historical",
    "mapbiomas_annual",
    "ideam",
    "processed",
)
DEFAULT_MAPBIOMAS_PATTERN = "mapbiomas_tibu_{year}.tif"
DEFAULT_IDEAM_ANNUAL_PATTERN = "ideam_tibu_{year}.tif"
DEFAULT_IDEAM_CHANGE_FILENAME = "ideam_tibu_change_2017_2018.tif"


@dataclass(frozen=True)
class ClassSpec:
    code: int
    label: str
    color: str | None = None


@dataclass(frozen=True)
class CaseConfig:
    name: str
    study_area: str
    base_dir: Path
    paths: dict[str, Path]
    classes: tuple[ClassSpec, ...]
    class_mapping: Path | None
    validation_year: int | None
    mapbiomas_pattern: str
    ideam_annual_pattern: str
    ideam_change_filename: str
    ideam_legacy_intervals: tuple[tuple[int, int], ...]

    @property
    def class_labels(self):
        return {spec.code: spec.label for spec in self.classes}

    @property
    def class_colors(self):
        return {
            spec.code: spec.color
            for spec in self.classes
            if spec.color is not None
        }


def _resolve(base_dir, value):
    path = Path(value)
    if not path.is_absolute():
        path = base_dir / path
    return path.resolve()


def load_case_config(path):
    config_path = Path(path).resolve()
    raw = json.loads(config_path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("La configuración del caso debe ser un objeto JSON.")

    name = raw.get("name")
    study_area = raw.get("study_area")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("La configuración requiere un nombre de caso no vacío.")
    if not isinstance(study_area, str) or not study_area.strip():
        raise ValueError("La configuración requiere un área de estudio no vacía.")

    base_dir = config_path.parent
    if raw.get("base_dir") is not None:
        base_dir = _resolve(base_dir, raw["base_dir"])

    raw_paths = raw.get("paths")
    if not isinstance(raw_paths, dict):
        raise ValueError("La sección paths debe ser un objeto.")
    missing_paths = [key for key in REQUIRED_PATH_KEYS if key not in raw_paths]
    if missing_paths:
        raise ValueError(
            "Faltan rutas obligatorias en la configuración: "
            + ", ".join(missing_paths)
        )
    paths = {
        key: _resolve(base_dir, value)
        for key, value in raw_paths.items()
        if isinstance(value, str)
    }
    unresolved = [key for key in REQUIRED_PATH_KEYS if key not in paths]
    if unresolved:
        raise ValueError(
            "Las rutas obligatorias deben ser cadenas: " + ", ".join(unresolved)
        )

    raw_classes = raw.get("classes")
    if not isinstance(raw_classes, list) or len(raw_classes) < 2:
        raise ValueError("La configuración requiere al menos dos clases.")
    classes = []
    seen_codes = set()
    for entry in raw_classes:
        if not isinstance(entry, dict):
            raise ValueError("Cada clase debe ser un objeto.")
        code = entry.get("code")
        label = entry.get("label")
        color = entry.get("color")
        if not isinstance(code, int) or isinstance(code, bool):
            raise ValueError("El código de cada clase debe ser un entero.")
        if not isinstance(label, str) or not label.strip():
            raise ValueError("Cada clase requiere una etiqueta no vacía.")
        if code in seen_codes:
            raise ValueError(f"Código de clase duplicado: {code}.")
        if color is not None and not isinstance(color, str):
            raise ValueError("El color de una clase debe ser una cadena.")
        seen_codes.add(code)
        classes.append(ClassSpec(code=code, label=label, color=color))

    class_mapping = raw.get("class_mapping")
    class_mapping_path = (
        _resolve(base_dir, class_mapping) if class_mapping is not None else None
    )
    validation_year = raw.get("validation_year")
    if validation_year is not None and not isinstance(validation_year, int):
        raise ValueError("validation_year debe ser un entero o null.")

    raw_patterns = raw.get("file_patterns", {})
    if not isinstance(raw_patterns, dict):
        raise ValueError("La sección file_patterns debe ser un objeto.")
    patterns = {}
    for key, default in (
        ("mapbiomas", DEFAULT_MAPBIOMAS_PATTERN),
        ("ideam_annual", DEFAULT_IDEAM_ANNUAL_PATTERN),
        ("ideam_change", DEFAULT_IDEAM_CHANGE_FILENAME),
    ):
        value = raw_patterns.get(key, default)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"El patrón {key} debe ser una cadena no vacía.")
        if key != "ideam_change" and "{year}" not in value:
            raise ValueError(f"El patrón {key} debe incluir {{year}}.")
        patterns[key] = value

    raw_legacy = raw.get("ideam_legacy_intervals", [])
    if not isinstance(raw_legacy, list):
        raise ValueError("ideam_legacy_intervals debe ser una lista.")
    legacy_intervals = []
    for pair in raw_legacy:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(isinstance(value, int) for value in pair)
            or pair[0] >= pair[1]
        ):
            raise ValueError(
                "Cada intervalo legado IDEAM debe ser [inicio, fin] con "
                "inicio < fin."
            )
        legacy_intervals.append((pair[0], pair[1]))

    return CaseConfig(
        name=name.strip(),
        study_area=study_area.strip(),
        base_dir=base_dir,
        paths=paths,
        classes=tuple(classes),
        class_mapping=class_mapping_path,
        validation_year=validation_year,
        mapbiomas_pattern=patterns["mapbiomas"],
        ideam_annual_pattern=patterns["ideam_annual"],
        ideam_change_filename=patterns["ideam_change"],
        ideam_legacy_intervals=tuple(legacy_intervals),
    )
