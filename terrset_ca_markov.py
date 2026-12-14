"""Run TerrSet MARKOV/CA_MARKOV workflows for the Tibú MapBiomas and IDEAM cutouts."""

import argparse
import csv
import json
import math
import os
import re
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from case_config import load_case_config

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "datos"
PROCESSED_DIR = DATA_DIR / "processed" / "recortes_tibu"
INPUT_DIR = DATA_DIR / "input"
MAPBIOMAS_DIR = INPUT_DIR / "mapbiomas"
MAPBIOMAS_HISTORICAL_DIR = INPUT_DIR / "mapbiomas_historical"
MAPBIOMAS_ANNUAL_DIR = INPUT_DIR / "mapbiomas_2014_2024"
IDEAM_DIR = INPUT_DIR / "ideam"

MAPBIOMAS_FILENAME_PATTERN = "mapbiomas_tibu_{year}.tif"
IDEAM_ANNUAL_FILENAME_PATTERN = "ideam_tibu_{year}.tif"
IDEAM_CHANGE_FILENAME = "ideam_tibu_change_2017_2018.tif"
IDEAM_FILENAMES = {
    2013: IDEAM_ANNUAL_FILENAME_PATTERN.format(year=2013),
    "change_2017_2018": IDEAM_CHANGE_FILENAME,
    2023: IDEAM_ANNUAL_FILENAME_PATTERN.format(year=2023),
}
IDEAM_LEGACY_INTERVALS = ((2013, 2018), (2018, 2023))
PROPORTIONAL_ERROR = 0.15
BACKGROUND_OPTION = 1
CA_ITERATIONS = 10
CA_FILTER_TYPE = 1
NODATA_VALUE = 255


def filename_pattern_regex(pattern):
    if "{year}" not in pattern:
        raise ValueError(f"El patrón de archivo debe incluir {{year}}: {pattern}")
    escaped = re.escape(pattern).replace(re.escape("{year}"), r"(\d{4})")
    return re.compile(escaped)


def apply_case_config(case_config):
    """Aplica rutas del caso a los globals históricos del flujo tibu.

    Es un puente de la fase de extracción: el caso ya controla directorios,
    mapeo y etiquetas; los nombres de archivo y la lógica IDEAM aún se
    generalizan en las siguientes fases.
    """
    global DATA_DIR, INPUT_DIR, PROCESSED_DIR
    global MAPBIOMAS_DIR, MAPBIOMAS_HISTORICAL_DIR, MAPBIOMAS_ANNUAL_DIR
    global IDEAM_DIR, IDEAM_FILENAMES, IDEAM_LEGACY_INTERVALS
    global MAPBIOMAS_FILENAME_PATTERN, IDEAM_ANNUAL_FILENAME_PATTERN
    global IDEAM_CHANGE_FILENAME

    INPUT_DIR = case_config.paths["input"]
    DATA_DIR = INPUT_DIR.parent
    PROCESSED_DIR = case_config.paths["processed"]
    MAPBIOMAS_DIR = case_config.paths["mapbiomas"]
    MAPBIOMAS_HISTORICAL_DIR = case_config.paths["mapbiomas_historical"]
    MAPBIOMAS_ANNUAL_DIR = case_config.paths["mapbiomas_annual"]
    IDEAM_DIR = case_config.paths["ideam"]
    MAPBIOMAS_FILENAME_PATTERN = case_config.mapbiomas_pattern
    IDEAM_ANNUAL_FILENAME_PATTERN = case_config.ideam_annual_pattern
    IDEAM_CHANGE_FILENAME = case_config.ideam_change_filename
    IDEAM_FILENAMES = {
        2013: IDEAM_ANNUAL_FILENAME_PATTERN.format(year=2013),
        "change_2017_2018": IDEAM_CHANGE_FILENAME,
        2023: IDEAM_ANNUAL_FILENAME_PATTERN.format(year=2023),
    }
    IDEAM_LEGACY_INTERVALS = case_config.ideam_legacy_intervals


@dataclass(frozen=True)
class AnalysisJob:
    name: str
    map_t1: str
    map_t2: str
    periods_between_maps: int
    work_dir: Path
    validation_year: int | None = None


@dataclass(frozen=True)
class ModelParameters:
    proportional_error: float = PROPORTIONAL_ERROR
    ca_iterations: int = CA_ITERATIONS
    ca_filter_type: int = CA_FILTER_TYPE


def job_work_dir(job_name, experiment_label=None):
    if experiment_label is None:
        return PROCESSED_DIR / job_name
    return PROCESSED_DIR / "calibration_runs" / experiment_label / job_name


def validate_run_label(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value):
        raise argparse.ArgumentTypeError(
            "La etiqueta de ejecución solo puede incluir letras, números, "
            "guiones y guiones bajos (máximo 64 caracteres)."
        )
    return value


def run_module(idrisi, module_name, parameters):
    process_id = idrisi.RunModule(
        module_name,
        parameters,
        True,
        "",
        "",
        "",
        "",
        True,
    )
    if process_id <= 0:
        raise RuntimeError(
            f"TerrSet no devolvió un identificador de proceso válido para {module_name} "
            f"(resultado {process_id}). "
            "Revisa el mensaje de TerrSet y el archivo IDRISI32.log."
        )
    return process_id


def reclassify_ideam_annual_values(values):
    import numpy as np

    values = np.asarray(values)
    known_values = {0, 1, 2, 3, NODATA_VALUE}
    unknown_values = set(np.unique(values).tolist()) - known_values
    if unknown_values:
        raise ValueError(
            "El ráster IDEAM contiene códigos no reconocidos: "
            + ", ".join(str(value) for value in sorted(unknown_values))
        )

    result = np.full(values.shape, NODATA_VALUE, dtype=np.uint8)
    result[values == 1] = 1
    result[values == 2] = 2
    return result


def reclassify_ideam_change_values(values, endpoint):
    import numpy as np

    if endpoint not in ("start", "end"):
        raise ValueError(f"Extremo IDEAM no válido: {endpoint}")

    values = np.asarray(values)
    known_values = {0, 1, 2, 3, 4, 5, NODATA_VALUE}
    unknown_values = set(np.unique(values).tolist()) - known_values
    if unknown_values:
        raise ValueError(
            "El ráster IDEAM contiene códigos no reconocidos: "
            + ", ".join(str(value) for value in sorted(unknown_values))
        )

    result = np.full(values.shape, NODATA_VALUE, dtype=np.uint8)
    if endpoint == "start":
        result[np.isin(values, (1, 2))] = 1
        result[np.isin(values, (4, 5))] = 2
    else:
        result[np.isin(values, (1, 4))] = 1
        result[np.isin(values, (2, 5))] = 2
    return result


