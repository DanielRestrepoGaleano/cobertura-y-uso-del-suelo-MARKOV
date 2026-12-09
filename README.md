# TerrSet MARKOV / CA_MARKOV: prueba automática de datos

Este proyecto prueba los módulos originales `GEOTIFF`, `MARKOV` y
`CA_MARKOV` de TerrSet desde Python en Windows mediante la API COM. Python
prepara los insumos de prueba y coordina TerrSet; no reimplementa los módulos
de análisis.

El comando detecta las muestras locales de MapBiomas e IDEAM sin que tengas que
cambiar rutas o nombres dentro del script. Ejecuta cada fuente en una carpeta
separada y deja los resultados bajo `datos\processed`.

> **Prueba funcional, no resultado del artículo.** El flujo usa una ventana
> automática de 512 × 512 celdas, no un recorte de Tibú. El producto IDEAM
> disponible para 2018 es un mapa de cambio 2017–2018; el script deriva de él
> la cobertura final de 2018. Valida esta interpretación con la leyenda y los
> metadatos oficiales antes de usar resultados en el artículo.

## Requisitos

- Windows y TerrSet instalado con su servidor COM (`IDRISI32.IdrisiAPIServer`).
- Python disponible desde PowerShell o la terminal de VS Code.
- Los datos de prueba descritos en **Datos que detecta el script**.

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

Coloca los tres GeoTIFF en `datos\mapbiomas_col3` con estos nombres:

```text
INTEGRACION-COLOMBIA-COL3-2013.tif
INTEGRACION-COLOMBIA-COL3-2018.tif
INTEGRACION-COLOMBIA-COL3-2023.tif
```

El script comprueba que los tres compartan cuadrícula y selecciona una ventana
de prueba con datos válidos y más de una clase. Como CA_MARKOV exige clases
numeradas consecutivamente desde 1, remapea los códigos originales por cada
intervalo sin cambiar su significado. Cada carpeta de resultados incluye
`mapbiomas_class_mapping.csv` para relacionar los códigos recodificados con
los códigos originales.

### IDEAM-SMByC

Coloca los ZIP descargados del [Geoportal del IDEAM](https://bart.ideam.gov.co/cneideam/Capasgeo/)
sin extraerlos, en `datos\ideam_bosque_no_bosque`:

```text
Bosque_No_Bosque_2013.zip
Bosque_No_Bosque_2018.zip
Bosque_No_Bosque_2023.zip
```

El script lee los TIFF directamente desde los ZIP, sin descomprimir los
rásteres nacionales completos. Los productos de 2013 y 2023 son mapas de
cobertura con códigos 1 = bosque, 2 = no bosque y 3 = sin información. El
producto dentro del ZIP de 2018 se llama
`DCCB_SMBYC_CBBQ_V5_2017_2018.tif` y es un mapa de cambio 2017–2018. Para
obtener el estado final 2018 se usa esta codificación:

| Código IDEAM | Clase | Estado inicial | Estado final |
|---:|---|---|---|
| 1 | Bosque estable | Bosque | Bosque |
| 2 | Deforestación | Bosque | No bosque |
| 3 | Sin información | NoData | NoData |
| 4 | Regeneración | No bosque | Bosque |
| 5 | No bosque estable | No bosque | No bosque |

Para alinear las diferencias de cuadrícula IDEAM, 2013 y el producto de cambio
2017–2018 se reproyectan a la cuadrícula 2023 usando vecino más cercano. Solo
se guardan en `datos\processed` las ventanas pequeñas preparadas para TerrSet.
La interpretación del producto 2018 debe contrastarse con la documentación
oficial antes de análisis científico.

## Qué hace cada ejecución

El programa prueba los intervalos 2013–2018 y 2018–2023 por separado para cada
fuente. Para cada par de mapas:

1. Prepara los estados IDEAM en GeoTIFF pequeños cuando corresponde.
2. Importa los dos mapas al formato IDRISI `.rst` con `GEOTIFF`; si el GeoTIFF
   fue actualizado, vuelve a importar y reemplaza los archivos IDRISI obsoletos.
3. Ejecuta MARKOV usando el intervalo de 5 años.
4. Comprueba los archivos de áreas de transición y el grupo `.rgf` generado
   por MARKOV.
5. Ejecuta CA_MARKOV con ese grupo y verifica la creación del mapa proyectado.

Los parámetros de prueba `PROPORTIONAL_ERROR = 0.15`,
`BACKGROUND_OPTION = 3`, `CA_ITERATIONS = 10` y `CA_FILTER_TYPE = 1` están en
[`terrset_ca_markov.py`](terrset_ca_markov.py). No son una calibración para el
artículo. `CA_FILTER_TYPE = 1` usa el filtro estándar 5 × 5.

## Resultados y archivos locales

Cada análisis se guarda en una carpeta independiente:

```text
datos\processed\mapbiomas_2013_2018
datos\processed\mapbiomas_2018_2023
datos\processed\ideam_2013_2018
datos\processed\ideam_2018_2023
```

Allí quedan los GeoTIFF preparados, los `.rst` y `.rdc` importados, las salidas
de MARKOV y el mapa `proyeccion_*.rst` de CA_MARKOV. Los datos fuente y los
resultados generados están excluidos de Git. Se conserva el ZIP IDEAM original
y no es necesario extraerlo.

Al repetir una ejecución, TerrSet puede regenerar los resultados con los
mismos nombres. Copia aparte cualquier salida que quieras conservar.

## Para pasar de la prueba al artículo de Tibú

El diseño del estudio plantea calibrar 2013–2018 y validar contra 2023 sobre
Tibú. Los datos aquí preparados sirven para probar que TerrSet procesa ambas
fuentes, pero no son todavía insumos finales del artículo: recorta ambas
fuentes al límite de Tibú, valida la derivación de la cobertura IDEAM 2018 y
documenta la homologación de clases, proyección, resolución, extensión y
NoData antes de comparar resultados.

## Solución de problemas

### Falta `pywin32` o `rasterio`

Activa `.venv` e instala las dependencias:

```powershell
python -m pip install -r requirements.txt
```

### No se detectan los archivos

Verifica que los tres GeoTIFF MapBiomas estén directamente en
`datos\mapbiomas_col3` y los tres ZIP IDEAM en
`datos\ideam_bosque_no_bosque`, usando los nombres indicados arriba.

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
- `MacroParams\geotiff.imp`

## Referencias

- IDEAM, Sistema de Monitoreo de Bosques y Carbono: productos 2013, 2018 y
  2023 descargados desde el [catálogo BART IDEAM](https://bart.ideam.gov.co/cneideam/Capasgeo/).
- MapBiomas Colombia, Colección 3.0 (2013, 2018 y 2023), descargado desde la
  [carpeta pública de MapBiomas](https://drive.google.com/drive/folders/1J6FcSFzAAJLAIbFXWDA-Rq1GXCXM_M0F).
- Para productos y períodos oficiales disponibles, consulta el
  [Geoportal Ambiental Institucional del IDEAM](https://www.ideam.gov.co/geoportal-ambiental-institucional)
  y la [página de descargas de MapBiomas Colombia](https://colombia.mapbiomas.org/descargas/mapas-de-las-colecciones/).
