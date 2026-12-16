# TerrSet MARKOV / CA_MARKOV: flujo replicable de cambios de cobertura (caso Tibú)

Este proyecto coordina los módulos originales `GEOTIFF`, `RECLASS`, `MARKOV` y
`CA_MARKOV` de TerrSet desde Python en Windows mediante la API COM. Python
prepara los mapas MapBiomas e IDEAM y ejecuta TerrSet para las reclasificaciones
y el modelado; no reimplementa MARKOV ni CA_MARKOV.

Los recortes de entrada se guardan por separado en `datos\input\mapbiomas` y
`datos\input\ideam`. El flujo procesa la extensión completa de los recortes y
deja cada fuente e intervalo en su propia carpeta bajo
`datos\processed\recortes_tibu`.

> **Valida las leyendas antes de usar resultados científicos.** Los recortes
> del caso Tibú comparten tamaño (2211 × 3286), resolución (30 m), extensión y
> CRS EPSG:3116. El mapa IDEAM 2018 se deriva del producto de cambio 2017–2018
> con `RECLASS`; el mapa original de cambio se conserva.

Este repositorio versiona el código, las pruebas y la documentación. Los datos
de entrada, los resultados de TerrSet, las figuras, los archivos de contexto
local y las notas internas de trabajo no se versionan; están excluidos en
`.gitignore`.

## Requisitos

- Windows y TerrSet instalado con su servidor COM (`IDRISI32.IdrisiAPIServer`).
- Python disponible desde PowerShell o la terminal de VS Code.
- Los GeoTIFF de entrada descritos en las secciones siguientes.

Con el entorno virtual del repositorio activo, instala las dependencias:

```powershell
python -m pip install -r requirements.txt
```

Si todavía no tienes el entorno virtual:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

En VS Code, selecciona el intérprete de `.venv`.

## Ejecutar sin editar rutas

Desde la raíz del repositorio, con `.venv` configurado:

> **Cuidado:** la ejecución sin `--period` procesa todos los trabajos
> disponibles y, sin `--run-label`, usa las carpetas estándar que pueden
> contener resultados previos. Inspecciona `datos\processed\recortes_tibu`
> antes de lanzarla. Para conservar corridas y comparar parámetros, usa
> `--period` y una etiqueta nueva.

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py
```

Por defecto, el script procesa las fuentes y trabajos disponibles. Para limitar
la ejecución a una sola fuente:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py --source mapbiomas
.\.venv\Scripts\python.exe terrset_ca_markov.py --source ideam
```

Con `--source all` (el valor predeterminado), el script procesa la fuente que
esté disponible; si no encuentra trabajos de ninguna fuente, informa las
ubicaciones revisadas. Si se selecciona una sola fuente, esta debe tener los
archivos requeridos.

Consulta los argumentos disponibles sin iniciar TerrSet:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py --help
```

### Configuración de caso (`--case-config`)

La opción `--case-config` carga la definición del caso. El valor por defecto es
`configs/tibu_case.json`; Tibú queda como caso de referencia, no como única
configuración.

La configuración actual controla:

- Rutas de entrada, MapBiomas, MapBiomas histórico, serie anual, IDEAM,
  procesados y raíz de trabajo.
- `class_mapping` (se usa si no se pasa `--mapbiomas-class-map`).
- Clases: código, etiqueta y color; las etiquetas se pasan a la validación.
- `file_patterns`: patrón de nombres para MapBiomas anual, IDEAM anual e IDEAM
  de cambio. Los patrones anuales deben incluir `{year}`; por defecto reproducen
  los nombres de Tibú.
- `ideam_legacy_intervals`: pares `[inicio, fin]` que usan el mapa de cambio
  IDEAM (2013–2018 y 2018–2023 en Tibú). Si se deja vacío, `--period all`
  descubre intervalos anuales consecutivos con el patrón IDEAM; un caso nuevo
  debe declararlo explícitamente.
- `validation_year` (informativo por ahora).
- Rutas de pesos y drivers MCE, si no se pasan `--mce-weights`/`--mce-drivers`.

Las rutas relativas se resuelven contra `base_dir`, que a su vez es relativo al
archivo de configuración. Ejemplo actual: `configs/tibu_case.json` usa
`base_dir: ".."` y rutas `datos/...` desde la raíz del repositorio.

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --case-config "configs\tibu_case.json" `
  --period 2014_2019 `
  --run-label ejemplo_caso
```

**Estado de la extracción:** el caso controla rutas, patrones de nombres,
mapeo, etiquetas, intervalos IDEAM legados/automáticos, pesos/drivers MCE y
etiquetas/colores del reporte (`summarize_calibration.py --case-config`).
Ya se ejecutó el flujo completo en Quindío con otra cuadrícula, otro mapeo de
clases y pesos propios. Siguen pendientes: adaptadores de otras fuentes,
idoneidad para N clases, la automatización de drivers y el reporte/CSV para N
clases. No cambies las clases a más de dos todavía: `--mce`, el reporte y parte
de la validación mantienen supuestos binarios. La meta es quitar esos supuestos
sin romper Tibú.

En `weights.json`, `driver_types` permite declarar si cada driver es
`distance`, `edge` o `slope`; `mce_suitability.py` ya no busca nombres fijos de
vías/urbanos/ríos. `mce_weights.py` acepta `--mapbiomas-dir` repetible,
`--mapbiomas-pattern`, `--edge-driver`, `--validation-edge-driver`,
`--driver-dir`, `--output` y los años de entrenamiento/validación; con eso se
reentrenaron los pesos de 2008–2013 y 2013–2018 sin reutilizar los de 2014–2019.

### MapBiomas Colombia, Colección 3

Coloca los GeoTIFF recortados en `datos\input\mapbiomas`:

```text
mapbiomas_tibu_2013.tif
mapbiomas_tibu_2018.tif
mapbiomas_tibu_2023.tif
```

El script descubre los archivos `mapbiomas_tibu_AÑO.tif` en
`datos\input\mapbiomas` y `datos\input\mapbiomas_historical`, los ordena por
año y crea un trabajo por cada par consecutivo disponible. Se requieren al
menos dos años. Todos los rásteres detectados deben compartir cuadrícula. Las
clases válidas se recodifican a códigos consecutivos para TerrSet; 0 y 255 se
tratan como fondo/NoData, no como clases. Cada intervalo incluye
`mapbiomas_class_mapping.csv`, que conserva la correspondencia con los códigos
originales.