def create_mapbiomas_class_mapping(maps):
    import numpy as np

    class_codes = sorted(
        {
            int(code)
            for values in maps
            for code in np.unique(values)
            if code not in (0, 255)
        }
    )
    if not class_codes:
        raise ValueError("No se encontraron clases válidas en los mapas MapBiomas.")
    if len(class_codes) > 255:
        raise ValueError(
            "TerrSet CA_MARKOV solo admite clases ráster de tipo byte "
            "(máximo 255 clases)."
        )
    return {
        source_code: terrset_code
        for terrset_code, source_code in enumerate(class_codes, start=1)
    }


def read_mapbiomas_class_mapping(path):
    required_columns = {"source_code", "target_code"}
    class_mapping = {}
    with Path(path).open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not required_columns.issubset(reader.fieldnames or ()):
            raise ValueError(
                f"{path} debe incluir las columnas source_code y target_code."
            )
        for line_number, row in enumerate(reader, start=2):
            try:
                source_code = int(row["source_code"])
                target_code = int(row["target_code"])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Código no entero en {path}, línea {line_number}."
                ) from exc
            if source_code in (0, 255):
                raise ValueError(
                    f"El código fuente {source_code} en {path}, línea "
                    f"{line_number}, está reservado para fondo/NoData."
                )
            if target_code < 1 or target_code > 255:
                raise ValueError(
                    f"El código destino en {path}, línea {line_number}, "
                    "debe estar entre 1 y 255."
                )
            if source_code in class_mapping:
                raise ValueError(
                    f"El código fuente {source_code} está repetido en {path}."
                )
            class_mapping[source_code] = target_code

    if not class_mapping:
        raise ValueError(f"No hay reglas de reclasificación en {path}.")
    target_codes = sorted(set(class_mapping.values()))
    if target_codes != list(range(1, len(target_codes) + 1)):
        raise ValueError(
            f"Los códigos destino de {path} deben ser consecutivos desde 1."
        )
    return class_mapping


def validate_mapbiomas_class_mapping(class_mapping, maps):
    import numpy as np

    source_codes = {
        int(code)
        for values in maps
        for code in np.unique(values)
        if code not in (0, 255)
    }
    unmapped_codes = source_codes - set(class_mapping)
    if unmapped_codes:
        raise ValueError(
            "Faltan códigos MapBiomas en la tabla de reclasificación: "
            + ", ".join(str(code) for code in sorted(unmapped_codes))
        )


def reclassify_mapbiomas_values(values, class_mapping):
    import numpy as np

    values = np.asarray(values)
    unknown_values = set(np.unique(values).tolist()) - {0, 255} - set(
        class_mapping
    )
    if unknown_values:
        raise ValueError(
            "El ráster MapBiomas contiene códigos no reconocidos: "
            + ", ".join(str(value) for value in sorted(unknown_values))
        )

    result = np.zeros(values.shape, dtype=np.uint8)
    for source_code, terrset_code in class_mapping.items():
        result[values == source_code] = terrset_code
    return result


def write_mapbiomas_class_mapping(path, class_mapping):
    rows = ["TerrSet class,MapBiomas original code"]
    rows.extend(
        f"{terrset_code},{source_code}"
        for source_code, terrset_code in class_mapping.items()
    )
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def write_raster(output_path, template, values, nodata):
    import rasterio

    profile = template.profile.copy()
    profile.update(
        driver="GTiff",
        width=template.width,
        height=template.height,
        count=1,
        dtype="uint8",
        nodata=nodata,
        compress="LZW",
    )
    with rasterio.open(output_path, "w", **profile) as output:
        output.write(values, 1)


