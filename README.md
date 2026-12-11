# TerrSet MARKOV / CA_MARKOV: recortes de Tibú

Este proyecto coordina los módulos originales `GEOTIFF`, `RECLASS`, `MARKOV` y
`CA_MARKOV` de TerrSet desde Python en Windows mediante la API COM. Python
prepara los mapas MapBiomas y ejecuta TerrSet para las reclasificaciones y el
modelado; no reimplementa MARKOV ni CA_MARKOV.

Los recortes de entrada se guardan por separado en `datos\input\mapbiomas` y
`datos\input\ideam`. El flujo procesa la extensión completa de los recortes y
deja cada fuente e intervalo en su propia carpeta bajo
`datos\processed\recortes_tibu`.

> **Valida las leyendas antes de usar resultados científicos.** Los seis
> recortes disponibles comparten tamaño (2211 × 3286), resolución (30 m),
> extensión y CRS EPSG:3116. El mapa IDEAM 2018 se deriva del producto de
> cambio 2017–2018 con `RECLASS`; el mapa original de cambio se conserva.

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

Desde la raíz del repositorio:

```powershell
python terrset_ca_markov.py
```

Por defecto, el script detecta y prueba todas las fuentes disponibles. Para
probar una sola:

```powershell
python terrset_ca_markov.py --source mapbiomas
python terrset_ca_markov.py --source ideam
```

Si una fuente no está disponible, el script procesa la otra. Si no encuentra
ninguna, informa las ubicaciones en las que buscó.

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

Ejecuta solo el intervalo de calibración:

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

Coloca los tres recortes en `datos\input\ideam` con estos nombres:

```text
ideam_tibu_2013.tif
ideam_tibu_change_2017_2018.tif
ideam_tibu_2023.tif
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

## Qué hace cada ejecución

El flujo prepara un trabajo por cada par consecutivo MapBiomas detectado y los
dos intervalos IDEAM configurados (2013–2018 y 2018–2023). Para cada par:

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
no representan años.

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

El diseño del estudio plantea calibrar 2013–2018 y validar contra 2023 sobre
Tibú. La salida de CA_MARKOV del intervalo 2013–2018 es la proyección a
contrastar con el mapa observado 2023. La corrida 2018–2023 proyecta un período
posterior y no es una validación contra 2023. Revisa las matrices, las áreas y
las métricas de acuerdo antes de tratar las proyecciones como resultados del
artículo.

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
- Para productos y períodos oficiales disponibles, consulta el
  [Geoportal Ambiental Institucional del IDEAM](https://www.ideam.gov.co/geoportal-ambiental-institucional)
  y la [página de descargas de MapBiomas Colombia](https://colombia.mapbiomas.org/descargas/mapas-de-las-colecciones/).
