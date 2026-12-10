"""Run test MARKOV/CA_MARKOV workflows for the available MapBiomas and IDEAM data."""

import argparse
import os
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "datos"
PROCESSED_DIR = DATA_DIR / "processed"
MAPBIOMAS_DIR = DATA_DIR / "mapbiomas_col3"
IDEAM_DIR = DATA_DIR / "ideam_bosque_no_bosque"

STUDY_YEARS = (2013, 2018, 2023)
MAPBIOMAS_FILENAMES = {
    year: f"INTEGRACION-COLOMBIA-COL3-{year}.tif"
    for year in STUDY_YEARS
}
IDEAM_ARCHIVES = {
    2013: (
        "Bosque_No_Bosque_2013.zip",
        "Bosque_No_Bosque_2013/Geotiff/SBQ_SMBYC_BQNBQ_V5_2013.tif",
    ),
    2018: (
        "Cambio_Cobertura_Bosque_No_Bosque_2017_2018.zip",
        "Cambio de Bosque Colombia  2017-2018/GIFF/DCCB_SMBYC_CBBQ_V8_2017_2018.tif",
    ),
    2023: (
        "Bosque_No_Bosque_2023.zip",
        "BOSQUE_NO_BOSQUE_2023/Geotif/sbq_smbyc_bqnbq_v8_2023.tif",
    ),
}
IDEAM_TEST_WINDOW_SIZE = 512
PROPORTIONAL_ERROR = 0.15
BACKGROUND_OPTION = 3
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
            if code != 0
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


def reclassify_mapbiomas_values(values, class_mapping):
    import numpy as np

    values = np.asarray(values)
    unknown_values = set(np.unique(values).tolist()) - {0} - set(class_mapping)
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