def discover_mapbiomas_jobs(
    class_mapping_path=None,
    period_filter="all",
    experiment_label=None,
):
    import rasterio

    period_years = None
    if period_filter != "all":
        start_text, end_text = period_filter.split("_")
        period_years = (int(start_text), int(end_text))

    input_dirs = [MAPBIOMAS_DIR, MAPBIOMAS_HISTORICAL_DIR]
    if period_years is not None:
        input_dirs.append(MAPBIOMAS_ANNUAL_DIR)
    input_dirs = list(dict.fromkeys(input_dirs))

    source_paths = {}
    pattern_regex = filename_pattern_regex(MAPBIOMAS_FILENAME_PATTERN)
    glob_pattern = MAPBIOMAS_FILENAME_PATTERN.format(year="*")
    for input_dir in input_dirs:
        if not input_dir.is_dir():
            continue
        for path in input_dir.glob(glob_pattern):
            match = pattern_regex.fullmatch(path.name)
            if match is None:
                continue
            year = int(match.group(1))
            if year in source_paths:
                raise ValueError(
                    f"Hay más de un ráster MapBiomas para {year}: "
                    f"{source_paths[year]} y {path}."
                )
            source_paths[year] = path

    if period_years is not None:
        missing_years = [
            year for year in period_years if year not in source_paths
        ]
        if missing_years:
            raise FileNotFoundError(
                "Faltan años MapBiomas para el intervalo "
                f"{period_filter}: "
                + ", ".join(str(year) for year in missing_years)
                + "."
            )
        start_year, end_year = period_years
        validation_year = end_year + (end_year - start_year)
        needed_years = set(period_years)
        if validation_year in source_paths:
            needed_years.add(validation_year)
        source_paths = {
            year: path
            for year, path in source_paths.items()
            if year in needed_years
        }

    if not source_paths:
        return []
    if len(source_paths) < 2:
        raise ValueError(
            "Se necesitan al menos dos GeoTIFF MapBiomas de años distintos "
            f"en {MAPBIOMAS_DIR} o {MAPBIOMAS_HISTORICAL_DIR}."
        )

    with ExitStack() as stack:
        datasets = {
            year: stack.enter_context(rasterio.open(path))
            for year, path in source_paths.items()
        }
        years = sorted(datasets)
        reference = datasets[years[0]]
        for year, dataset in datasets.items():
            if dataset.nodata != 255:
                raise ValueError(
                    f"El GeoTIFF MapBiomas de {year} debe tener NoData 255; "
                    f"se encontró {dataset.nodata}."
                )
            if (
                dataset.width != reference.width
                or dataset.height != reference.height
                or dataset.transform != reference.transform
                or dataset.crs != reference.crs
            ):
                raise ValueError(
                    f"El mapa MapBiomas de {year} no comparte la cuadrícula "
                    "de los demás años."
                )

        samples = {
            year: dataset.read(1)
            for year, dataset in datasets.items()
        }
        if class_mapping_path is None:
            class_mapping = create_mapbiomas_class_mapping(samples.values())
            output_tag = None
        else:
            class_mapping = read_mapbiomas_class_mapping(class_mapping_path)
            validate_mapbiomas_class_mapping(class_mapping, samples.values())
            output_tag = re.sub(
                r"[^A-Za-z0-9_-]+",
                "_",
                Path(class_mapping_path).stem,
            ).strip("_")
            if not output_tag:
                raise ValueError(
                    "El nombre de la tabla de clases no puede producir un "
                    "nombre de salida válido."
                )

        if period_years is None:
            selected_intervals = list(zip(years, years[1:]))
        else:
            selected_intervals = [period_years]
        if experiment_label is not None:
            for start_year, end_year in selected_intervals:
                interval = f"{start_year}_{end_year}"
                job_name = (
                    f"mapbiomas_{interval}"
                    if output_tag is None
                    else f"mapbiomas_{output_tag}_{interval}"
                )
                work_dir = job_work_dir(job_name, experiment_label)
                if work_dir.exists():
                    raise FileExistsError(
                        f"La carpeta de este ensayo ya existe: {work_dir}. "
                        "Usa otra etiqueta para no sobrescribir resultados."
                    )

        jobs = []
        for start_year, end_year in selected_intervals:
            interval = f"{start_year}_{end_year}"
            periods_between_maps = end_year - start_year
            validation_year = end_year + periods_between_maps
            if validation_year not in datasets:
                validation_year = None
            if output_tag is None:
                job_name = f"mapbiomas_{interval}"
            else:
                job_name = f"mapbiomas_{output_tag}_{interval}"
            work_dir = job_work_dir(job_name, experiment_label)
            work_dir.mkdir(parents=True, exist_ok=experiment_label is None)
            map_t1 = f"mapbiomas_{start_year}.tif"
            map_t2 = f"mapbiomas_{end_year}.tif"
            years_to_write = {start_year, end_year}
            if validation_year is not None:
                years_to_write.add(validation_year)
            for year in sorted(years_to_write):
                output_name = f"mapbiomas_{year}.tif"
                write_raster(
                    work_dir / output_name,
                    reference,
                    reclassify_mapbiomas_values(
                        samples[year],
                        class_mapping,
                    ),
                    nodata=0,
                )
            write_mapbiomas_class_mapping(
                work_dir / "mapbiomas_class_mapping.csv",
                class_mapping,
            )
            jobs.append(
                AnalysisJob(
                    name=job_name,
                    map_t1=map_t1,
                    map_t2=map_t2,
                    periods_between_maps=periods_between_maps,
                    work_dir=work_dir,
                    validation_year=validation_year,
                )
            )
        return jobs


def ideam_reclass_rules(reclass_type):
    rules = {
        "annual": ((1, 1, 1), (2, 2, 2), (0, 3, 3)),
        "change_start": (
            (1, 1, 1),
            (1, 2, 2),
            (2, 4, 4),
            (2, 5, 5),
            (0, 3, 3),
        ),
        "change_end": (
            (1, 1, 1),
            (2, 2, 2),
            (1, 4, 4),
            (2, 5, 5),
            (0, 3, 3),
        ),
    }
    if reclass_type not in rules:
        raise ValueError(f"Tipo de reclasificación IDEAM no válido: {reclass_type}")

    rows = [
        f"{new} {minimum} {maximum}"
        for new, minimum, maximum in rules[reclass_type]
    ]
    return "\n".join((*rows, "-9999", ""))


def prepare_ideam_raster(idrisi, work_dir, source_path, output_name, reclass_type):
    if not idrisi.SetWorkingDir(str(work_dir.resolve()) + os.sep):
        raise RuntimeError(f"TerrSet no aceptó la carpeta de trabajo: {work_dir}")

    source_name = f"{Path(output_name).stem}_source.rst"
    source_raster = work_dir / source_name
    if idrisi_raster_needs_import(source_path, source_raster):
        for stale_path in (
            source_raster,
            source_raster.with_suffix(".rdc"),
            source_raster.with_suffix(".ref"),
        ):
            if stale_path.exists():
                stale_path.unlink()
        run_module(
            idrisi,
            "GEOTIFF",
            f"1*{source_path.resolve()}*{source_name}",
        )
    validate_idrisi_output(source_raster, "GEOTIFF")

    rules_path = work_dir / f"{Path(output_name).stem}.rcl"
    rules_path.write_text(ideam_reclass_rules(reclass_type), encoding="ascii")
    output_path = work_dir / output_name
    for stale_path in (
        output_path,
        output_path.with_suffix(".rdc"),
        output_path.with_suffix(".ref"),
    ):
        if stale_path.exists():
            stale_path.unlink()

    reclass_parameters = "*".join(
        ("I", source_name, output_name, "3", rules_path.name, "1")
    )
    run_module(idrisi, "RECLASS", reclass_parameters)
    validate_idrisi_output(output_path, "RECLASS")


def prepare_ideam_job_inputs(idrisi, job):
    if job.name == "ideam_2013_2018":
        raster_specs = (
            (job.map_t1, IDEAM_FILENAMES[2013], "annual"),
            (
                job.map_t2,
                IDEAM_FILENAMES["change_2017_2018"],
                "change_end",
            ),
        )
    elif job.name == "ideam_2018_2023":
        # El intervalo 2018-2023 debe partir del estado de 2018 (change_end),
        # no del de 2017 (change_start): con change_start el intervalo real
        # sería 2017-2023 (seis años) aunque el trabajo se rotule como cinco.
        raster_specs = (
            (
                job.map_t1,
                IDEAM_FILENAMES["change_2017_2018"],
                "change_end",
            ),
            (job.map_t2, IDEAM_FILENAMES[2023], "annual"),
        )
    else:
        match = re.fullmatch(r"ideam_(\d{4})_(\d{4})", job.name)
        if match is None:
            raise ValueError(f"Trabajo IDEAM no reconocido: {job.name}")
        start_year, end_year = map(int, match.groups())
        raster_specs = [
            (
                job.map_t1,
                IDEAM_ANNUAL_FILENAME_PATTERN.format(year=start_year),
                "annual",
            ),
            (
                job.map_t2,
                IDEAM_ANNUAL_FILENAME_PATTERN.format(year=end_year),
                "annual",
            ),
        ]
        if job.validation_year is not None:
            raster_specs.append(
                (
                    f"ideam_{job.validation_year}.rst",
                    IDEAM_ANNUAL_FILENAME_PATTERN.format(
                        year=job.validation_year
                    ),
                    "annual",
                )
            )

    for output_name, source_name, reclass_type in raster_specs:
        prepare_ideam_raster(
            idrisi,
            job.work_dir,
            IDEAM_DIR / source_name,
            output_name,
            reclass_type,
        )


