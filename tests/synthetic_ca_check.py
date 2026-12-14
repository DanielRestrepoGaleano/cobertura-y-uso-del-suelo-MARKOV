r"""Diagnóstico de CA_MARKOV con un caso sintético de dos clases.

No forma parte de la suite automática: requiere TerrSet/COM. Ejecuta MARKOV y
CA_MARKOV sobre dos mapas de 60 x 60 con transiciones brutas conocidas y reporta
si la proyección reproduce pérdidas y ganancias o solo el cambio neto.

Uso:
    .\.venv\Scripts\python.exe tests\synthetic_ca_check.py
"""

import tempfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

from terrset_ca_markov import AnalysisJob, ModelParameters, run_analysis


def build_maps():
    """Dos clases: 1 bosque, 2 no bosque; 0 fondo."""
    size = 60
    t1 = np.ones((size, size), dtype=np.uint8)
    t1[:, 30:] = 2

    t2 = t1.copy()
    # 300 pérdidas: bloque de 30 x 10 dentro de la mitad boscosa.
    t2[10:40, 10:20] = 2
    # 100 ganancias: bloque de 10 x 10 dentro de la mitad no boscosa.
    t2[40:50, 35:45] = 1
    return t1, t2


def write_raster(path, values):
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=values.shape[0],
        width=values.shape[1],
        count=1,
        dtype="uint8",
        crs="EPSG:3116",
        transform=from_origin(1_000, 2_000, 30, 30),
        nodata=0,
    ) as dataset:
        dataset.write(values, 1)


def transition_matrix(first, second):
    valid = (first > 0) & (second > 0)
    return (
        int(((first == 1) & (second == 1) & valid).sum()),
        int(((first == 1) & (second == 2) & valid).sum()),
        int(((first == 2) & (second == 1) & valid).sum()),
        int(((first == 2) & (second == 2) & valid).sum()),
    )


def main():
    import win32com.client

    t1, t2 = build_maps()
    observed = transition_matrix(t1, t2)
    loss = observed[1]
    gain = observed[2]
    print("Cruce observado 2010->2015 [[1->1, 1->2], [2->1, 2->2]]:", observed)
    print(f"Pérdidas observadas: {loss}; ganancias observadas: {gain}")

    with tempfile.TemporaryDirectory() as temporary_directory:
        work_dir = Path(temporary_directory)
        write_raster(work_dir / "t1.tif", t1)
        write_raster(work_dir / "t2.tif", t2)

        job = AnalysisJob(
            name="synthetic_2010_2015",
            map_t1="t1.tif",
            map_t2="t2.tif",
            periods_between_maps=5,
            work_dir=work_dir,
        )
        idrisi = win32com.client.Dispatch("IDRISI32.IdrisiAPIServer")
        run_analysis(
            idrisi,
            job,
            ModelParameters(
                proportional_error=0.0,
                ca_iterations=10,
                ca_filter_type=1,
            ),
        )

        with rasterio.open(work_dir / "t2.rst") as dataset:
            baseline = dataset.read(1)
        with rasterio.open(
            work_dir / "proyeccion_synthetic_2010_2015.rst"
        ) as dataset:
            projection = dataset.read(1)

        valid = (baseline > 0) & (projection > 0)
        projected_loss = int(((baseline == 1) & (projection == 2) & valid).sum())
        projected_gain = int(((baseline == 2) & (projection == 1) & valid).sum())
        print(
            "Proyección desde 2015: pérdidas",
            projected_loss,
            "ganancias",
            projected_gain,
            "cambio neto",
            projected_loss - projected_gain,
        )
        print("Áreas de transición de MARKOV:")
        areas = work_dir / "markov_synthetic_2010_2015transition_areas.txt"
        print(areas.read_text(encoding="utf-8"))
        print("Probabilidades de MARKOV:")
        probabilities = (
            work_dir / "markov_synthetic_2010_2015transition_probabilities.txt"
        )
        print(probabilities.read_text(encoding="utf-8"))

        if projected_gain == 0 and projected_loss > 0:
            print(
                "RESULTADO: CA_MARKOV aplicó solo el cambio neto; no reprodujo "
                "las ganancias."
            )
        else:
            print(
                "RESULTADO: CA_MARKOV produjo pérdidas y ganancias; revisar si "
                "las magnitudes coinciden con la matriz de MARKOV."
            )


if __name__ == "__main__":
    main()
