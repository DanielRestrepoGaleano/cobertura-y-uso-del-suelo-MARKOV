"""Run TerrSet MARKOV and CA_MARKOV through its Windows COM API."""

import os
from pathlib import Path


# Edit these values to match the IDRISI raster files in your TerrSet project.
PROJECT_DIR = Path(r"C:\MiProyecto")
MAP_T1 = "uso_2010.rst"
MAP_T2 = "uso_2020.rst"
MARKOV_PREFIX = "transicion_2030"
TRANSITION_AREAS_FILE = "transicion_2030.txt"
SUITABILITY_GROUP = "aptitudes.rgf"
OUTPUT_MAP = "proyeccion_2030.rst"

PERIODS_BETWEEN_MAPS = 10
PROJECTED_PERIODS = 10
PROPORTIONAL_ERROR = 0.15
BACKGROUND_OPTION = 3
CA_ITERATIONS = 10
CA_FILTER_TYPE = 1


def run_module(idrisi, module_name, parameters):
    result = idrisi.RunModule(
        module_name,
        parameters,
        True,
        "",
        "",
        "",
        "",
        True,
    )
    if result != 1:
        raise RuntimeError(
            f"TerrSet no confirmó la ejecución de {module_name} (resultado {result}). "
            "Revisa el mensaje de TerrSet y el archivo IDRISI32.log."
        )


def main():
    if not PROJECT_DIR.is_dir():
        raise FileNotFoundError(
            f"No existe la carpeta de trabajo: {PROJECT_DIR}. "
            "Edita PROJECT_DIR al inicio del script."
        )

    required_inputs = (MAP_T1, MAP_T2, SUITABILITY_GROUP)
    missing = [name for name in required_inputs if not (PROJECT_DIR / name).is_file()]
    if missing:
        raise FileNotFoundError(
            "Faltan archivos en la carpeta de trabajo: "
            + ", ".join(missing)
            + ". Usa mapas .rst de dos fechas y un grupo de aptitud .rgf."
        )

    if Path(TRANSITION_AREAS_FILE).suffix.lower() != ".txt":
        raise ValueError("CA_MARKOV espera el archivo de áreas de transición .txt.")
    if Path(SUITABILITY_GROUP).suffix.lower() != ".rgf":
        raise ValueError("El grupo de aptitud para CA_MARKOV debe ser .rgf.")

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
    print(f"Listo. Revisa el resultado: {PROJECT_DIR / OUTPUT_MAP}")


if __name__ == "__main__":
    main()