def discover_ideam_jobs(experiment_label=None, period_filter="all"):
    import numpy as np
    import rasterio

    legacy_intervals = IDEAM_LEGACY_INTERVALS
    legacy_period = period_filter in {
        f"{start_year}_{end_year}"
        for start_year, end_year in legacy_intervals
    } or (period_filter == "all" and bool(legacy_intervals))

    if legacy_period:
        source_paths = {
            year: IDEAM_DIR / filename
            for year, filename in IDEAM_FILENAMES.items()
        }
        intervals = (
            legacy_intervals
            if period_filter == "all"
            else tuple(
                interval
                for interval in legacy_intervals
                if f"{interval[0]}_{interval[1]}" == period_filter
            )
        )
        known_values = {
            2013: {0, 1, 2, 3, 255},
            "change_2017_2018": {0, 1, 2, 3, 4, 5, 255},
            2023: {0, 1, 2, 3, 255},
        }
        reference_key = 2013
    elif period_filter == "all":
        pattern_regex = filename_pattern_regex(IDEAM_ANNUAL_FILENAME_PATTERN)
        glob_pattern = IDEAM_ANNUAL_FILENAME_PATTERN.format(year="*")
        years = []
        if IDEAM_DIR.is_dir():
            for path in IDEAM_DIR.glob(glob_pattern):
                match = pattern_regex.fullmatch(path.name)
                if match is not None:
                    years.append(int(match.group(1)))
        years = sorted(set(years))
        if len(years) < 2:
            return []
        source_paths = {
            year: IDEAM_DIR / IDEAM_ANNUAL_FILENAME_PATTERN.format(year=year)
            for year in years
        }
        intervals = tuple(zip(years, years[1:]))
        known_values = {
            year: {0, 1, 2, 3, 255} for year in source_paths
        }
        reference_key = years[0]
    else:
        start_year, end_year = (
            int(value) for value in period_filter.split("_")
        )
        validation_year = end_year + (end_year - start_year)
        source_paths = {}
        for year in (start_year, end_year, validation_year):
            path = IDEAM_DIR / IDEAM_ANNUAL_FILENAME_PATTERN.format(year=year)
            if path.is_file():
                source_paths[year] = path
        missing_paths = [
            IDEAM_DIR / IDEAM_ANNUAL_FILENAME_PATTERN.format(year=year)
            for year in (start_year, end_year)
            if year not in source_paths
        ]
        if missing_paths:
            raise FileNotFoundError(
                "Faltan recortes IDEAM anuales en "
                f"{IDEAM_DIR}: "
                + ", ".join(path.name for path in missing_paths)
                + "."
            )
        intervals = ((start_year, end_year),)
        known_values = {
            year: {0, 1, 2, 3, 255} for year in source_paths
        }
        reference_key = start_year

    present_paths = [path for path in source_paths.values() if path.is_file()]
    if not present_paths:
        return []
    missing_paths = [path for path in source_paths.values() if not path.is_file()]
    if missing_paths:
        raise FileNotFoundError(
            "Faltan recortes IDEAM en "
            f"{IDEAM_DIR}: {', '.join(path.name for path in missing_paths)}."
        )

    with ExitStack() as stack:
        datasets = {
            key: stack.enter_context(rasterio.open(path))
            for key, path in source_paths.items()
        }
        reference = datasets[reference_key]
        for key, dataset in datasets.items():
            if dataset.nodata != 0:
                raise ValueError(
                    f"El recorte IDEAM {key} debe tener NoData 0; "
                    f"se encontró {dataset.nodata}."
                )
            if (
                dataset.width != reference.width
                or dataset.height != reference.height
                or dataset.transform != reference.transform
                or dataset.crs != reference.crs
            ):
                raise ValueError(
                    f"El recorte IDEAM {key} no comparte cuadrícula con "
                    "los demás años."
                )

        for key, dataset in datasets.items():
            values = set(np.unique(dataset.read(1)).tolist())
            unknown_values = values - known_values[key]
            if unknown_values:
                raise ValueError(
                    f"El recorte IDEAM {source_paths[key].name} contiene "
                    "códigos no reconocidos: "
                    + ", ".join(str(value) for value in sorted(unknown_values))
                )

    if experiment_label is not None:
        for start_year, end_year in intervals:
            job_name = f"ideam_{start_year}_{end_year}"
            work_dir = job_work_dir(job_name, experiment_label)
            if work_dir.exists():
                raise FileExistsError(
                    f"La carpeta de este ensayo ya existe: {work_dir}. "
                    "Usa otra etiqueta para no sobrescribir resultados."
                )

    jobs = []
    for start_year, end_year in intervals:
        job_name = f"ideam_{start_year}_{end_year}"
        validation_year = None
        if not legacy_period:
            candidate = end_year + (end_year - start_year)
            if candidate in source_paths:
                validation_year = candidate
        work_dir = job_work_dir(job_name, experiment_label)
        work_dir.mkdir(parents=True, exist_ok=experiment_label is None)
        jobs.append(
            AnalysisJob(
                name=job_name,
                map_t1=f"ideam_{start_year}.rst",
                map_t2=f"ideam_{end_year}.rst",
                periods_between_maps=end_year - start_year,
                work_dir=work_dir,
                validation_year=validation_year,
            )
        )
    return jobs


def validate_map_pair(job):
    first = job.work_dir / job.map_t1
    second = job.work_dir / job.map_t2
    if first.suffix.lower() == ".rst" and second.suffix.lower() == ".rst":
        def idrisi_geometry(raster_path):
            descriptor_path = raster_path.with_suffix(".rdc")
            if not descriptor_path.is_file():
                raise FileNotFoundError(
                    f"No se encontró el descriptor IDRISI {descriptor_path}."
                )
            fields = {}
            for line in descriptor_path.read_text(
                encoding="latin-1"
            ).splitlines():
                key, separator, value = line.partition(":")
                if separator:
                    fields[key.strip().lower()] = value.strip()
            return {
                key: fields.get(key)
                for key in (
                    "columns",
                    "rows",
                    "ref. units",
                    "min. x",
                    "max. x",
                    "min. y",
                    "max. y",
                    "resolution",
                )
            }

        if idrisi_geometry(first) != idrisi_geometry(second):
            raise ValueError(
                f"Los mapas IDRISI de entrada de {job.name} no comparten "
                "cuadrícula y extensión."
            )
        return

    import rasterio

    with rasterio.open(first) as raster_t1, rasterio.open(second) as raster_t2:
        if (
            raster_t1.width != raster_t2.width
            or raster_t1.height != raster_t2.height
            or raster_t1.transform != raster_t2.transform
            or raster_t1.crs != raster_t2.crs
        ):
            raise ValueError(
                f"Los mapas de entrada de {job.name} no comparten cuadrícula, "
                "extensión y sistema de coordenadas."
            )