Para modelar MapBiomas en modo bosque/no bosque, se puede proporcionar una
tabla externa de reclasificación. El ejemplo aprobado para este estudio está
en [`config/forest_no_forest.csv`](config/forest_no_forest.csv): el código
MapBiomas original 3 pasa a bosque (1), y los demás códigos incluidos pasan a
no bosque (2). El flujo valida que la tabla cubra las clases presentes y
escribe los resultados en carpetas separadas, sin sobrescribir las salidas de
nueve clases.

Ejecuta solo el intervalo 2013–2018:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source mapbiomas `
  --period 2013_2018 `
  --mapbiomas-class-map "config\forest_no_forest.csv"
```

La proyección binaria queda en
`datos\processed\recortes_tibu\mapbiomas_forest_no_forest_2013_2018`.
El flujo conserva allí también `mapbiomas_2023.tif` reclasificado y lo importa
a IDRISI como `mapbiomas_2023.rst` para usarlo como referencia observada.
Con `--period 2013_2018` no ejecuta MARKOV para 2018–2023.

Para ejecutar un intervalo histórico:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source mapbiomas `
  --period 2003_2008 `
  --mapbiomas-class-map "config\forest_no_forest.csv"
```

Cuando está disponible el mapa del siguiente período (en este ejemplo, 2013),
el flujo también lo prepara e importa para validación. Cada proyección avanza
un intervalo del mismo tamaño que el par de mapas de entrada; por ejemplo,
2003–2008 proyecta a 2013.

### Descargar y recortar años históricos adicionales

Para ampliar la serie sin cambiar de producto, usa **MapBiomas Colombia,
Colección 3.0**, la misma colección de los recortes actuales. La página oficial
indica que su Toolkit permite descargar años de 1985 a 2024:

