# Instrucciones para agentes de código

Estas reglas aplican a cualquier agente que trabaje en este repositorio.
Inspecciona el código, los archivos de datos existentes y el estado de Git antes
de modificar archivos. No supongas que un resultado, parámetro o dato ya fue
generado solo porque aparezca en documentación antigua.

## Propósito y límites del proyecto

- El proyecto prepara y valida mapas de cobertura forestal/no forestal para el
  municipio de Tibú, Colombia, y coordina los módulos originales de TerrSet por
  medio de su API COM de Windows.
- Evolución decidida: convertir el flujo en una herramienta replicable para
  cualquier área y esquema de clases; Tibú es el caso de estudio y la regresión
  de referencia. Por ahora las clases siguen siendo binarias; no rompas los
  resultados de Tibú al generalizar.
- `terrset_ca_markov.py` invoca `GEOTIFF`, `RECLASS`, `MARKOV` y `CA_MARKOV`.
  No reemplaces ni reimplementes MARKOV/CA_MARKOV en Python salvo petición
  explícita.
- Las fuentes actuales son MapBiomas Colombia e IDEAM-SMByC. No agregues
  imágenes satelitales propias ni presentes IDEAM o MapBiomas como verdad de
  terreno independiente sin autorización y evidencia.
- No amplíes el alcance científico por iniciativa propia. Distingue la
  validación contra un producto cartográfico de una validación con observaciones
  independientes de campo.

## Fuentes de verdad del código

- `terrset_ca_markov.py`: descubrimiento de entradas, reclasificación,
  preparación de trabajos, parámetros, llamadas COM, manifiestos y validación
  de trabajos MapBiomas.
- `validate_landcover.py`: comparación de rásteres, matriz de confusión,
  exactitud, métricas por clase, FoM y mapas de desacuerdo/pares.
- `summarize_calibration.py`: agregado de informes completos y generación del
  informe HTML/SVG/CSV offline.
- `case_config.py`, `configs/tibu_case.json` y `configs/quindio_case.json`:
  configuración del caso (rutas, patrones de archivo, clases, mapeo, pesos MCE).
  `--case-config` controla rutas, `file_patterns` (MapBiomas/IDEAM anual y
  cambio), etiquetas, mapeo y pesos/drivers MCE. `mce_weights.py` acepta
  `--mapbiomas-dir`, `--mapbiomas-pattern`, `--driver-dir`, `--output` y años;
  `mce_suitability.py` usa `driver_types` de `weights.json` para
  `distance`/`edge`/`slope`; `ideam_legacy_intervals` controla los intervalos con
  mapa de cambio y, si está vacío, `--period all` usa intervalos anuales
  consecutivos. `summarize_calibration.py --case-config` usa etiquetas y colores
  de clase. El caso Quindío ya se ejecutó con otra cuadrícula, mapeo y pesos.
  Siguen pendientes: adaptadores de otras fuentes, idoneidad para N clases,
  automatización de drivers y reporte/CSV para N clases.
- `config/forest_no_forest.csv`: mapeo binario aprobado para Tibú.
  `config/quindio_forest_no_forest.csv`: mapeo binario para Quindío, con las
  clases observadas (9, 29, 81, 82 como no bosque según la leyenda Col 3).
- `mce_weights.py` y `mce_suitability.py`: calibración y construcción de la
  idoneidad logística; los casos actuales usan `${case}/mce/weights.json` y
  `${case}/mce/drivers`.
- `README.md`: instrucciones de usuario, ejemplos ejecutables y resultados
  documentados. Mantén este archivo sincronizado con los argumentos reales de
  `--help` y con el código.

No dupliques reglas de negocio en scripts auxiliares si ya existe un helper
apropiado. Si cambias una interfaz, búsqueda de archivos o comportamiento,
actualiza sus pruebas y documentación relacionada.

## Datos, clases y cuadrícula

- Entradas MapBiomas: GeoTIFF `mapbiomas_tibu_AÑO.tif` bajo
  `datos/input/mapbiomas` o `datos/input/mapbiomas_historical`. La colección
  histórica debe ser la misma que la serie vigente (actualmente Colombia
  Colección 3.0). Se forman trabajos entre años consecutivos disponibles; el
  año de referencia se calcula avanzando otro intervalo de igual duración.
- Reclasificación binaria MapBiomas definida por el CSV:
  - código original `3` → bosque `1`;
  - códigos originales `13, 21, 23, 24, 25, 30, 33, 35` → no bosque `2`;
  - `0` y NoData (`255` en las entradas originales) no son clases evaluables.
  No infieras clases faltantes ni cambies esta tabla sin inspeccionar las
  leyendas y pedir confirmación si el cambio altera el análisis.