def idrisi_raster_needs_import(source_path, idrisi_raster_path):
    return (
        not idrisi_raster_path.is_file()
        or source_path.stat().st_mtime_ns > idrisi_raster_path.stat().st_mtime_ns
    )


def validate_idrisi_output(raster_path, module_name):
    if not raster_path.is_file():
        raise FileNotFoundError(
            f"{module_name} terminó, pero no se encontró {raster_path}."
        )
    descriptor_path = raster_path.with_suffix(".rdc")
    if not descriptor_path.is_file():
        raise FileNotFoundError(
            f"{module_name} dejó {raster_path}, pero falta el descriptor "
            f"{descriptor_path}; el ráster está incompleto."
        )


def normalize_idrisi_reference(job):
    rdc_paths = (
        (job.work_dir / job.map_t1).with_suffix(".rdc"),
        (job.work_dir / job.map_t2).with_suffix(".rdc"),
    )
    reference_names = []
    for rdc_path in rdc_paths:
        lines = rdc_path.read_text(encoding="latin-1").splitlines()
        reference_line = next(
            (line for line in lines if line.lower().startswith("ref. system")),
            None,
        )
        if reference_line is None:
            raise ValueError(f"No se encontró el sistema de referencia en {rdc_path}.")
        reference_names.append(reference_line.split(":", 1)[1].strip())

    if reference_names[0] == reference_names[1]:
        return

    reference_paths = (
        job.work_dir / f"{reference_names[0]}.ref",
        job.work_dir / f"{reference_names[1]}.ref",
    )
    reference_contents = []
    for reference_path in reference_paths:
        if not reference_path.is_file():
            raise FileNotFoundError(
                f"No se encontró la definición de coordenadas {reference_path}."
            )
        reference_contents.append(
            reference_path.read_text(encoding="latin-1").splitlines()
        )

    normalized_reference_contents = [
        [line for line in lines if not line.lower().startswith("ref. system")]
        for lines in reference_contents
    ]
    if normalized_reference_contents[0] != normalized_reference_contents[1]:
        raise ValueError(
            f"Los mapas de {job.name} tienen definiciones de coordenadas distintas; "
            "no se pueden combinar en MARKOV."
        )

    common_reference_name = f"common_{job.name}"
    common_reference_path = job.work_dir / f"{common_reference_name}.ref"
    common_reference_lines = reference_contents[0]
    reference_header_index = next(
        index
        for index, line in enumerate(common_reference_lines)
        if line.lower().startswith("ref. system")
    )
    common_reference_lines[reference_header_index] = (
        f"ref. system : {common_reference_name}"
    )
    common_reference_path.write_text(
        "\n".join(common_reference_lines) + "\n",
        encoding="latin-1",
    )

    for rdc_path in rdc_paths:
        lines = rdc_path.read_text(encoding="latin-1").splitlines()
        for index, line in enumerate(lines):
            if line.lower().startswith("ref. system"):
                lines[index] = f"ref. system : {common_reference_name}"
                break
        rdc_path.write_text("\n".join(lines) + "\n", encoding="latin-1")


def align_suitability_reference(job, suitability_group):
    """Alinea el .rdc de las imágenes de idoneidad con el mapa t2.

    CA_MARKOV compara el sistema/unidades de los mapas temporales con las
    imágenes de idoneidad. Las imágenes importadas por GEOTIFF pueden quedar
    con ``plane`` aunque el mapa IDEAM tenga el sistema en blanco; esta función
    copia la definición de referencia del t2 a cada imagen del grupo.
    """
    group_path = job.work_dir / suitability_group
    lines = group_path.read_text(encoding="ascii").splitlines()
    count = int(lines[0].strip())
    names = [line.strip() for line in lines[1 : 1 + count]]
    if len(names) != count:
        raise ValueError(f"El grupo de idoneidad {group_path} está incompleto.")

    t2_rdc = (job.work_dir / job.map_t2).with_suffix(".rdc")
    t2_lines = t2_rdc.read_text(encoding="latin-1").splitlines()

    def reference_line(lines_to_search, key):
        return next(
            (
                line
                for line in lines_to_search
                if line.lower().startswith(key)
            ),
            None,
        )

    reference_lines = {
        "ref. system": reference_line(t2_lines, "ref. system"),
        "ref. units": reference_line(t2_lines, "ref. units"),
    }
    for name in names:
        rdc_path = (job.work_dir / name).with_suffix(".rdc")
        rdc_lines = rdc_path.read_text(encoding="latin-1").splitlines()
        for key, reference_value in reference_lines.items():
            if reference_value is None:
                continue
            for index, line in enumerate(rdc_lines):
                if line.lower().startswith(key):
                    rdc_lines[index] = reference_value
                    break
        rdc_path.write_text("\n".join(rdc_lines) + "\n", encoding="latin-1")


def discover_jobs(
    source_filter,
    period_filter="all",
    mapbiomas_class_map=None,
    experiment_label=None,
):
    jobs = []
    if source_filter in ("all", "mapbiomas"):
        jobs.extend(
            discover_mapbiomas_jobs(
                class_mapping_path=mapbiomas_class_map,
                period_filter=period_filter,
                experiment_label=experiment_label,
            )
        )

    if source_filter in ("all", "ideam"):
        ideam_jobs = discover_ideam_jobs(
            experiment_label=experiment_label,
            period_filter=period_filter,
        )
        jobs.extend(ideam_jobs)

    return jobs