def ordered_test_windows(width, height, window_size):
    from rasterio.windows import Window

    window_width = min(window_size, width)
    window_height = min(window_size, height)
    if window_width < 2 or window_height < 2:
        raise ValueError("El GeoTIFF es demasiado pequeño para probar MARKOV.")

    offsets_x = list(range(0, width - window_width + 1, window_width))
    offsets_y = list(range(0, height - window_height + 1, window_height))
    if not offsets_x:
        offsets_x = [0]
    if not offsets_y:
        offsets_y = [0]
    center_x = width // 2
    center_y = height // 2
    offsets_x.sort(key=lambda value: abs(value + window_width // 2 - center_x))
    offsets_y.sort(key=lambda value: abs(value + window_height // 2 - center_y))
    return (
        Window(col_off, row_off, window_width, window_height)
        for row_off in offsets_y
        for col_off in offsets_x
    )


def find_mapbiomas_test_window(datasets, window_size):
    import numpy as np

    for window in ordered_test_windows(
        datasets[0].width,
        datasets[0].height,
        window_size,
    ):
        arrays = [dataset.read(1, window=window) for dataset in datasets]
        if all(np.all(values != 0) and np.unique(values).size > 1 for values in arrays):
            return window

    raise RuntimeError(
        "No se encontró una ventana MapBiomas con datos válidos y más de una "
        "clase en los tres años."
    )


def find_ideam_test_window(cover_2013, change_2018, cover_2023, window_size):
    import numpy as np

    fallback_window = None
    for window in ordered_test_windows(
        cover_2023.width,
        cover_2023.height,
        window_size,
    ):
        initial = reclassify_ideam_annual_values(
            cover_2013.read(1, window=window)
        )
        change_values = change_2018.read(1, window=window)
        calibrated = reclassify_ideam_change_values(change_values, "end")
        validation = reclassify_ideam_annual_values(
            cover_2023.read(1, window=window)
        )
        maps = (initial, calibrated, validation)
        if not all(set(np.unique(values)) >= {1, 2} for values in maps):
            continue
        if all(np.all(values != NODATA_VALUE) for values in maps):
            return window
        if fallback_window is None:
            fallback_window = window

    if fallback_window is not None:
        return fallback_window

    raise RuntimeError(
        "No se encontró una ventana IDEAM con bosque y no bosque en 2013, "
        "2018 y 2023."
    )


def parse_ideam_change_archive_name(archive_path):
    prefix, separator, years = archive_path.stem.rpartition("_")
    if not separator:
        return None
    prefix, separator, start_year = prefix.rpartition("_")
    if (
        prefix != "Cambio_Cobertura_Bosque_No_Bosque"
        or not separator
        or not start_year.isdigit()
        or not years.isdigit()
    ):
        if archive_path.stem.startswith("Cambio_Cobertura_Bosque_No_Bosque_"):
            raise ValueError(
                "No se reconoce el nombre del archivo de cambio IDEAM: "
                f"{archive_path.name}. El nombre debe terminar en _AAAA_AAAA.zip."
            )
        return None

    start = int(start_year)
    end = int(years)
    if end <= start:
        raise ValueError(
            f"El intervalo IDEAM no es válido en {archive_path.name}: "
            f"{start}-{end}."
        )
    return start, end


def discover_ideam_change_archives():
    archives = {}
    for archive_path in IDEAM_DIR.glob(
        "Cambio_Cobertura_Bosque_No_Bosque_*.zip"
    ):
        interval = parse_ideam_change_archive_name(archive_path)
        if interval is None:
            continue
        if interval in archives:
            raise ValueError(
                "Hay más de un ZIP IDEAM para el intervalo "
                f"{interval[0]}-{interval[1]}: "
                f"{archives[interval].name} y {archive_path.name}. "
                "Conserva una sola copia."
            )
        archives[interval] = archive_path
    return sorted(archives.items())


def ideam_change_raster_uri(archive_path):
    import zipfile

    with zipfile.ZipFile(archive_path) as archive:
        raster_members = [
            member
            for member in archive.namelist()
            if member.lower().endswith((".tif", ".tiff"))
        ]
    if len(raster_members) != 1:
        raise ValueError(
            f"Se esperaba un solo GeoTIFF en {archive_path.name}, "
            f"pero se encontraron {len(raster_members)}."
        )
    return (
        f"/vsizip/{archive_path.resolve().as_posix()}/"
        f"{raster_members[0]}"
    )


def find_ideam_change_test_window(datasets, window_size):
    import numpy as np

    reference = datasets[0]
    fallback_window = None
    for window in ordered_test_windows(
        reference.width,
        reference.height,
        window_size,
    ):
        has_both_classes = True
        has_no_nodata = True
        for dataset in datasets:
            change_values = dataset.read(1, window=window)
            initial = reclassify_ideam_change_values(
                change_values,
                "start",
            )
            final = reclassify_ideam_change_values(change_values, "end")
            if not (
                {1, 2} <= set(np.unique(initial))
                and {1, 2} <= set(np.unique(final))
            ):
                has_both_classes = False
                break
            has_no_nodata &= bool(
                np.all(initial != NODATA_VALUE)
                and np.all(final != NODATA_VALUE)
            )
        if not has_both_classes:
            continue
        if has_no_nodata:
            return window
        if fallback_window is None:
            fallback_window = window

    if fallback_window is not None:
        return fallback_window
    raise RuntimeError(
        "No se encontró una ventana IDEAM común con bosque y no bosque "
        "en ambos extremos de todos los intervalos."
    )


def write_sample_raster(output_path, template, window, values, nodata):
    import rasterio

    profile = {
        "driver": "GTiff",
        "width": int(window.width),
        "height": int(window.height),
        "count": 1,
        "dtype": "uint8",
        "crs": template.crs,
        "transform": template.window_transform(window),
        "nodata": nodata,
        "compress": "LZW",
    }
    with rasterio.open(output_path, "w", **profile) as output:
        output.write(values, 1)


def discover_mapbiomas_jobs():
    import rasterio

    if not MAPBIOMAS_DIR.is_dir():
        return []

    source_paths = {
        year: MAPBIOMAS_DIR / filename
        for year, filename in MAPBIOMAS_FILENAMES.items()
    }
    present_paths = [path for path in source_paths.values() if path.is_file()]
    if not present_paths:
        return []
    missing_years = [
        year for year, path in source_paths.items() if not path.is_file()
    ]
    if missing_years:
        raise FileNotFoundError(
            "Faltan GeoTIFF MapBiomas para los años "
            f"{', '.join(map(str, missing_years))} en {MAPBIOMAS_DIR}."
        )

    with ExitStack() as stack:
        datasets = {
            year: stack.enter_context(rasterio.open(path))
            for year, path in source_paths.items()
        }
        reference = datasets[STUDY_YEARS[0]]
        for year, dataset in datasets.items():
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

        window = find_mapbiomas_test_window(
            [datasets[year] for year in STUDY_YEARS],
            IDEAM_TEST_WINDOW_SIZE,
        )
        samples = {
            year: dataset.read(1, window=window)
            for year, dataset in datasets.items()
        }
        jobs = []
        for start_year, end_year in ((2013, 2018), (2018, 2023)):
            job_name = f"mapbiomas_{start_year}_{end_year}"
            work_dir = PROCESSED_DIR / job_name
            work_dir.mkdir(parents=True, exist_ok=True)
            map_t1 = f"mapbiomas_{start_year}.tif"
            map_t2 = f"mapbiomas_{end_year}.tif"
            class_mapping = create_mapbiomas_class_mapping(
                (samples[start_year], samples[end_year])
            )
            write_sample_raster(
                work_dir / map_t1,
                reference,
                window,
                reclassify_mapbiomas_values(
                    samples[start_year],
                    class_mapping,
                ),
                nodata=0,
            )
            write_sample_raster(
                work_dir / map_t2,
                reference,
                window,
                reclassify_mapbiomas_values(
                    samples[end_year],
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
                    periods_between_maps=end_year - start_year,
                    work_dir=work_dir,
                )
            )
        return jobs


def ideam_raster_uri(year):
    archive_name, member_name = IDEAM_ARCHIVES[year]
    archive_path = IDEAM_DIR / archive_name
    if not archive_path.is_file():
        raise FileNotFoundError(f"No se encontró el archivo IDEAM {archive_path}.")
    return f"/vsizip/{archive_path.resolve().as_posix()}/{member_name}"


def discover_ideam_jobs():
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    change_archives = discover_ideam_change_archives()
    if change_archives:
        intervals = [interval for interval, _ in change_archives]
        for previous, current in zip(intervals, intervals[1:]):
            if current[0] > previous[1]:
                print(
                    "Aviso IDEAM: falta el intervalo "
                    f"{previous[1]}-{current[0]}; no se generará un mapa "
                    "de cambio para ese período."
                )

        with ExitStack() as stack:
            source_datasets = [
                (
                    interval,
                    stack.enter_context(
                        rasterio.open(ideam_change_raster_uri(archive_path))
                    ),
                )
                for interval, archive_path in change_archives
            ]
            reference = source_datasets[-1][1]
            aligned_datasets = [
                (
                    interval,
                    stack.enter_context(
                        WarpedVRT(
                            dataset,
                            crs=reference.crs,
                            transform=reference.transform,
                            width=reference.width,
                            height=reference.height,
                            resampling=Resampling.nearest,
                            src_nodata=dataset.nodata,
                            dst_nodata=NODATA_VALUE,
                        )
                    ),
                )
                for interval, dataset in source_datasets
            ]
            window = find_ideam_change_test_window(
                [dataset for _, dataset in aligned_datasets],
                IDEAM_TEST_WINDOW_SIZE,
            )
            jobs = []
            for (start_year, end_year), dataset in aligned_datasets:
                change_values = dataset.read(1, window=window)
                work_dir = PROCESSED_DIR / (
                    f"ideam_{start_year}_{end_year}"
                )
                work_dir.mkdir(parents=True, exist_ok=True)
                map_t1 = f"ideam_{start_year}.tif"
                map_t2 = f"ideam_{end_year}.tif"
                write_sample_raster(
                    work_dir / map_t1,
                    reference,
                    window,
                    reclassify_ideam_change_values(
                        change_values,
                        "start",
                    ),
                    nodata=NODATA_VALUE,
                )
                write_sample_raster(
                    work_dir / map_t2,
                    reference,
                    window,
                    reclassify_ideam_change_values(
                        change_values,
                        "end",
                    ),
                    nodata=NODATA_VALUE,
                )
                jobs.append(
                    AnalysisJob(
                        name=f"ideam_{start_year}_{end_year}",
                        map_t1=map_t1,
                        map_t2=map_t2,
                        periods_between_maps=end_year - start_year,
                        work_dir=work_dir,
                    )
                )
            return jobs

    archive_paths = [IDEAM_DIR / IDEAM_ARCHIVES[year][0] for year in STUDY_YEARS]
    present_archives = [path for path in archive_paths if path.is_file()]
    if not present_archives:
        return []
    missing_archives = [path for path in archive_paths if not path.is_file()]
    if missing_archives:
        raise FileNotFoundError(
            "Faltan archivos IDEAM en "
            f"{IDEAM_DIR}: {', '.join(path.name for path in missing_archives)}."
        )

    with ExitStack() as stack:
        cover_2013 = stack.enter_context(
            rasterio.open(ideam_raster_uri(2013))
        )
        change_2018 = stack.enter_context(
            rasterio.open(ideam_raster_uri(2018))
        )
        cover_2023 = stack.enter_context(
            rasterio.open(ideam_raster_uri(2023))
        )
        aligned_2013 = stack.enter_context(
            WarpedVRT(
                cover_2013,
                crs=cover_2023.crs,
                transform=cover_2023.transform,
                width=cover_2023.width,
                height=cover_2023.height,
                resampling=Resampling.nearest,
                src_nodata=cover_2013.nodata,
                dst_nodata=NODATA_VALUE,
            )
        )
        aligned_change_2018 = stack.enter_context(
            WarpedVRT(
                change_2018,
                crs=cover_2023.crs,
                transform=cover_2023.transform,
                width=cover_2023.width,
                height=cover_2023.height,
                resampling=Resampling.nearest,
                src_nodata=change_2018.nodata,
                dst_nodata=NODATA_VALUE,
            )
        )
        window = find_ideam_test_window(
            aligned_2013,
            aligned_change_2018,
            cover_2023,
            IDEAM_TEST_WINDOW_SIZE,
        )
        samples = {
            2013: reclassify_ideam_annual_values(
                aligned_2013.read(1, window=window)
            ),
            2018: reclassify_ideam_change_values(
                aligned_change_2018.read(1, window=window),
                "end",
            ),
            2023: reclassify_ideam_annual_values(
                cover_2023.read(1, window=window)
            ),
        }
        jobs = []
        for start_year, end_year in ((2013, 2018), (2018, 2023)):
            job_name = f"ideam_{start_year}_{end_year}"
            work_dir = PROCESSED_DIR / job_name
            work_dir.mkdir(parents=True, exist_ok=True)
            map_t1 = f"ideam_{start_year}.tif"
            map_t2 = f"ideam_{end_year}.tif"
            write_sample_raster(
                work_dir / map_t1,
                cover_2023,
                window,
                samples[start_year],
                nodata=NODATA_VALUE,
            )
            write_sample_raster(
                work_dir / map_t2,
                cover_2023,
                window,
                samples[end_year],
                nodata=NODATA_VALUE,
            )
            jobs.append(
                AnalysisJob(
                    name=job_name,
                    map_t1=map_t1,
                    map_t2=map_t2,
                    periods_between_maps=end_year - start_year,
                    work_dir=work_dir,
                )
            )
        return jobs


def validate_map_pair(job):
    import rasterio

    first = job.work_dir / job.map_t1
    second = job.work_dir / job.map_t2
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


def discover_jobs(source_filter):
    jobs = []
    if source_filter in ("all", "mapbiomas"):
        jobs.extend(discover_mapbiomas_jobs())

    if source_filter in ("all", "ideam"):
        jobs.extend(discover_ideam_jobs())

    return jobs


def run_analysis(idrisi, job):
    working_dir = str(job.work_dir.resolve()) + os.sep
    if not idrisi.SetWorkingDir(working_dir):
        raise RuntimeError(f"TerrSet no aceptó la carpeta de trabajo: {working_dir}")

    for raster_name in (job.map_t1, job.map_t2):
        raster_path = job.work_dir / raster_name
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


def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Detecta automáticamente los datos MapBiomas e IDEAM disponibles "
            "y ejecuta flujos de prueba independientes con TerrSet."
        )
    )
    parser.add_argument(
        "--source",
        choices=("all", "mapbiomas", "ideam"),
        default="all",
        help="Fuente de datos a probar; por defecto detecta ambas.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    try:
        import win32com.client
        import rasterio
    except ImportError as exc:
        raise SystemExit(
            "Falta una dependencia. Activa el entorno virtual e instala "
            "`python -m pip install -r requirements.txt`."
        ) from exc

    jobs = discover_jobs(args.source)
    if not jobs:
        raise FileNotFoundError(
            "No se encontraron datos de prueba. MapBiomas debe estar en "
            f"{MAPBIOMAS_DIR} y los ZIP IDEAM en {IDEAM_DIR}."
        )

    print("Flujos de prueba detectados:")
    for job in jobs:
        print(f"- {job.name}: {job.work_dir}")
    print(
        "Aviso: los resultados de estas ventanas de prueba son independientes "
        "de 512 x 512 celdas, no son recortes de Tibú y no constituyen una "
        "comparación espacial o temporal entre fuentes."
    )

    idrisi = win32com.client.Dispatch("IDRISI32.IdrisiAPIServer")
    for job in jobs:
        run_analysis(idrisi, job)


if __name__ == "__main__":
    main()
