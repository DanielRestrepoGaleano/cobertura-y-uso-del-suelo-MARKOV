r"""Diagnóstico: CA_MARKOV con idoneidad espacial (gradiente).

No forma parte de la suite automática: requiere TerrSet/COM. Corre el caso
sintético de dos clases, reemplaza el grupo de idoneidad por dos imágenes con
un gradiente espacial y compara la proyección con el caso de idoneidad
constante.

Uso:
    .\.venv\Scripts\python.exe tests\synthetic_suitability_check.py
"""

import os
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

from terrset_ca_markov import (
    AnalysisJob,
    ModelParameters,
    run_analysis,
    run_module,
)


def build_maps():
    size = 60
    t1 = np.ones((size, size), dtype=np.uint8)
    t1[:, 30:] = 2
    t2 = t1.copy()
    t2[10:40, 10:20] = 2
    t2[40:50, 35:45] = 1
    return t1, t2


def write_raster(path, values, nodata=0):
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=values.shape[0],
        width=values.shape[1],
        count=1,
        dtype=values.dtype,
        crs="EPSG:3116",
        transform=from_origin(1_000, 2_000, 30, 30),
        nodata=nodata,
    ) as dataset:
        dataset.write(values, 1)


def counts(baseline, projection):
    valid = (baseline > 0) & (projection > 0)
    loss = int(((baseline == 1) & (projection == 2) & valid).sum())
    gain = int(((baseline == 2) & (projection == 1) & valid).sum())
    return loss, gain


def main():
    import win32com.client

    t1, t2 = build_maps()
    size = t1.shape[0]
    columns = np.arange(size) / (size - 1)
    # Idoneidad inversa al estado actual: bosque alto a la derecha (no bosque)
    # y no bosque alto a la izquierda (bosque), para forzar cruces.
    forest_suitability = np.tile(1 + 254 * columns, (size, 1)).astype(np.uint8)
    nonforest_suitability = np.tile(
        1 + 254 * (1 - columns),
        (size, 1),
    ).astype(np.uint8)

    with tempfile.TemporaryDirectory() as temporary_directory:
        work_dir = Path(temporary_directory)
        write_raster(work_dir / "t1.tif", t1)
        write_raster(work_dir / "t2.tif", t2)
        write_raster(work_dir / "suit1.tif", forest_suitability)
        write_raster(work_dir / "suit2.tif", nonforest_suitability)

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
            constant_projection = dataset.read(1)

        idrisi.SetWorkingDir(str(work_dir.resolve()) + os.sep)
        for source_name, output_name in (
            ("suit1.tif", "suit1.rst"),
            ("suit2.tif", "suit2.rst"),
        ):
            run_module(
                idrisi,
                "GEOTIFF",
                f"1*{source_name}*{output_name}",
            )

        group_path = work_dir / "gradient.rgf"
        group_path.write_text("2\nsuit1\nsuit2\n", encoding="ascii")
        gradient_output = "proyeccion_gradient_2010_2015.rst"
        for stale in (
            work_dir / gradient_output,
            work_dir / gradient_output.replace(".rst", ".RDC"),
        ):
            if stale.exists():
                stale.unlink()
        run_module(
            idrisi,
            "CA_MARKOV",
            "*".join(
                (
                    "t2.rst",
                    "markov_synthetic_2010_2015transition_areas.txt",
                    "gradient.rgf",
                    gradient_output,
                    "10",
                    "1",
                )
            ),
        )
        with rasterio.open(work_dir / gradient_output) as dataset:
            gradient_projection = dataset.read(1)

        constant_loss, constant_gain = counts(baseline, constant_projection)
        gradient_loss, gradient_gain = counts(baseline, gradient_projection)
        print("Idoneidad constante:")
        print("  pérdidas", constant_loss, "ganancias", constant_gain)
        print("Idoneidad con gradiente espacial:")
        print("  pérdidas", gradient_loss, "ganancias", gradient_gain)
        if gradient_gain > constant_gain:
            print(
                "RESULTADO: la idoneidad espacial cambió la asignación y generó "
                "ganancias; vale la pena probar MCE."
            )
        else:
            print(
                "RESULTADO: aun con idoneidad espacial, el CA no generó "
                "ganancias; el comportamiento net-only no se corrige solo con "
                "idoneidad."
            )


if __name__ == "__main__":
    main()