def run_analysis(idrisi, job, model_parameters=None, suitability_group=None):
    model_parameters = model_parameters or ModelParameters()
    working_dir = str(job.work_dir.resolve()) + os.sep
    if not idrisi.SetWorkingDir(working_dir):
        raise RuntimeError(f"TerrSet no aceptó la carpeta de trabajo: {working_dir}")

    for raster_name in (job.map_t1, job.map_t2):
        raster_path = job.work_dir / raster_name
        if raster_path.suffix.lower() == ".rst":
            validate_idrisi_output(raster_path, "RECLASS")
            continue
        idrisi_raster_path = raster_path.with_suffix(".rst")
        if not raster_path.is_file():
            raise FileNotFoundError(f"No se encontró el GeoTIFF de entrada: {raster_path}")
        if idrisi_raster_needs_import(raster_path, idrisi_raster_path):
            if idrisi_raster_path.exists():
                print(f"Actualizando {raster_name} en formato IDRISI...")
            else:
                print(f"Importando {raster_name} a formato IDRISI...")
            for stale_path in (
                idrisi_raster_path,
                idrisi_raster_path.with_suffix(".rdc"),
                idrisi_raster_path.with_suffix(".ref"),
            ):
                if stale_path.exists():
                    stale_path.unlink()
            run_module(
                idrisi,
                "GEOTIFF",
                f"1*{raster_name}*{idrisi_raster_path.name}",
            )
            if not idrisi_raster_path.is_file():
                raise FileNotFoundError(
                    f"GEOTIFF terminó, pero no se encontró {idrisi_raster_path}."
                )

    map_t1 = job.work_dir / job.map_t1
    map_t2 = job.work_dir / job.map_t2
    idrisi_map_t1 = map_t1.with_suffix(".rst").name
    idrisi_map_t2 = map_t2.with_suffix(".rst").name
    validate_map_pair(job)
    normalize_idrisi_reference(job)
    if suitability_group is not None and suitability_group != f"markov_{job.name}.rgf":
        align_suitability_reference(job, suitability_group)

    markov_prefix = f"markov_{job.name}"
    transition_areas_file = f"{markov_prefix}transition_areas.txt"
    if suitability_group is None:
        suitability_group = f"{markov_prefix}.rgf"
    output_map = f"proyeccion_{job.name}.rst"
    markov_parameters = "*".join(
        (
            idrisi_map_t1,
            idrisi_map_t2,
            markov_prefix,
            str(BACKGROUND_OPTION),
            str(model_parameters.proportional_error),
            str(job.periods_between_maps),
            str(job.periods_between_maps),
        )
    )

    print(f"Ejecutando MARKOV para {job.name}...")
    run_module(idrisi, "MARKOV", markov_parameters)
    transition_areas_path = job.work_dir / transition_areas_file
    suitability_group_path = job.work_dir / suitability_group
    if not transition_areas_path.is_file():
        raise FileNotFoundError(
            f"MARKOV terminó, pero no se encontró {transition_areas_path}."
        )
    if not suitability_group_path.is_file():
        raise FileNotFoundError(
            f"No se encontró el grupo de idoneidad {suitability_group_path}."
        )

    ca_markov_parameters = "*".join(
        (
            idrisi_map_t2,
            transition_areas_file,
            suitability_group,
            output_map,
            str(model_parameters.ca_iterations),
            str(model_parameters.ca_filter_type),
        )
    )
    output_path = job.work_dir / output_map
    for stale_path in (output_path, output_path.with_suffix(".rdc")):
        if stale_path.exists():
            stale_path.unlink()

    print(f"Ejecutando CA_MARKOV para {job.name}...")
    run_module(idrisi, "CA_MARKOV", ca_markov_parameters)
    validate_idrisi_output(output_path, "CA_MARKOV")
    print(f"Listo. Resultado: {output_path}")


def prepare_mapbiomas_validation_raster(idrisi, job, year):
    source_path = job.work_dir / f"mapbiomas_{year}.tif"
    if not source_path.is_file():
        raise FileNotFoundError(
            f"No se encontró el mapa MapBiomas observado {source_path}."
        )
    working_dir = str(job.work_dir.resolve()) + os.sep
    if not idrisi.SetWorkingDir(working_dir):
        raise RuntimeError(f"TerrSet no aceptó la carpeta de trabajo: {working_dir}")

    output_path = source_path.with_suffix(".rst")
    if idrisi_raster_needs_import(source_path, output_path):
        for stale_path in (
            output_path,
            output_path.with_suffix(".rdc"),
            output_path.with_suffix(".ref"),
        ):
            if stale_path.exists():
                stale_path.unlink()
        print(f"Importando el mapa observado {source_path.name} a IDRISI...")
        run_module(
            idrisi,
            "GEOTIFF",
            f"1*{source_path.name}*{output_path.name}",
        )
    validate_idrisi_output(output_path, "GEOTIFF")
    return output_path


def write_experiment_manifest(job, model_parameters, class_mapping_path, run_label):
    manifest = {
        "run_label": run_label or "default",
        "job": job.name,
        "interval": [
            int(year) for year in job.name.rsplit("_", 2)[-2:]
        ],
        "validation_year": job.validation_year,
        "parameters": {
            "proportional_error": model_parameters.proportional_error,
            "ca_iterations": model_parameters.ca_iterations,
            "ca_filter_type": model_parameters.ca_filter_type,
        },
        "mapbiomas_class_map": (
            str(Path(class_mapping_path).resolve())
            if class_mapping_path is not None
            else None
        ),
        "inputs": [
            str((job.work_dir / map_name).resolve())
            for map_name in (job.map_t1, job.map_t2)
        ],
    }
    manifest_path = job.work_dir / "experiment.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def _add_experiment_metadata(report_dir, manifest):
    summary_path = report_dir / "summary.json"
    with summary_path.open(encoding="utf-8") as source:
        report = json.load(source)
    report["experiment"] = manifest
    summary_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def validate_mapbiomas_job(job, manifest, class_labels=None):
    if job.validation_year is None:
        return
    from validate_landcover import validate_maps

    reference_path = job.work_dir / f"mapbiomas_{job.validation_year}.rst"
    prediction_path = job.work_dir / f"proyeccion_{job.name}.rst"
    baseline_path = (job.work_dir / job.map_t2).with_suffix(".rst")
    reports_dir = job.work_dir / "validation"
    class_labels = class_labels or {1: "Bosque", 2: "No bosque"}

    projection_report_dir = reports_dir / "projection_vs_observed"
    validate_maps(
        prediction_path,
        reference_path,
        projection_report_dir,
        baseline_path=baseline_path,
        excluded_values=(0,),
        class_labels=class_labels,
        write_error_map=True,
    )
    _add_experiment_metadata(projection_report_dir, manifest)

    persistence_report_dir = reports_dir / "persistence_vs_observed"
    validate_maps(
        baseline_path,
        reference_path,
        persistence_report_dir,
        excluded_values=(0,),
        class_labels=class_labels,
    )
    _add_experiment_metadata(persistence_report_dir, manifest)


