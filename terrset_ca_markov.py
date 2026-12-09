"""Run TerrSet MARKOV and optionally CA_MARKOV through its Windows COM API."""

import os
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent / "datos" / "mapbiomas_col3"
MAP_T1 = "mapbiomas_col3_2010_L15-0607E-1036N.rst"
MAP_T2 = "mapbiomas_col3_2020_L15-0607E-1036N.rst"
MAP_T1_TIF = "mapbiomas_col3_2010_L15-0607E-1036N.tif"
MAP_T2_TIF = "mapbiomas_col3_2020_L15-0607E-1036N.tif"
MARKOV_PREFIX = "transicion_2030"
TRANSITION_AREAS_FILE = f"{MARKOV_PREFIX}transition_areas.txt"
MARKOV_PROBABILITY_GROUP = f"{MARKOV_PREFIX}.rgf"
SUITABILITY_GROUP = MARKOV_PROBABILITY_GROUP
OUTPUT_MAP = "proyeccion_2030.rst"

PERIODS_BETWEEN_MAPS = 10
PROJECTED_PERIODS = 10
PROPORTIONAL_ERROR = 0.15
BACKGROUND_OPTION = 3
RUN_CA_MARKOV = True
CA_ITERATIONS = 10
CA_FILTER_TYPE = 1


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


def import_geotiff_if_needed(idrisi, geotiff_name, raster_name):
    raster_path = PROJECT_DIR / raster_name
    if raster_path.is_file():
        return

    geotiff_path = PROJECT_DIR / geotiff_name
    if not geotiff_path.is_file():
        raise FileNotFoundError(
            f"No se encontró {raster_path} ni el GeoTIFF para importarlo: "
            f"{geotiff_path}."
        )

    print(f"Importando {geotiff_name} a formato IDRISI...")
    run_module(idrisi, "GEOTIFF", f"1*{geotiff_name}*{raster_name}")
    if not raster_path.is_file():
        raise FileNotFoundError(
            f"GEOTIFF terminó, pero no se encontró {raster_path}."
        )


def main():
    if not PROJECT_DIR.is_dir():
        raise FileNotFoundError(
            f"No existe la carpeta de trabajo: {PROJECT_DIR}. "
            "Comprueba que esté la carpeta datos\\mapbiomas_col3."
        )

    if RUN_CA_MARKOV:
        if Path(TRANSITION_AREAS_FILE).suffix.lower() != ".txt":
            raise ValueError("CA_MARKOV espera el archivo de áreas de transición .txt.")
        if Path(SUITABILITY_GROUP).suffix.lower() != ".rgf":
            raise ValueError("El grupo de aptitud para CA_MARKOV debe ser .rgf.")
        if (
            SUITABILITY_GROUP != MARKOV_PROBABILITY_GROUP
            and not (PROJECT_DIR / SUITABILITY_GROUP).is_file()
        ):
            raise FileNotFoundError(
                f"No se encontró el grupo de aptitud {PROJECT_DIR / SUITABILITY_GROUP}."
            )

    for raster_name, geotiff_name in (
        (MAP_T1, MAP_T1_TIF),
        (MAP_T2, MAP_T2_TIF),
    ):
        if not (PROJECT_DIR / raster_name).is_file() and not (
            PROJECT_DIR / geotiff_name
        ).is_file():
            raise FileNotFoundError(
                f"No se encontró {PROJECT_DIR / raster_name} ni su GeoTIFF "
                f"{PROJECT_DIR / geotiff_name}."
            )

    try:
        import win32com.client
    except ImportError as exc:
        raise SystemExit(
            "Falta pywin32. Instálalo en el intérprete seleccionado con "
            "`py -3.11 -m pip install pywin32`."
        ) from exc

    idrisi = win32com.client.Dispatch("IDRISI32.IdrisiAPIServer")
    working_dir = str(PROJECT_DIR.resolve()) + os.sep
    if not idrisi.SetWorkingDir(working_dir):
        raise RuntimeError(f"TerrSet no aceptó la carpeta de trabajo: {working_dir}")

    import_geotiff_if_needed(idrisi, MAP_T1_TIF, MAP_T1)
    import_geotiff_if_needed(idrisi, MAP_T2_TIF, MAP_T2)

    markov_parameters = "*".join(
        (
            MAP_T1,
            MAP_T2,
            MARKOV_PREFIX,
            str(BACKGROUND_OPTION),
            str(PROPORTIONAL_ERROR),
            str(PERIODS_BETWEEN_MAPS),
            str(PROJECTED_PERIODS),
        )
    )
    print("Ejecutando MARKOV...")
    run_module(idrisi, "MARKOV", markov_parameters)

    transition_areas_path = PROJECT_DIR / TRANSITION_AREAS_FILE
    if not transition_areas_path.is_file():
        raise FileNotFoundError(
            f"MARKOV terminó, pero no se encontró {transition_areas_path}. "
            "Confirma el nombre del archivo de áreas .txt que generó TerrSet y "
            "actualiza TRANSITION_AREAS_FILE."
        )

    suitability_group_path = PROJECT_DIR / SUITABILITY_GROUP
    if RUN_CA_MARKOV and not suitability_group_path.is_file():
        raise FileNotFoundError(
            f"MARKOV terminó, pero no se encontró el grupo de probabilidad "
            f"{suitability_group_path}."
        )

    if not RUN_CA_MARKOV:
        print("MARKOV terminó. CA_MARKOV está desactivado por configuración.")
        return

    ca_markov_parameters = "*".join(
        (
            MAP_T2,
            TRANSITION_AREAS_FILE,
            SUITABILITY_GROUP,
            OUTPUT_MAP,
            str(CA_ITERATIONS),
            str(CA_FILTER_TYPE),
        )
    )
    print("Ejecutando CA_MARKOV...")
    run_module(idrisi, "CA_MARKOV", ca_markov_parameters)
    if not (PROJECT_DIR / OUTPUT_MAP).is_file():
        raise FileNotFoundError(
            f"CA_MARKOV terminó, pero no se encontró {PROJECT_DIR / OUTPUT_MAP}."
        )
    print(f"Listo. Revisa el resultado: {PROJECT_DIR / OUTPUT_MAP}")


if __name__ == "__main__":
    main()
