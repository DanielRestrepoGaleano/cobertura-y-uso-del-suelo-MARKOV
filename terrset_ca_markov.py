"""Run TerrSet MARKOV/CA_MARKOV workflows for the Tibú MapBiomas and IDEAM cutouts."""

import argparse
import csv
import os
import re
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "datos"
PROCESSED_DIR = DATA_DIR / "processed" / "recortes_tibu"
INPUT_DIR = DATA_DIR / "input"
MAPBIOMAS_DIR = INPUT_DIR / "mapbiomas"
MAPBIOMAS_HISTORICAL_DIR = INPUT_DIR / "mapbiomas_historical"
IDEAM_DIR = INPUT_DIR / "ideam"

IDEAM_FILENAMES = {
    2013: "ideam_tibu_2013.tif",
    "change_2017_2018": "ideam_tibu_change_2017_2018.tif",
    2023: "ideam_tibu_2023.tif",
}
PROPORTIONAL_ERROR = 0.15
BACKGROUND_OPTION = 1
CA_ITERATIONS = 10
CA_FILTER_TYPE = 1
NODATA_VALUE = 255


@dataclass(frozen=True)
class AnalysisJob:
    name: str
    map_t1: str
    map_t2: str
    periods_between_maps: int
    work_dir: Path
    validation_year: int | None = None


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


def discover_mapbiomas_jobs(class_mapping_path=None, period_filter="all"):
    import rasterio

    source_paths = {}
    for input_dir in (MAPBIOMAS_DIR, MAPBIOMAS_HISTORICAL_DIR):
        if not input_dir.is_dir():
            continue
        for path in input_dir.glob("mapbiomas_tibu_*.tif"):
            match = re.fullmatch(r"mapbiomas_tibu_(\d{4})\.tif", path.name)
            if match is None:
                continue
            year = int(match.group(1))
            if year in source_paths:
                raise ValueError(
                    f"Hay más de un ráster MapBiomas para {year}: "
                    f"{source_paths[year]} y {path}."
                )
            source_paths[year] = path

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

        jobs = []
        for start_year, end_year in zip(years, years[1:]):
            interval = f"{start_year}_{end_year}"
            if period_filter != "all" and interval != period_filter:
                continue
            periods_between_maps = end_year - start_year
            validation_year = end_year + periods_between_maps
            if validation_year not in datasets:
                validation_year = None
            if output_tag is None:
                job_name = f"mapbiomas_{interval}"
            else:
                job_name = f"mapbiomas_{output_tag}_{interval}"
            work_dir = PROCESSED_DIR / job_name
            work_dir.mkdir(parents=True, exist_ok=True)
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
        raster_specs = (
            (
                job.map_t1,
                IDEAM_FILENAMES["change_2017_2018"],
                "change_start",
            ),
            (job.map_t2, IDEAM_FILENAMES[2023], "annual"),
        )
    else:
        raise ValueError(f"Trabajo IDEAM no reconocido: {job.name}")

    for output_name, source_name, reclass_type in raster_specs:
        prepare_ideam_raster(
            idrisi,
            job.work_dir,
            IDEAM_DIR / source_name,
            output_name,
            reclass_type,
        )


def discover_ideam_jobs():
    import numpy as np
    import rasterio

    source_paths = {
        year: IDEAM_DIR / filename
        for year, filename in IDEAM_FILENAMES.items()
    }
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
        reference = datasets[2013]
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

        known_values = {
            2013: {0, 1, 2, 3, 255},
            "change_2017_2018": {0, 1, 2, 3, 4, 5, 255},
            2023: {0, 1, 2, 3, 255},
        }
        for key, dataset in datasets.items():
            values = set(np.unique(dataset.read(1)).tolist())
            unknown_values = values - known_values[key]
            if unknown_values:
                raise ValueError(
                    f"El recorte IDEAM {source_paths[key].name} contiene "
                    "códigos no reconocidos: "
                    + ", ".join(str(value) for value in sorted(unknown_values))
                )

    jobs = []
    for start_year, end_year in ((2013, 2018), (2018, 2023)):
        job_name = f"ideam_{start_year}_{end_year}"
        work_dir = PROCESSED_DIR / job_name
        work_dir.mkdir(parents=True, exist_ok=True)
        jobs.append(
            AnalysisJob(
                name=job_name,
                map_t1=f"ideam_{start_year}.rst",
                map_t2=f"ideam_{end_year}.rst",
                periods_between_maps=end_year - start_year,
                work_dir=work_dir,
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


def discover_jobs(source_filter, period_filter="all", mapbiomas_class_map=None):
    jobs = []
    if source_filter in ("all", "mapbiomas"):
        jobs.extend(
            discover_mapbiomas_jobs(
                class_mapping_path=mapbiomas_class_map,
                period_filter=period_filter,
            )
        )

    if source_filter in ("all", "ideam"):
        ideam_jobs = discover_ideam_jobs()
        if period_filter != "all":
            ideam_jobs = [
                job for job in ideam_jobs if job.name.endswith(period_filter)
            ]
        jobs.extend(ideam_jobs)

    return jobs


def run_analysis(idrisi, job):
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

    markov_prefix = f"markov_{job.name}"
    transition_areas_file = f"{markov_prefix}transition_areas.txt"
    suitability_group = f"{markov_prefix}.rgf"
    output_map = f"proyeccion_{job.name}.rst"
    markov_parameters = "*".join(
        (
            idrisi_map_t1,
            idrisi_map_t2,
            markov_prefix,
            str(BACKGROUND_OPTION),
            str(PROPORTIONAL_ERROR),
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
            f"MARKOV terminó, pero no se encontró {suitability_group_path}."
        )

    ca_markov_parameters = "*".join(
        (
            idrisi_map_t2,
            transition_areas_file,
            suitability_group,
            output_map,
            str(CA_ITERATIONS),
            str(CA_FILTER_TYPE),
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


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Procesa los recortes MapBiomas e IDEAM de Tibú con TerrSet."
        )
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
    return parser.parse_args()


def main():
    args = parse_args()
    if args.mapbiomas_class_map and args.source == "ideam":
        raise SystemExit("--mapbiomas-class-map requiere --source mapbiomas o all.")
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
        mapbiomas_class_map=args.mapbiomas_class_map,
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
        "Se procesarán los recortes completos de Tibú. IDEAM 2018 se derivará "
        "del mapa de cambio 2017-2018 mediante RECLASS."
    )

    idrisi = win32com.client.Dispatch("IDRISI32.IdrisiAPIServer")
    for job in jobs:
        if job.name.startswith("ideam_"):
            prepare_ideam_job_inputs(idrisi, job)
        run_analysis(idrisi, job)
        if (
            args.mapbiomas_class_map
            and job.name.startswith("mapbiomas_")
            and job.validation_year is not None
        ):
            prepare_mapbiomas_validation_raster(
                idrisi,
                job,
                job.validation_year,
            )


if __name__ == "__main__":
    main()