- Entradas IDEAM: serie anual `datos/input/ideam/ideam_tibu_<año>.tif` para
  2013–2017, 2019, 2020 y 2022–2024, más el cambio
  `ideam_tibu_change_2017_2018.tif`. Faltan los anuales 2018 y 2021 porque los
  paquetes BART no traen el TIFF. El diseño principal vigente es
  **2014–2019 → 2024** con anuales; 2013–2018 y 2018–2023 son legado. El 2018
  derivado del cambio (`V5`) no es comparable con la serie anual (`V6/V7/V8`):
  1.532.533 píxeles de bosque frente a 1.392.519 en 2017 y 1.442.599 en 2019.
  No presentes ese 2018 como anual ni la corrida 2013–2018→2023 como validación
  principal. Respeta las reglas IDEAM descritas en `README.md` y en
  `terrset_ca_markov.py`.
- Los recortes actuales usan una cuadrícula de 2211 × 3286, 30 m, EPSG:3116.
  No des por hecho que nuevas entradas cumplen eso: verifica CRS, dimensiones,
  transformación, extensión, NoData y significado de clase.
- Antes de calcular métricas, exige la misma cuadrícula y códigos comparables.
  `validate_landcover.py` debe rechazar diferencias de CRS, tamaño o
  transformación. No las ocultes ni reproyectes silenciosamente. Los rásteres
  categóricos solo se remuestrean con vecino más cercano y únicamente cuando el
  usuario haya aprobado explícitamente ese preprocesamiento.
- Al comparar las salidas TerrSet `.rst`, usa el mapa inicial `.rst` importado
  para CA_MARKOV; no mezcles ese ráster con el GeoTIFF original si sus metadatos
  CRS no coinciden. El flujo debe conservar la cuadrícula espacial.

## Diseño experimental y métricas

- Parámetros predeterminados en `terrset_ca_markov.py`:
  - MARKOV `--proportional-error 0.15`;
  - CA_MARKOV `--ca-iterations 10`;
  - CA_MARKOV `--ca-filter-type 1`;
  - opción de fondo `1` está fija en el flujo.
- El **diseño principal** usa `--proportional-error 0`: con 0 las probabilidades
  de transición coinciden con el cruce observado 2014→2019; `0.15` queda como
  legado/sensibilidad.
- Iteraciones CA_MARKOV no son años ni pasos de tiempo. El significado de
  códigos de filtro depende de la versión de TerrSet: no inventes valores
  permitidos; verifica la documentación de la instalación antes de recomendar
  filtros distintos de `1`.
- Los ensayos de parámetros deben usar una etiqueta única por configuración y
  mantenerla para agrupar sus intervalos. Cada carpeta específica de trabajo
  debe ser nueva; no sobrescribas/reutilices un trabajo existente. No uses
  resultados de una configuración para completar el manifiesto de otra.
- Compara cada proyección con el mapa observado siguiente y con persistencia
  (mantener el mapa inicial sin cambios). La exactitud global está dominada por
  los píxeles que no cambian; interpreta también matriz de confusión, precisión,
  recall/F1 por clase y FoM.
- FoM (Figure of Merit) mide acuerdo espacial de los cambios:
  `hits / (hits + false_alarms + missed_changes + wrong_transitions)`.
  No la describas como “porcentaje de error” ni como exactitud global.
- Diseño principal vigente: calibra con **2014–2019** y reserva **2024** como
  holdout, usando mapas anuales de ambas fuentes. No elijas parámetros con 2024
  ni presentes 2024 como prueba independiente si lo usaste para ajustar.
  2013–2018→2023 queda como legado/sensibilidad por el 2018 derivado no
  comparable; no lo presentes como la validación principal.
- El `.rgf` plano usa `class_1`/`class_2` de MARKOV y hace que el CA aplique
  sobre todo el cambio neto. La prueba sintética con idoneidad espacial produjo
  270 pérdidas y 110 ganancias, cerca de las 267/111 esperadas: la idoneidad es
  la pieza que falta para el “dónde”. Ya existe `--mce` con una superficie
  logística (pesos en `mce/weights.json`, cinco drivers incluida pendiente
  Copernicus). El borde de la superficie se recalcula con el mapa de inicio de
  la proyección (`job.map_t2`, p. ej. 2019), no con el de calibración; la corrida
  `anual_2014_2024_mce_edge2019` reemplaza a la anterior `anual_2014_2024_mce`.
  Resultado: la FoM sube (MapBiomas 5.00→13.01; IDEAM 7.20→18.51) y aparecen
  ganancias, pero la exactitud global, F1 y A empeoran; Q no cambia porque la
  demanda la fija MARKOV. En IDEAM Q sigue alto
  porque la matriz 2014→2019 subestima la pérdida neta 2019→2024. Presenta
  **línea base y MCE como configuraciones con intercambio**, no como que MCE sea
  superior; no elijas con 2024. `--mce` requiere `--run-label` y alinea el `.rdc`
  de idoneidad con el t2; no reutilices carpetas parciales.