def validate_ideam_job(job, manifest, class_labels=None):
    if job.validation_year is None:
        return
    from validate_landcover import validate_maps

    reference_path = job.work_dir / f"ideam_{job.validation_year}.rst"
    prediction_path = job.work_dir / f"proyeccion_{job.name}.rst"
    baseline_path = (job.work_dir / job.map_t2).with_suffix(".rst")
    reports_dir = job.work_dir / "validation"
    class_labels = class_labels or {1: "Bosque", 2: "No bosque"}

    projection_report_dir = reports_dir / "projection_vs_observed"
    validate_maps(
        prediction_path,
        reference_path,
        projection_report_dir,
        baseline_path=baseline_path,
        excluded_values=(0,),
        class_labels=class_labels,
        write_error_map=True,
    )
    _add_experiment_metadata(projection_report_dir, manifest)

    persistence_report_dir = reports_dir / "persistence_vs_observed"
    validate_maps(
        baseline_path,
        reference_path,
        persistence_report_dir,
        excluded_values=(0,),
        class_labels=class_labels,
    )
    _add_experiment_metadata(persistence_report_dir, manifest)


def revalidate_existing_mapbiomas_runs(run_label, period_filter="all"):
    run_dir = PROCESSED_DIR / "calibration_runs" / validate_run_label(run_label)
    if not run_dir.is_dir():
        raise FileNotFoundError(f"No existe la ejecución etiquetada {run_dir}.")

    manifests = sorted(run_dir.glob("*/experiment.json"))
    validated = 0
    idrisi = None
    for manifest_path in manifests:
        with manifest_path.open(encoding="utf-8") as source:
            manifest = json.load(source)
        interval = manifest.get("interval")
        if (
            period_filter != "all"
            and interval is not None
            and "_".join(str(year) for year in interval) != period_filter
        ):
            continue
        if manifest.get("validation_year") is None:
            continue
        inputs = manifest.get("inputs")
        if not isinstance(inputs, list) or len(inputs) != 2:
            raise ValueError(
                f"El manifiesto no contiene los dos mapas de entrada: "
                f"{manifest_path}"
            )
        if not isinstance(interval, list) or len(interval) != 2:
            raise ValueError(
                f"El manifiesto no contiene un intervalo válido: {manifest_path}"
            )

        job = AnalysisJob(
            name=manifest["job"],
            map_t1=Path(inputs[0]).name,
            map_t2=Path(inputs[1]).name,
            periods_between_maps=int(interval[1]) - int(interval[0]),
            work_dir=manifest_path.parent,
            validation_year=int(manifest["validation_year"]),
        )
        print(f"Revalidando {job.name} en {job.work_dir}...")
        validate_idrisi_output(
            job.work_dir / f"proyeccion_{job.name}.rst",
            "CA_MARKOV",
        )
        validate_idrisi_output(
            (job.work_dir / job.map_t2).with_suffix(".rst"),
            "GEOTIFF",
        )
        observed_geotiff = (
            job.work_dir / f"mapbiomas_{job.validation_year}.tif"
        )
        observed_idrisi = observed_geotiff.with_suffix(".rst")
        if not observed_geotiff.is_file():
            raise FileNotFoundError(
                f"No se encontró el mapa observado {observed_geotiff}."
            )
        if idrisi_raster_needs_import(observed_geotiff, observed_idrisi):
            if idrisi is None:
                try:
                    import win32com.client
                    import pywintypes
                except ImportError as exc:
                    raise RuntimeError(
                        "Se requiere pywin32 y TerrSet para importar el mapa "
                        "observado pendiente."
                    ) from exc
                try:
                    idrisi = win32com.client.Dispatch(
                        "IDRISI32.IdrisiAPIServer"
                    )
                except pywintypes.com_error as exc:
                    raise RuntimeError(
                        "No se pudo iniciar la API COM de TerrSet para importar "
                        f"{observed_geotiff}. Abre TerrSet y vuelve a intentar."
                    ) from exc
            prepare_mapbiomas_validation_raster(
                idrisi,
                job,
                job.validation_year,
            )
        else:
            validate_idrisi_output(observed_idrisi, "GEOTIFF")
        validate_mapbiomas_job(job, manifest)
        validated += 1

    if validated == 0:
        raise FileNotFoundError(
            f"No hay manifiestos MapBiomas pendientes de validación para "
            f"{run_label} y período {period_filter}."
        )


def parse_period_argument(value):
    if value == "all":
        return value
    if not re.fullmatch(r"\d{4}_\d{4}", value):
        raise argparse.ArgumentTypeError(
            "El período debe tener el formato AÑO_INICIAL_AÑO_FINAL."
        )
    start_year, end_year = map(int, value.split("_"))
    if start_year >= end_year:
        raise argparse.ArgumentTypeError(
            "El año final del período debe ser posterior al año inicial."
        )
    return value


def parse_proportional_error(value):
    try:
        result = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "El error proporcional debe ser numérico."
        ) from exc
    if not math.isfinite(result) or not 0 <= result <= 1:
        raise argparse.ArgumentTypeError(
            "El error proporcional debe estar entre 0 y 1."
        )
    return result