- [Mapas de las colecciones y opciones de descarga](https://colombia.mapbiomas.org/descargas/mapas-de-las-colecciones/)
- [Plataforma MapBiomas Colombia](https://plataforma.mapbiomas.org/projects/mapbiomas/colombia)
- [Toolkit de descarga para geometrías propias en Google Earth Engine](https://code.earthengine.google.com/?scriptPath=users%2Fmapbiomascolombia%2Fuser-toolkit%3Amapbiomas-user-toolkit-lulc.js)

Para la primera ampliación descarga **2003 y 2008**. Conserva los mapas ya
preparados de 2013, 2018 y 2023. Así se podrán evaluar dos hindcasts de cinco
años (2003–2008 para predecir 2013 y 2008–2013 para predecir 2018) y reservar
2013–2018 para predecir 2023 como evaluación final, siempre que 2023 no se use
para elegir parámetros. Esto crea pruebas históricas adicionales, pero no
convierte IDEAM o MapBiomas en verdad de terreno independiente.

Pasos recomendados:

1. En la página oficial de MapBiomas, abre la plataforma y selecciona la capa
   anual de **Cobertura y Uso del Suelo** de la **Colección 3.0**. Descarga los
   años 2003 y 2008 en GeoTIFF. La página oficial ofrece los mapas anuales por
   región/año y la opción de descarga en “Crear análisis”; para una geometría
   personalizada también documenta el Toolkit de Google Earth Engine.
2. Usa la misma geometría de Tibú que produjo los recortes actuales. Si
   descargas el mapa nacional o una cobertura más amplia, recórtalo con esa
   geometría en QGIS (`Ráster > Extracción > Recortar ráster por capa de
   máscara`) y guarda una copia del original sin modificar.
3. En QGIS, inspecciona el CRS, tamaño de píxel, extensión, valores de clase y
   NoData del recorte. Para compararlo con la cuadrícula existente, reproyecta
   solo si hace falta y fija la cuadrícula de referencia del proyecto; usa
   vecino más cercano para conservar los códigos categóricos. No uses
   interpolación bilineal/cúbica ni conviertas las clases antes de revisar su
   correspondencia.
4. Guarda los nuevos archivos inicialmente en
   `datos\input\mapbiomas_historical` como
   `mapbiomas_tibu_2003.tif` y `mapbiomas_tibu_2008.tif`. Conserva también la
   URL, colección, fecha de descarga y nombres originales en una nota local.
5. Guarda los recortes con los nombres indicados en
   `datos\input\mapbiomas_historical`. El flujo ya descubre esta carpeta y
   admite intervalos dinámicos; para ejecutar un período concreto usa
   `--source mapbiomas --period AÑO_INICIAL_AÑO_FINAL`. Mantén las salidas
   anteriores: cada intervalo genera su propia carpeta de trabajo.

Los recortes 2003 y 2008 de este proyecto ya se generaron desde
`INTEGRACION-COLOMBIA-COL3-2003.tif` y
`INTEGRACION-COLOMBIA-COL3-2008.tif`, usando el límite municipal de Tibú del
shapefile `MGN_MPIO_POLITICO.shp` (código `MPIO_CDPMP = 54810`). Están en
`datos\input\mapbiomas_historical`. Ambos conservan la cuadrícula existente
(2211 × 3286, EPSG:3116, 30 m; NoData 255). Una comprobación con el recorte
existente de 2013 dio la misma cuadrícula y coincidencia en todos menos un
píxel de borde; se conserva el recorte original de 2013 sin cambios.

IDEAM también publica mapas de superficie de bosque natural. El catálogo actual
incluye capas para 1990, 2000, 2005, 2010, 2012 y 2013–2025; el producto de
cambio tiene sus propios períodos y leyenda. Consulta las [capas de superficie
de bosque natural](https://bart.ideam.gov.co/smbyc/Superficie%20Cubierta%20Bosque%20Natural/Capas/)
y las [capas de cambio](https://bart.ideam.gov.co/smbyc/Cambio%20en%20la%20superficie%20cubierta%20por%20bosque%20natural/Capas/).
No descargues un año de IDEAM como si fuera el mismo producto MapBiomas ni
combines períodos de cambio sin validar su leyenda, metodología y cuadrícula.

### IDEAM-SMByC

Los recortes anuales van en `datos\input\ideam` como `ideam_tibu_<año>.tif`
(serie 2013–2024; faltan 2018 y 2021, ver “Serie anual IDEAM y limitación del
2018”). El mapa de cambio se llama:

```text
ideam_tibu_change_2017_2018.tif
```

El mapa 2017–2018 contiene estas clases:

| Código | Clase | Estado en 2017 | Estado en 2018 |
|---:|---|---|---|
| 1 | Bosque estable | Bosque | Bosque |
| 2 | Deforestación | Bosque | No bosque |
| 3 | Sin información | NoData | NoData |
| 4 | Regeneración | No bosque | Bosque |
| 5 | No bosque estable | No bosque | No bosque |

El flujo importa el producto a TerrSet y usa `RECLASS` para crear dos mapas
binarios con una leyenda común:

| Mapa derivado | Códigos que se agrupan como bosque (1) | Códigos que se agrupan como no bosque (2) |
|---|---|---|
| 2017 | 1, 2 | 4, 5 |
| 2018 | 1, 4 | 2, 5 |

El código 3 y el NoData 0 permanecen como fondo. El mapa de 2013 y el de 2023
se reclasifican también en TerrSet a bosque (1), no bosque (2) y fondo (0).
Los TIFF originales no se modifican.

#### Serie anual IDEAM y limitación del 2018

La serie anual IDEAM-SMByC 2013–2024 se recortó a la cuadrícula de Tibú y quedó
en `datos\input\ideam\ideam_tibu_<año>.tif`. La serie queda incompleta en 2018 y
2021 porque los paquetes de descarga de BART no incluyen el TIFF anual:

- 2018: el paquete trae el mapa de cambio 2017–2018 (`V5`) y los metadatos del
  anual, pero no el `SBQ...2018.tif`.
- 2021: el paquete trae solo metadatos, mapas y estilos, sin el TIFF anual.

El mapa de 2018 derivado del producto de cambio **no es comparable con la serie
anual**. Con la misma leyenda binaria, el 2018 derivado tiene 1.532.533 píxeles
de bosque; el anual de 2017 tiene 1.392.519 y el de 2019, 1.442.599. El producto
de cambio (`V5`) usa una definición/versión distinta de la de los anuales
(`V6/V7/V8`); no es un problema de unos píxeles.

Por eso, el diseño principal vigente pasa a **2014–2019 → 2024** con mapas
anuales de ambas fuentes y 2024 como holdout. Los intervalos 2013–2018 → 2023 y
2018–2023 se conservan como **legado/sensibilidad** y no deben presentarse como
la validación principal. El código ya acepta `--period 2014_2019` (y
`2019_2024`) con anuales IDEAM; los intervalos 2013–2018/2018–2023 siguen como
legado.

El diseño principal se ejecuta con un período explícito; por ejemplo:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source all `
  --period 2014_2019 `
  --mapbiomas-class-map "config\forest_no_forest.csv" `
  --proportional-error 0 `
  --run-label <etiqueta_nueva>
```

Los comandos siguientes son el flujo IDEAM **legado** (2013–2018 y 2018–2023):

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source ideam `
  --period 2013_2018

.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source ideam `
  --period 2018_2023
```

Para validar una proyección IDEAM contra el año observado, usa
`validate_landcover.py` con la proyección, el mapa observado y el mapa inicial
del período proyectado, como se muestra en [Validar una
proyección](#validar-una-proyección).

### DEM y pendiente (Copernicus GLO-30)

Para la capa de idoneidad se usa el **Copernicus DEM GLO-30** (30 m), disponible
en AWS Open Data:

- Bucket: `https://copernicus-dem-30m.s3.amazonaws.com/`
- Tiles descargados para Tibú (1° × 1°): `N08_00_W073_00`, `N08_00_W074_00`,
  `N09_00_W073_00`, `N09_00_W074_00`.
- Los cuatro GeoTIFF suman ~181 MB; se guardan en `datos/input/dem/` (excluidos
  de Git).
- Cita/licencia: **© DLR e.V. 2010-2014 and © Airbus DS GmbH 2018; ESA
  Copernicus DEM GLO-30**, distribuido por AWS Open Data. Es gratuito con
  atribución; no es dominio público.

Procesamiento reproducible:

```powershell
gdalbuildvrt tibu_dem.vrt datos\input\dem\*.tif
gdalwarp -t_srs EPSG:3116 -tr 30 30 `
  -te 1110390 1404360 1176720 1502940 -r bilinear `
  -dstnodata -9999 tibu_dem.vrt tibu_dem.tif
gdaldem slope tibu_dem.tif slope.tif -alg Horn -p
```

- Salida alineada a la cuadrícula del proyecto: 2211 × 3286, 30 m, EPSG:3116.
- `tibu_dem.tif` y `slope.tif` quedan en
  `datos/processed/recortes_tibu/mce/drivers/` (excluidos de Git).
- Pendiente en porcentaje (Horn), NoData `-9999`; rango útil 0–337 %.
- El MGN no trae DEM; las curvas de nivel no se usaron para no interpolar un
  DEM sin validación.
- No hay PNN/resguardo en el MGN; esa restricción queda pendiente y documentada.

## Qué hace cada ejecución

Con `--period`, el flujo prepara exactamente ese intervalo para MapBiomas e
IDEAM (anuales). Sin `--period`, usa los pares consecutivos MapBiomas y los
intervalos IDEAM legado (2013–2018 y 2018–2023). Para cada par:

1. Verifica clases, NoData y cuadrícula compartida.
2. Recodifica MapBiomas o deriva los mapas IDEAM con `RECLASS`.
3. Ejecuta MARKOV para estimar las transiciones del intervalo de cinco años.
4. Comprueba los archivos de áreas de transición y el grupo `.rgf`.
5. Ejecuta CA_MARKOV y verifica el ráster proyectado.

Los parámetros `PROPORTIONAL_ERROR = 0.15`, `BACKGROUND_OPTION = 1`,
`CA_ITERATIONS = 10` y `CA_FILTER_TYPE = 1` están en
[`terrset_ca_markov.py`](terrset_ca_markov.py). No son una calibración para el
artículo. La opción de fondo 1 mantiene como cero las celdas de fondo/NoData;
`CA_FILTER_TYPE = 1` usa el filtro estándar 5 × 5. Las iteraciones de CA_MARKOV
no representan años. Los tres parámetros de MARKOV/CA_MARKOV se pueden
sobrescribir desde la CLI; si se cambian, hay que proporcionar una etiqueta de
ensayo nueva para mantener los resultados aislados.

### Ensayos de calibración y comparación visual

Cada ensayo etiquetado queda bajo
`datos\processed\recortes_tibu\calibration_runs\<etiqueta>`, con manifiesto
`experiment.json`. El script valida automáticamente la proyección contra el
mapa observado siguiente y calcula una referencia de persistencia (mantener el
mapa inicial sin cambios). También escribe `disagreement_map.tif` para la
proyección. Una misma etiqueta puede agrupar distintos períodos de una
configuración; el directorio concreto de cada período debe ser nuevo y no se
puede ejecutar dos veces con la misma etiqueta y período.

Si TerrSet terminó el modelo pero falló la generación de informes, puedes
revalidar un período ya calculado sin volver a ejecutar MARKOV/CA_MARKOV. Usa la
misma etiqueta y especifica el intervalo afectado:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --period 2003_2008 `
  --run-label candidato_pe010 `
  --revalidate-existing
```

La revalidación usa los rásteres `.rst` importados por TerrSet para mantener la
misma cuadrícula y referencia espacial. Si falta la importación del mapa
observado, la realiza con GEOTIFF, pero no vuelve a ejecutar MARKOV ni
CA_MARKOV.

Ejecuta **solo los dos períodos de calibración** por cada configuración. Usa la
misma etiqueta para agrupar los dos intervalos del ensayo:

Los siguientes nombres de etiqueta son ejemplos. Antes de ejecutar, confirma
que no exista ya la carpeta correspondiente a ese período/configuración.

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source mapbiomas `
  --period 2003_2008 `
  --mapbiomas-class-map "config\forest_no_forest.csv" `
  --run-label actual

.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source mapbiomas `
  --period 2008_2013 `
  --mapbiomas-class-map "config\forest_no_forest.csv" `
  --run-label actual
```

Para un ensayo candidato, cambia **un parámetro a la vez**, usa otra etiqueta y
repite ambos intervalos. Por ejemplo, `0.10` ilustra la sintaxis de un ensayo;
no es una recomendación de valor óptimo:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source mapbiomas `
  --period 2003_2008 `
  --mapbiomas-class-map "config\forest_no_forest.csv" `
  --proportional-error 0.10 `
  --run-label candidato_pe
```

Para comparar el mismo candidato en el segundo intervalo, ejecuta el período
2008–2013 con la misma etiqueta. Esto crea otra carpeta de trabajo bajo la
misma configuración:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source mapbiomas `
  --period 2008_2013 `
  --mapbiomas-class-map "config\forest_no_forest.csv" `
  --proportional-error 0.10 `
  --run-label candidato_pe
```

Para ensayar 15 iteraciones de CA_MARKOV manteniendo el error proporcional
predeterminado, utiliza otra etiqueta y luego repite ambos intervalos con ella:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source mapbiomas `
  --period 2003_2008 `
  --mapbiomas-class-map "config\forest_no_forest.csv" `
  --ca-iterations 15 `
  --run-label candidato_ca15
```

Los valores admitidos por TerrSet dependen del módulo instalado. En particular,
usa solo códigos de filtro `--ca-filter-type` documentados para esa versión;
el valor predeterminado es 1. Los parámetros configurables son:

| Opción | Módulo | Predeterminado |
|---|---|---:|
| `--proportional-error` | MARKOV | 0.15 |
| `--ca-iterations` | CA_MARKOV | 10 |
| `--ca-filter-type` | CA_MARKOV | 1 |

**No repitas un período en una carpeta ya existente.** Una etiqueta agrupa
trabajos de la misma configuración y puede usarse para distintos períodos, pero
cada carpeta `calibration_runs\<etiqueta>\<trabajo>` debe ser nueva. Si una
ejecución se interrumpe y deja una carpeta parcial, no la borres ni la reutilices
sin revisar sus archivos: cambia la etiqueta para un nuevo modelado. Si el
modelo terminó y solo falló la generación de informes, usa la opción de
revalidación descrita en esta sección.

### Línea base 2014–2019 → 2024 (sin idoneidad)

Corrida del 11 de diciembre de 2026 con mapas anuales de ambas fuentes,
`--proportional-error 0` y etiqueta `anual_2014_2024_b`. El holdout es 2024.

| Fuente | Modelo | Persistencia | Δ (pp) | Q | A | FoM | F1 bosque | F1 no bosque | Válidos |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MapBiomas | 80.51 % | 84.80 % | −4.30 | 0.21 % | 19.29 % | 5.00 % | 79.40 % | 81.51 % | 2,956,274 |
| IDEAM | 85.01 % | 84.59 % | +0.42 | 8.98 % | 6.01 % | 7.20 % | 82.32 % | 86.99 % | 2,956,677 |

Con `--proportional-error 0`, las probabilidades de transición de MARKOV
coinciden con el cruce observado 2014→2019: MapBiomas 0.1714/0.0619 e IDEAM
0.1971/0.1513. El CA sigue aplicando sobre todo el cambio neto: MapBiomas no
gana bosque (0 ganancias, 187.640 pérdidas) e IDEAM solo 685 ganancias frente a
55.596 pérdidas. Por eso la FoM es baja y los cambios omitidos son ~419.000 y
~421.000. Una prueba sintética con 300 pérdidas y 100 ganancias produjo 160
pérdidas y 0 ganancias: confirma que el CA aplica solo el cambio neto. Con una
idoneidad espacial de prueba (gradiente), la misma corrida produjo 270 pérdidas
y 110 ganancias (MARKOV esperaba 267/111): la idoneidad es la pieza que falta
para que el CA asigne transiciones brutas. La tabla anterior es la **línea base
sin idoneidad**; el siguiente paso es la idoneidad logística.
La comparación de fuentes muestra el contraste Q/A: MapBiomas acierta
la cantidad (Q 0.21 %) pero localiza mal (A 19.29 %); IDEAM localiza mejor
(A 6.01 %) pero falla la cantidad (Q 8.98 %). Ambas quedan por debajo de FoM 8 %.
La serie IDEAM mezcla versiones del producto (2014 es `V6`; 2019 y 2024 son
`V8`); la comparación debe interpretarse con esa salvedad.

### Idoneidad logística (opción CLI `--mce`) 2014–2019 → 2024

Corrida del 15 de diciembre de 2026 con etiqueta
`anual_2014_2024_mce_edge2019`, `--proportional-error 0` y `--mce`. La idoneidad
es la probabilidad logística de pérdida entrenada con MapBiomas 2014→2019 sobre
cinco drivers (vías, urbanos, ríos, borde forestal de entrenamiento 2014 y
pendiente Copernicus);
se escribe `bosque = 1 − p` y `no bosque = p`. Los pesos se mantienen fijos para
ambas fuentes; el borde se recalcula ahora con el **mapa de inicio de la
proyección (t2 = 2019)**, no con el de calibración (t1 = 2014). La corrida
anterior `anual_2014_2024_mce` se conserva como legado.

| Fuente | Configuración | Modelo | Persistencia | Δ (pp) | Q | A | FoM | F1 bosque | F1 no bosque |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| MapBiomas | Sin idoneidad (`anual_2014_2024_b`) | 80.51 % | 84.80 % | −4.30 | 0.21 % | 19.29 % | 5.00 % | 79.40 % | 81.51 % |
| MapBiomas | Logística (`anual_2014_2024_mce_edge2019`) | 79.01 % | 84.80 % | −5.80 | 0.21 % | 20.78 % | **13.01 %** | 77.81 % | 80.08 % |
| IDEAM | Sin idoneidad (`anual_2014_2024_b`) | 85.01 % | 84.59 % | +0.42 | 8.98 % | 6.01 % | 7.20 % | 82.32 % | 86.99 % |
| IDEAM | Logística (`anual_2014_2024_mce_edge2019`) | 79.41 % | 84.59 % | −5.18 | 8.99 % | 11.60 % | **18.51 %** | 75.72 % | 82.13 % |

La idoneidad **sí restaura las transiciones brutas**: MapBiomas pasa de 187.640
pérdidas/0 ganancias a 272.310/84.670; IDEAM pasa de 55.596/685 a
242.503/187.573. La observación 2019→2024 es 321.485/127.724 en MapBiomas y
388.097/67.546 en IDEAM. El CA deja de ser un asignador neto.

El costo es un intercambio: **la FoM sube** (MapBiomas 5,00→13,01; IDEAM
7,20→18,51), pero **la exactitud global y la F1 bajan** y **A empeora** frente a
la línea base, porque el modelo ahora predice cambios que antes no predecía y
genera más falsas alarmas. En estas corridas, Q se mantuvo casi idéntico entre
configuraciones (MapBiomas 0,21 %; IDEAM 8,99 %), pero no debe presentarse como
una propiedad general de que MARKOV fije la cantidad: Viana et al. (2023)
documentan que CA_MARKOV no respeta necesariamente la cantidad de la cadena.
En IDEAM, Q sigue alto porque la matriz 2014→2019 subestima la pérdida neta
observada 2019→2024; la idoneidad no puede corregir esa demanda. Por eso la
idoneidad logística debe presentarse como una configuración de **detección de
cambios**, no como una mejora de exactitud global, y compararse con la línea
base sin idoneidad; no se elige con 2024.

Reproducción:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --source all `
  --period 2014_2019 `
  --mapbiomas-class-map "config\forest_no_forest.csv" `
  --proportional-error 0 `
  --run-label anual_2014_2024_mce_edge2019 `
  --mce
```

`--mce` requiere `--run-label`; usa por defecto
`datos/processed/recortes_tibu/mce/weights.json` y `.../mce/drivers/`. Los
detalles de la capa están en `mce_weights.py`, `mce_suitability.py` y
`mce/weights.json`. Las carpetas parciales de intentos previos se conservan con
sufijos `_incomplete_block`, `_pe015_aborted`, etc.; no se reutilizan.

### Caso de prueba: Quindío (departamento)

El 14 de diciembre de 2026 se probó el flujo completo fuera de Tibú con el
departamento de Quindío, usando `configs/quindio_case.json`. Es un área de
1.933,57 km², con cuadrícula propia de 1900 × 2383 píxeles a 30 m en
EPSG:3116.

- Límite: `MGN_DPTO_POLITICO.shp`, `DPTO_CCDGO='63'`, extraído con QGIS/GDAL;
  extensión de trabajo 798150–855150 E, 942570–1014060 N.
- MapBiomas Colombia 3.0: rasters nacionales 2014, 2019 y 2024 recortados con
  `gdalwarp` y el polígono departamental.
- IDEAM: TIFF nacionales 2014, 2019 y 2024 leídos desde los ZIP y recortados a
  la misma cuadrícula; no se usan intervalos legados
  (`ideam_legacy_intervals: []`).
- Mapeo de clases: `config/quindio_forest_no_forest.csv`. Se añadieron las
  clases observadas en Quindío: `9` (silvicultura), `29` (afloramiento rocoso),
  `81` y `82` (herbazales/arbustales andinos) se agrupan como **no bosque**;
  `3` es bosque. La leyenda se verificó en la
  [leyenda oficial de MapBiomas Colombia Colección 3](https://colombia.mapbiomas.org/wp-content/uploads/sites/3/2025/10/Codigo-de-la-Leyenda-coleccion-3.pdf).
- DEM: Copernicus GLO-30, tiles `N04_00_W075_00` y `N04_00_W076_00` (~82 MB),
  recortados y convertidos a pendiente Horn en %.
- Drivers y pesos: vías, urbanos y ríos del MGN; borde forestal 2014; los pesos
  logísticos se derivaron para Quindío 2014→2019 con
  `mce_weights.py --mapbiomas-dir ... --driver-dir ...`.
  AUC holdout 0,884; AUC externo 2019→2024 0,846.

Resultados con holdout 2024, PE=0, 10 iteraciones y filtro 1:

| Fuente | Configuración | Modelo | Persistencia | Δ (pp) | Q | A | FoM | F1 bosque | F1 no bosque |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| MapBiomas | Línea base | 95.19 % | 95.99 % | −0.80 | 0.12 % | 4.68 % | 0.69 % | 92.29 % | 96.51 % |
| MapBiomas | Logística | 93.10 % | 95.99 % | −2.89 | 0.06 % | 6.84 % | **9.84 %** | 88.96 % | 94.98 % |
| IDEAM | Línea base | 95.71 % | 95.66 % | +0.05 | 0.47 % | 3.82 % | 4.21 % | 92.00 % | 97.07 % |
| IDEAM | Logística | 95.48 % | 95.66 % | −0.18 | 0.47 % | 4.05 % | **13.37 %** | 91.57 % | 96.92 % |

Píxeles válidos: MapBiomas 2.148.600; IDEAM 2.145.561. La idoneidad logística vuelve a
intercambiar exactitud/F1 por FoM: aparecen ganancias y pérdidas brutas y sube
la detección de cambios, pero la exactitud y A no mejoran. Quindío es un caso
mucho más estable que Tibú, por eso la línea base tiene FoM muy bajo.

Estos resultados de Quindío se conservan como **verificación** de la corrida
previa a la corrección del borde de 2019; la corrida principal de Tibú ya usa
el borde de 2019.

Comandos usados:

```powershell
.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --case-config "configs\quindio_case.json" `
  --source all --period 2014_2019 --proportional-error 0 `
  --run-label qa_quindio_base

.\.venv\Scripts\python.exe terrset_ca_markov.py `
  --case-config "configs\quindio_case.json" `
  --source all --period 2014_2019 --proportional-error 0 `
  --run-label qa_quindio_mce --mce

.\.venv\Scripts\python.exe summarize_calibration.py `
  --results-dir "datos\processed\recortes_quindio" `
  --case-config "configs\quindio_case.json"
```

Este caso vive en `datos/input/quindio` y `datos/processed/recortes_quindio`
(excluidos de Git). No requiere cambios de código: solo configuración, datos y
un mapeo de clases específico.

### Calibración histórica MapBiomas y sensibilidad de clases

El 14 de diciembre de 2026 se corrieron dos períodos históricos de MapBiomas
(Tibú) con PE=0 para comprobar si la configuración actual es estable fuera de
2024. Los pesos de idoneidad se entrenaron para cada período (borde 2008/2013 y
validación 2018/2023) y no se reutilizaron los pesos de 2014–2019.

| Período → validación | Configuración | Modelo | Persistencia | Q | A | FoM |
|---|---|---|---:|---:|---:|---:|
| 2008–2013 → 2018 | Línea base | 86.01 % | 87.49 % | 6.01 % | 7.97 % | 1.91 % |
| 2008–2013 → 2018 | Logística | 80.39 % | 87.49 % | 6.01 % | 13.60 % | 7.93 % |
| 2013–2018 → 2023 | Línea base | 80.21 % | 84.17 % | 2.01 % | 17.78 % | 5.43 % |
| 2013–2018 → 2023 | Logística | 78.40 % | 84.17 % | 2.01 % | 19.59 % | 12.07 % |

- AUC de idoneidad 2008–2013: 0,716 holdout / 0,602 externo; 2013–2018:
  0,683 / 0,554.
- Probar 5, 10 y 15 iteraciones CA en 2013–2018 dio las mismas métricas (FoM
  12,07); las iteraciones no están mejorando el resultado con esta
  configuración.
- El FoM 2024 de Tibú (13,01 % con la corrida corregida
  `anual_2014_2024_mce_edge2019`) queda ligeramente por encima del rango
  histórico observado (7,93–12,07 %); no cambia la conclusión de que el modelo
  tiene habilidad espacial limitada.
- En todos los períodos el modelo queda por debajo de la persistencia en
  exactitud; la idoneidad logística sube FoM y baja exactitud/F1/A.

**Sensibilidad de clases en Quindío** (solo como caso de verificación; no es la
zona de estudio). Se comparó el mapeo actual, con `9` (silvicultura) como no
bosque, frente a un escenario que la agrupa como bosque:

| Mapeo | Modelo | Q | A | FoM | F1 bosque | F1 no bosque |
|---|---:|---:|---:|---:|---:|---:|
| 9 = no bosque (actual) | 95.19 % | 0.12 % | 4.68 % | 0.69 % | 92.29 % | 96.51 % |
| 9 = bosque (sensibilidad) | 94.91 % | 0.05 % | 5.04 % | 0.57 % | 92.63 % | 96.11 % |

La definición de bosque cambia las métricas de forma moderada. El mapeo actual
es coherente con la leyenda Col 3 (9 es silvicultura, dentro de área
agropecuaria); el escenario alternativo se documenta como sensibilidad, no como
la definición principal.

Los informes ahora explican la leyenda en el HTML: qué significa cada color,
qué es desacuerdo, qué son los pares observado/predicho, qué es la gris de
NoData y cómo se leen Q, A y FoM. Tibú tiene 21 filas y 105 mapas; Quindío 5
filas y 25 mapas.

### Otros ensayos (calibración MapBiomas y legado)

Al 11 de diciembre de 2026, el informe reúne los ensayos anteriores al diseño
principal. El candidato usa error proporcional `0.10`, 10 iteraciones y filtro
`1`; los parámetros actuales usan error `0.15`, 10 iteraciones y filtro `1`.

| Configuración/etiqueta | Período modelado → observado | Uso | Exactitud modelo | Persistencia | Diferencia (pp) | FoM de cambio | Píxeles válidos |
|---|---|---|---|---:|---:|---:|---:|---:|
| Parámetros actuales (`0.15`) | 2003–2008 → 2013 | Calibración | 86.98 % | 89.56 % | −2.58 | 0.84 % | 2,956,274 |
| `candidato_pe010` (`0.10`) | 2003–2008 → 2013 | Calibración | 88.52 % | 89.56 % | −1.04 | 0.27 % | 2,956,274 |
| Parámetros actuales (`0.15`) | 2008–2013 → 2018 | Calibración | 83.88 % | 87.49 % | −3.61 | 6.14 % | 2,956,275 |
| `candidato_pe010_2` (`0.10`) | 2008–2013 → 2018 | Calibración | 84.53 % | 87.49 % | −2.96 | 4.69 % | 2,956,275 |
| Parámetros actuales (`0.15`) | 2013–2018 → 2023 | Legado (2023) | 79.96 % | 84.17 % | −4.21 | 6.27 % | 2,956,275 |

> **Aviso (2026-12-11):** la fila 2013–2018 → 2023 usa el 2018 derivado del
> producto de cambio, que no es comparable con la serie anual. Se conserva como
> legado/sensibilidad; el diseño principal vigente es 2014–2019 → 2024. Ver
> “Serie anual IDEAM y limitación del 2018”.

Las dos etiquetas `candidato_pe010` y `candidato_pe010_2` usan los mismos
parámetros; están separadas porque cada trabajo se guarda en una carpeta propia.
La carpeta del período 2008–2013 bajo `candidato_pe010` no tiene informes
completos y no forma parte de la tabla. El informe visual y el CSV se reconstruyen
solo con los pares de informes de proyección/persistencia que están completos.

En ambos hindcasts la exactitud general del modelo quedó por debajo de
persistencia. Frente a `0.15`, el error proporcional `0.10` mejoró la exactitud
general en 1.55 puntos para 2013 y 0.65 puntos para 2018, pero redujo la FoM en
0.57 y 1.45 puntos, respectivamente. Es un intercambio entre ajuste global y
acuerdo de cambios; no demuestra que `0.10` sea mejor ni óptimo.

Las métricas se comparan contra productos MapBiomas, no contra verdad de
terreno. La fila 2013–2018 → 2023 queda como legado/sensibilidad por el 2018
derivado; el holdout principal vigente es **2024** (diseño 2014–2019 → 2024).
No uses 2024 para seleccionar parámetros. Compara configuraciones con los mismos
hindcasts antes de decidir.

Más detalle de la evaluación del candidato:

| Referencia | F1 bosque | F1 no bosque | Aciertos de cambio | Falsas alarmas | Cambios omitidos |
|---:|---:|---:|---:|---:|---:|
| 2013 | 91.05 % | 84.03 % | 908 | 31,572 | 307,674 |
| 2018 | 86.45 % | 81.97 % | 22,518 | 110,052 | 347,409 |

El bajo número de cambios acertados frente a falsas alarmas y cambios omitidos
explica la FoM reducida, especialmente para 2013. La exactitud global, por sí
sola, puede ocultar esta dificultad porque muchos píxeles permanecen estables.
Interpreta conjuntamente exactitud, persistencia, matriz de confusión, F1 por
clase y FoM; no elijas el modelo solo por el valor más alto de una métrica.

El informe resume tanto ensayos etiquetados como los informes de validación
anteriores:

```powershell
.\.venv\Scripts\python.exe summarize_calibration.py `
  --results-dir "datos\processed\recortes_tibu" `
  --case-config "configs\tibu_case.json"
```

`--case-config` es opcional: toma las etiquetas y colores de las clases del
caso. Sin él, el informe usa `Bosque`/`No bosque`.

Abre `datos\processed\recortes_tibu\calibration_report\index.html`. Incluye
gráficos SVG de exactitud general frente a persistencia y FoM, además de una
tabla CSV con resultados y parámetros. Los informes marcan 2024 como holdout
principal (2023 en el legado): úsalo para la comprobación final, no para
seleccionar la configuración. La herramienta organiza las comparaciones, pero
no selecciona parámetros automáticamente.

Para abrir el informe desde PowerShell:

```powershell
Start-Process "datos\processed\recortes_tibu\calibration_report\index.html"
```

## Resultados y archivos locales

Cada análisis se guarda en una carpeta independiente:

```text
datos\processed\recortes_tibu\mapbiomas_2013_2018
datos\processed\recortes_tibu\mapbiomas_2018_2023
datos\processed\recortes_tibu\mapbiomas_2003_2008
datos\processed\recortes_tibu\mapbiomas_2008_2013
datos\processed\recortes_tibu\ideam_2013_2018
datos\processed\recortes_tibu\ideam_2018_2023
```

Allí quedan los GeoTIFF preparados, los `.rst` y `.rdc` importados, las salidas
de MARKOV y el mapa `proyeccion_*.rst` de CA_MARKOV. Los datos fuente y los
resultados generados están excluidos de Git. También quedan las reglas `.rcl`
utilizadas por TerrSet para reproducir las reclasificaciones IDEAM.

Al repetir una ejecución, TerrSet puede regenerar los resultados con los
mismos nombres. Copia aparte cualquier salida que quieras conservar.

## Validar una proyección

[`validate_landcover.py`](validate_landcover.py) compara un ráster proyectado
con uno observado sin ejecutar TerrSet ni modificar los mapas de entrada. No
tiene rutas, fuentes ni años fijos: acepta rásteres categóricos de una banda
compatibles con Rasterio, por ejemplo GeoTIFF o IDRISI `.rst`.

Los mapas deben tener el mismo CRS, dimensiones, transformación espacial y
códigos de clase equivalentes. El validador se detiene si la cuadrícula no
coincide; no remuestrea automáticamente. El NoData declarado por cada archivo
se excluye siempre. Añade `--exclude-value` para otros códigos de fondo, por
ejemplo `0`. Las métricas se calculan sobre la máscara común de píxeles válidos.

Desde la raíz del proyecto, para validar IDEAM 2023:

```powershell
python validate_landcover.py `
  --prediction "datos\processed\recortes_tibu\ideam_2013_2018\proyeccion_ideam_2013_2018.rst" `
  --reference "datos\processed\recortes_tibu\ideam_2018_2023\ideam_2023.rst" `
  --baseline "datos\processed\recortes_tibu\ideam_2013_2018\ideam_2018.rst" `
  --exclude-value 0 `
  --class-label "1=Bosque" `
  --class-label "2=No bosque" `
  --output-dir "datos\processed\recortes_tibu\validacion_ideam_2013_2018_vs_2023" `
  --write-error-map
```

Para MapBiomas, usa la proyección y el mapa observado con los códigos compartidos:

```powershell
python validate_landcover.py `
  --prediction "datos\processed\recortes_tibu\mapbiomas_2013_2018\proyeccion_mapbiomas_2013_2018.rst" `
  --reference "datos\processed\recortes_tibu\mapbiomas_2018_2023\mapbiomas_2023.rst" `
  --baseline "datos\processed\recortes_tibu\mapbiomas_2013_2018\mapbiomas_2018.rst" `
  --exclude-value 0 `
  --output-dir "datos\processed\recortes_tibu\validacion_mapbiomas_2013_2018_vs_2023" `
  --write-error-map
```

Después de generar la proyección binaria, valida esa corrida con:

```powershell
.\.venv\Scripts\python.exe validate_landcover.py `
  --prediction "datos\processed\recortes_tibu\mapbiomas_forest_no_forest_2013_2018\proyeccion_mapbiomas_forest_no_forest_2013_2018.rst" `
  --reference "datos\processed\recortes_tibu\mapbiomas_forest_no_forest_2013_2018\mapbiomas_2023.rst" `
  --baseline "datos\processed\recortes_tibu\mapbiomas_forest_no_forest_2013_2018\mapbiomas_2018.rst" `
  --exclude-value 0 `
  --class-label "1=Bosque" `
  --class-label "2=No bosque" `
  --output-dir "datos\processed\recortes_tibu\validacion_mapbiomas_binario_2013_2018_vs_2023" `
  --write-error-map
```

`--baseline` es opcional; al incluir el mapa observado inicial, el informe
calcula FoM para cambios de clase. Cuenta como acierto un cambio cuyo código
predicho coincide con el observado; las falsas alarmas, los cambios omitidos y
las transiciones a una clase incorrecta forman el denominador:
`FoM = aciertos / (aciertos + falsas alarmas + omitidos + transiciones incorrectas)`.
El validador también genera matrices de confusión, exactitud general, desacuerdo
de cantidad y de asignación, y métricas por clase. Las tasas del JSON y CSV
están expresadas como porcentajes. Los archivos generados son
`summary.json`, `confusion_matrix.csv` y
`class_metrics.csv`; con `--write-error-map` se añade un GeoTIFF donde 1 indica
desacuerdo, 0 acuerdo y 255 píxeles excluidos. Añade
`--write-class-pair-map` para generar `class_pair_map.tif` y
`class_pair_legend.csv`, que identifican el par de clases de cada píxel.

Las etiquetas `--class-label` solo cambian cómo se muestran los códigos; no
reclasifican los rásteres. Asegúrate de que los códigos de ambos mapas tengan
el mismo significado antes de comparar. Para MapBiomas, revisa
`mapbiomas_class_mapping.csv`. Si 2023 se usa para evaluar una proyección, no
ajustes parámetros usando ese resultado y sigas llamándolo una validación
independiente.

## Para pasar de la prueba al artículo de Tibú

Usa los hindcasts MapBiomas 2003–2008→2013 y 2008–2013→2018 para comparar
parámetros (solo MapBiomas; fuera de la ventana común). Para la comparación
IDEAM–MapBiomas, usa el diseño anual **2014–2019 → 2024**: calibra con
2014–2019 y evalúa una sola vez 2024 como holdout. No ajustes parámetros con
2024. La corrida 2013–2018→2023 queda como legado/sensibilidad por el 2018
derivado no comparable; no la presentes como holdout principal. Revisa las
matrices, las áreas, la máscara de píxeles válidos y las métricas por clase
antes de presentar resultados del artículo.

## Solución de problemas

### Falta `pywin32` o `rasterio`

Activa `.venv` e instala las dependencias:

```powershell
python -m pip install -r requirements.txt
```

### No se detectan los archivos

Verifica que existan al menos dos GeoTIFF MapBiomas con nombres
`mapbiomas_tibu_AÑO.tif` en `datos\input\mapbiomas` o
`datos\input\mapbiomas_historical`, y que todos los años compartan la misma
cuadrícula. Los tres recortes IDEAM deben estar en `datos\input\ideam`, con los
nombres indicados arriba. El script no procesa los ZIP ni los recortes con
nombres originales directamente.

### Error de activación COM `0x80080005`

Windows no pudo iniciar o conectar con el servidor COM de TerrSet. Confirma que
TerrSet esté instalado y que `IDRISI32.IdrisiAPIServer` esté registrado. Como
primera prueba, cierra TerrSet completamente y ejecuta el script desde la misma
cuenta de Windows y con el mismo nivel de permisos. Si persiste, usa **Repair**
en el instalador de TerrSet o consulta el soporte de Clark Labs. Evita editar
el Registro o ejecutar `regsvr32` con archivos al azar.

La revalidación puede necesitar la API COM para importar el mapa observado con
`GEOTIFF`, pero no ejecuta de nuevo MARKOV ni CA_MARKOV. Si COM no está
disponible, abre TerrSet e inténtalo otra vez. Si el archivo proyectado `.rst`
no tiene su descriptor `.rdc`, la salida de CA_MARKOV está incompleta: corrige
o repite el modelado con una etiqueta nueva; no crees el `.rdc` manualmente.

### Error de CRS en una comparación

No compares directamente el GeoTIFF original EPSG:3116 con una salida IDRISI
`.rst` que declare un CRS local diferente. En la validación automática, el mapa
inicial, la predicción y el mapa observado deben ser las versiones IDRISI
importadas en la misma cuadrícula. Para rehacer únicamente los informes de un
modelo completo usa `--revalidate-existing`; no relajes la comprobación de CRS
ni declares un CRS a mano para ocultar el desacuerdo.

### MARKOV o CA_MARKOV no produce una salida

Revisa el mensaje de TerrSet y `Idrisi32.log` en la carpeta del análisis.
Comprueba también los archivos de entrada y sus valores. La instalación de
TerrSet contiene documentación útil:

- `Documentation\idrisi32_api.pdf`
- `Documentation\Python_API_Example.zip`
- `MacroParams\markov.imp`
- `MacroParams\ca_markov.imp`
- `MacroParams\reclass.imp`
- `MacroParams\geotiff.imp`

## Referencias

- IDEAM, Sistema de Monitoreo de Bosques y Carbono: productos 2013, 2018 y
  2023 descargados desde el [catálogo BART IDEAM](https://bart.ideam.gov.co/cneideam/Capasgeo/).
- MapBiomas Colombia, Colección 3.0 (2003, 2008, 2013, 2018 y 2023), descargado desde la
  [carpeta pública de MapBiomas](https://drive.google.com/drive/folders/1J6FcSFzAAJLAIbFXWDA-Rq1GXCXM_M0F).
- Copernicus DEM GLO-30 (tiles N08/W073, N08/W074, N09/W073, N09/W074),
  [AWS Open Data](https://registry.opendata.aws/copernicus-dem/), © DLR e.V.
  2010-2014 / © Airbus DS GmbH 2018, ESA.
- Para productos y períodos oficiales disponibles, consulta el
  [Geoportal Ambiental Institucional del IDEAM](https://www.ideam.gov.co/geoportal-ambiental-institucional)
  y la [página de descargas de MapBiomas Colombia](https://colombia.mapbiomas.org/descargas/mapas-de-las-colecciones/).