- Calibración histórica MapBiomas (Tibú, PE=0): 2008–2013→2018 FoM base 1.91 /
  MCE 7.93; 2013–2018→2023 base 5.43 / MCE 12.07. Probar 5, 10 y 15 iteraciones
  CA en 2013–2018 dio las mismas métricas. El 2024 MCE corregido (13.01) queda
  ligeramente por encima de ese rango; no cambia la conclusión de habilidad
  espacial limitada.
  Quindío es solo caso de verificación, no zona de estudio; la sensibilidad
  9=bosque vs 9=no bosque cambia FoM 0.69→0.57; no elijas el mapeo por Quindío.
- Describe resultados como concordancia con productos MapBiomas/IDEAM, no como
  precisión frente a verdad de campo. Registra el número de píxeles válidos y
  las exclusiones cuando informes métricas.

## Archivos y conservación de resultados

- No alteres descargas originales. Guarda entradas en `datos/input/` y
  resultados derivados en `datos/processed/`; las carpetas de datos están
  excluidas de Git.
- No borres, reemplaces ni “limpies” salidas existentes. Las carpetas bajo
  `datos/processed/recortes_tibu/calibration_runs/<etiqueta>/<trabajo>` son
  evidencia de ejecución y contienen `experiment.json`, entradas importadas,
  artefactos TerrSet e informes.
- Una ejecución nueva requiere carpeta de trabajo inexistente. Para generar
  informes de un modelo ya terminado, usa `--revalidate-existing` con su
  etiqueta/período; esto no ejecuta MARKOV ni CA_MARKOV, aunque puede llamar
  `GEOTIFF` mediante COM si falta importar el mapa observado. Si falta el `.rdc`
  de la proyección, el resultado está incompleto y hay que corregir/repetir la
  ejecución del modelo; no fabriques el descriptor.
- `summarize_calibration.py` debe incluir solo informes de proyección y
  persistencia completos y manifiestos presentes. Si falta alguno, informa el
  problema; no generes filas de éxito con datos parciales.
- No agregues a Git GeoTIFF, `.rst`, `.rdc`, CSV de resultados ni informes
  derivados salvo petición explícita. Conserva los cambios ajenos del worktree.

## Ejemplos PowerShell

Ejecuta desde la raíz del repositorio. Usa el intérprete local `.venv`:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py --help
```

Ejecuta un período en una carpeta aislada. Elige una etiqueta que aún no exista
para ese período:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source mapbiomas `
  --period 2003_2008 `
  --mapbiomas-class-map "config\forest_no_forest.csv" `
  --run-label ejemplo_unico
```

Ejecuta un intervalo binario de calibración:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source mapbiomas `
  --period 2003_2008 `
  --mapbiomas-class-map "config\forest_no_forest.csv"
```

Ejecuta un candidato nuevo; cambia un parámetro por vez y usa otra etiqueta por
configuración:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source mapbiomas `
  --period 2003_2008 `
  --mapbiomas-class-map "config\forest_no_forest.csv" `
  --proportional-error 0.10 `
  --ca-iterations 10 `
  --ca-filter-type 1 `
  --run-label candidato_pe010
```

El mismo `--run-label` puede agrupar otro intervalo solo si su carpeta de
trabajo no existe. No vuelvas a ejecutar el mismo período con la misma
etiqueta.

Revalida una ejecución existente sin repetir MARKOV/CA_MARKOV:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --period 2003_2008 `
  --run-label candidato_pe010 `
  --revalidate-existing
```

Actualiza el informe offline después de completar informes nuevos:

```powershell
.\.venv\Scripts\python.exe summarize_calibration.py `
  --results-dir "datos\processed\recortes_tibu"
```

## Cambios y verificación

- Inspecciona `git status --short` antes de editar. No reviertas trabajo local
  del usuario ni sobrescribas salidas generadas.
- Mantén cambios acotados, sigue el estilo del archivo y añade pruebas
  focalizadas que fallen sin el cambio.
- Para Python, usa el entorno `.venv`; ejecuta las pruebas relacionadas o, para
  una validación completa:

  ```powershell
  .\.venv\Scripts\python.exe -m unittest discover -s tests -v
  git diff --check
  ```

- No ejecutes TerrSet/COM, no generes simulaciones costosas y no descargues
  datos durante una tarea de documentación o revisión de resultados, salvo
  autorización expresa. Los procesos COM requieren Windows y una instalación
  activa de TerrSet.