def positive_integer(value):
    try:
        result = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Debe ser un entero positivo.") from exc
    if result < 1:
        raise argparse.ArgumentTypeError("Debe ser un entero positivo.")
    return result


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Procesa un caso de cobertura con TerrSet MARKOV/CA_MARKOV."
        )
    )
    parser.add_argument(
        "--case-config",
        type=Path,
        default=PROJECT_ROOT / "configs" / "tibu_case.json",
        help=(
            "Configuración del caso (rutas, clases y mapeo); por defecto "
            "configs/tibu_case.json."
        ),
    )
    parser.add_argument(
        "--source",
        choices=("all", "mapbiomas", "ideam"),
        default="all",
        help="Fuente de datos a probar; por defecto detecta ambas.",
    )
    parser.add_argument(
        "--period",
        type=parse_period_argument,
        default="all",
        help=(
            "Intervalo inicio_fin (por ejemplo 2003_2008); por defecto "
            "procesa todos los pares consecutivos disponibles."
        ),
    )
    parser.add_argument(
        "--mapbiomas-class-map",
        type=Path,
        help=(
            "CSV opcional con columnas source_code,target_code para "
            "reclasificar clases originales MapBiomas."
        ),
    )
    parser.add_argument(
        "--proportional-error",
        type=parse_proportional_error,
        default=PROPORTIONAL_ERROR,
        help=(
            "Error proporcional para MARKOV (valor entre 0 y 1; "
            f"por defecto {PROPORTIONAL_ERROR})."
        ),
    )
    parser.add_argument(
        "--ca-iterations",
        type=positive_integer,
        default=CA_ITERATIONS,
        help=f"Número de iteraciones CA_MARKOV (por defecto {CA_ITERATIONS}).",
    )
    parser.add_argument(
        "--ca-filter-type",
        type=positive_integer,
        default=CA_FILTER_TYPE,
        help=(
            "Tipo de filtro CA_MARKOV admitido por la instalación de TerrSet "
            f"(por defecto {CA_FILTER_TYPE})."
        ),
    )
    parser.add_argument(
        "--run-label",
        type=validate_run_label,
        help=(
            "Etiqueta nueva para guardar este ensayo bajo "
            "datos\\processed\\recortes_tibu\\calibration_runs; no reutilices "
            "etiquetas existentes."
        ),
    )
    parser.add_argument(
        "--mce",
        action="store_true",
        help=(
            "Usa una superficie de idoneidad logística (pesos MCE) en lugar "
            "del grupo plano class_1/class_2 de MARKOV. Requiere --run-label."
        ),
    )
    parser.add_argument(
        "--mce-weights",
        type=Path,
        help=(
            "Ruta a weights.json de mce_weights.py; por defecto "
            "datos/processed/recortes_tibu/mce/weights.json."
        ),
    )
    parser.add_argument(
        "--mce-drivers",
        type=Path,
        help=(
            "Carpeta de drivers MCE; por defecto "
            "datos/processed/recortes_tibu/mce/drivers."
        ),
    )
    parser.add_argument(
        "--revalidate-existing",
        action="store_true",
        help=(
            "Recalcula los informes de validación de una etiqueta existente "
            "sin volver a ejecutar TerrSet; requiere --run-label."
        ),
    )
    return parser.parse_args()


def main():
    args = parse_args()
    try:
        case_config = (
            load_case_config(args.case_config) if args.case_config else None
        )
    except (OSError, ValueError) as exc:
        raise SystemExit(
            f"No se pudo cargar la configuración del caso: {exc}"
        ) from exc
    if case_config is not None:
        apply_case_config(case_config)
    class_mapping = args.mapbiomas_class_map
    if class_mapping is None and case_config is not None:
        class_mapping = case_config.class_mapping
    if args.revalidate_existing:
        if args.run_label is None:
            raise SystemExit(
                "--revalidate-existing requiere la etiqueta existente "
                "mediante --run-label."
            )
        revalidate_existing_mapbiomas_runs(args.run_label, args.period)
        return
    if args.mapbiomas_class_map and args.source == "ideam":
        raise SystemExit("--mapbiomas-class-map requiere --source mapbiomas o all.")
    model_parameters = ModelParameters(
        proportional_error=args.proportional_error,
        ca_iterations=args.ca_iterations,
        ca_filter_type=args.ca_filter_type,
    )
    if (
        model_parameters != ModelParameters()
        and args.run_label is None
    ):
        raise SystemExit(
            "Al cambiar parámetros, proporciona --run-label para guardar los "
            "resultados en una carpeta nueva y no sobrescribir la línea base."
        )
    if args.mce and args.run_label is None:
        raise SystemExit(
            "--mce requiere --run-label para guardar la corrida con idoneidad "
            "en una carpeta nueva."
        )
    try:
        import win32com.client
        import rasterio
    except ImportError as exc:
        raise SystemExit(
            "Falta una dependencia. Activa el entorno virtual e instala "
            "`python -m pip install -r requirements.txt`."
        ) from exc

    jobs = discover_jobs(
        args.source,
        period_filter=args.period,
        mapbiomas_class_map=class_mapping,
        experiment_label=args.run_label,
    )
    if not jobs:
        if args.period != "all":
            raise FileNotFoundError(
                f"No se encontró el intervalo {args.period} para la fuente "
                f"{args.source}."
            )
        raise FileNotFoundError(
            "No se encontraron intervalos para procesar. MapBiomas requiere "
            "al menos dos GeoTIFF anuales consecutivos en "
            f"{MAPBIOMAS_DIR} o {MAPBIOMAS_HISTORICAL_DIR}; IDEAM requiere "
            f"sus tres GeoTIFF configurados en {IDEAM_DIR}."
        )

    print("Flujos de prueba detectados:")
    for job in jobs:
        print(f"- {job.name}: {job.work_dir}")
    print(
        "Parámetros: "
        f"error proporcional={model_parameters.proportional_error}, "
        f"iteraciones CA_MARKOV={model_parameters.ca_iterations}, "
        f"filtro CA_MARKOV={model_parameters.ca_filter_type}"
    )
    print(
        f"Se procesarán los recortes completos de "
        f"{case_config.study_area if case_config else 'Tibú'}. En los intervalos "
        "IDEAM legado, 2018 se deriva del mapa de cambio 2017-2018 mediante RECLASS."
    )

    idrisi = win32com.client.Dispatch("IDRISI32.IdrisiAPIServer")
    for job in jobs:
        manifest = write_experiment_manifest(
            job,
            model_parameters,
            class_mapping,
            args.run_label,
        )
        if job.name.startswith("ideam_"):
            prepare_ideam_job_inputs(idrisi, job)
        suitability_group = None
        if args.mce:
            from mce_suitability import build_suitability_group

            options = {}
            weights_path = args.mce_weights
            driver_dir = args.mce_drivers
            if case_config is not None:
                weights_path = weights_path or case_config.paths.get("mce_weights")
                driver_dir = driver_dir or case_config.paths.get("mce_drivers")
            if weights_path is not None:
                options["weights_path"] = weights_path
            if driver_dir is not None:
                options["driver_dir"] = driver_dir
            suitability_group = build_suitability_group(
                idrisi,
                job,
                **options,
            )
            print(f"Idoneidad logística preparada: {suitability_group}")
        run_analysis(
            idrisi,
            job,
            model_parameters,
            suitability_group=suitability_group,
        )
        if (
            class_mapping
            and job.name.startswith("mapbiomas_")
            and job.validation_year is not None
        ):
            prepare_mapbiomas_validation_raster(
                idrisi,
                job,
                job.validation_year,
            )
            validate_mapbiomas_job(
                job,
                manifest,
                class_labels=case_config.class_labels if case_config else None,
            )
        if (
            job.name.startswith("ideam_")
            and job.validation_year is not None
        ):
            validate_ideam_job(
                job,
                manifest,
                class_labels=case_config.class_labels if case_config else None,
            )


if __name__ == "__main__":
    main()
