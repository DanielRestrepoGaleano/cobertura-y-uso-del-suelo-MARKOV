# TerrSet MARKOV y CA_MARKOV desde Python

Este repositorio es un punto de partida para ejecutar los módulos originales
`GEOTIFF`, `MARKOV` y `CA_MARKOV` de TerrSet desde Python en Windows. Python
controla TerrSet mediante su API COM; no vuelve a implementar los algoritmos.

El ejemplo utiliza mapas categóricos de MapBiomas Colombia 2010 y 2020. Importa
los GeoTIFF a formato IDRISI cuando hace falta, ejecuta MARKOV y usa sus
archivos generados para ejecutar CA_MARKOV.

> **Alcance del ejemplo:** el grupo `.rgf` generado por MARKOV permite ejecutar
> CA_MARKOV en este flujo, pero no equivale a superficies de aptitud espacial
> calculadas con variables explicativas. Para un modelo con factores como
> distancia a vías, pendiente o restricciones, prepara superficies de potencial
> de transición con Land Change Modeler y configura `SUITABILITY_GROUP`.

## Requisitos

- Windows.
- TerrSet instalado y su servidor COM disponible (`IDRISI32.IdrisiAPIServer`).
- Python disponible desde la terminal de VS Code.
- `pywin32` instalado en el mismo entorno de Python que ejecutará el script.
- Los dos GeoTIFF de ejemplo en `datos\mapbiomas_col3`.

## Preparar el entorno

Abre la carpeta del repositorio en VS Code. En la terminal PowerShell, crea y
activa un entorno virtual si todavía no tienes uno:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Instala `pywin32` en el intérprete activo:

```powershell
python -m pip install pywin32
```

Si `.venv` ya existe, actívalo y ejecuta el comando anterior con ese entorno.
Comprueba que VS Code también tenga seleccionado ese intérprete. En un entorno
virtual se usa `python -m pip`; no agregues `-3.11` después de `python`.

TerrSet debe estar instalado en el mismo equipo y el registro COM debe estar
disponible. No es necesario instalar paquetes GIS de Python para este ejemplo:
la conversión y los análisis se ejecutan con módulos de TerrSet.

## Datos de ejemplo

Los GeoTIFF corresponden a mapas de cobertura y uso del suelo de MapBiomas
Colombia, Colección 3, años 2010 y 2020. Se descargaron de la
[carpeta pública de MapBiomas](https://drive.google.com/drive/folders/1J6FcSFzAAJLAIbFXWDA-Rq1GXCXM_M0F)
y se recortaron al tile `L15-0607E-1036N`.

Archivos requeridos:

- `datos\mapbiomas_col3\mapbiomas_col3_2010_L15-0607E-1036N.tif`
- `datos\mapbiomas_col3\mapbiomas_col3_2020_L15-0607E-1036N.tif`

Los dos recortes tienen una banda, 652 × 652 celdas, la misma extensión y
resolución nativa aproximada de 30 m, en EPSG:4326. Se utiliza un tile contiguo
para conservar una cuadrícula común entre fechas. Para un análisis propio,
utiliza mapas de la misma colección y verifica que sus categorías, proyección,
resolución, extensión y alineación de celdas sean compatibles.

El archivo `.gitignore` excluye únicamente `datos/mapbiomas_col3/`, donde están
los GeoTIFF y resultados generados. El archivo `datos/.gitkeep` conserva la
carpeta `datos/` en Git sin incluir esos archivos pesados.

## Ejecutar

Desde la raíz del repositorio y con el entorno virtual activo:

```powershell
python terrset_ca_markov.py
```

El script realiza estos pasos:

1. Comprueba que exista la carpeta de trabajo y que cada mapa de entrada esté
   disponible como `.rst` o como `.tif`.
2. Activa la API COM de TerrSet y configura la carpeta de trabajo.
3. Si falta un `.rst`, importa el `.tif` correspondiente mediante `GEOTIFF`.
   Si el `.rst` ya existe, lo utiliza y no vuelve a importar el GeoTIFF.
4. Ejecuta MARKOV y comprueba la existencia de sus archivos de salida.
5. Si `RUN_CA_MARKOV` es `True`, ejecuta CA_MARKOV y comprueba el mapa final.

La ejecución de referencia produjo
`datos\mapbiomas_col3\proyeccion_2030.rst`.

## Variables configurables

Todas las variables de configuración están al inicio de
[`terrset_ca_markov.py`](terrset_ca_markov.py). Los nombres de archivos se
interpretan relativos a `PROJECT_DIR`.

### Carpeta y mapas de entrada

| Variable | Valor predeterminado | Significado |
|---|---|---|
| `PROJECT_DIR` | `datos\mapbiomas_col3` junto al script | Carpeta de trabajo de TerrSet. Las entradas y salidas se buscan o crean aquí. Cámbiala si organizas los datos en otra carpeta. |
| `MAP_T1` | `mapbiomas_col3_2010_L15-0607E-1036N.rst` | Mapa IDRISI de la fecha inicial. |
| `MAP_T2` | `mapbiomas_col3_2020_L15-0607E-1036N.rst` | Mapa IDRISI de la fecha final y mapa base de CA_MARKOV. |
| `MAP_T1_TIF` | `mapbiomas_col3_2010_L15-0607E-1036N.tif` | GeoTIFF usado para crear `MAP_T1` mediante GEOTIFF cuando falta el `.rst`. |
| `MAP_T2_TIF` | `mapbiomas_col3_2020_L15-0607E-1036N.tif` | GeoTIFF usado para crear `MAP_T2` mediante GEOTIFF cuando falta el `.rst`. |

Si cambias los nombres, actualiza cada pareja `.rst`/`.tif` para que represente
la misma fecha y zona. Si reemplazas un GeoTIFF pero conservas su `.rst`, el
script seguirá usando el `.rst` existente.

### Parámetros de MARKOV

| Variable | Valor predeterminado | Significado |
|---|---|---|
| `MARKOV_PREFIX` | `transicion_2030` | Prefijo que MARKOV asigna a sus salidas. También determina los nombres esperados del archivo de áreas y del grupo `.rgf`. |
| `TRANSITION_AREAS_FILE` | `transicion_2030transition_areas.txt` | Archivo de áreas de transición que MARKOV genera y CA_MARKOV consume. El nombre real concatena el prefijo y `transition_areas.txt`, sin guion bajo adicional. |
| `MARKOV_PROBABILITY_GROUP` | `transicion_2030.rgf` | Grupo `.rgf` generado por MARKOV con mapas de probabilidad condicional por clase. |
| `PERIODS_BETWEEN_MAPS` | `10` | Número de períodos entre T1 y T2, en la unidad temporal elegida para el análisis. Para 2010 y 2020, diez corresponde a años. |
| `PROJECTED_PERIODS` | `10` | Horizonte proyectado expresado en las mismas unidades. Con T2=2020 y diez años, el horizonte corresponde a 2030. |
| `PROPORTIONAL_ERROR` | `0.15` | Error proporcional asumido por MARKOV para los mapas clasificados; `0.15` representa 15 %. No es un valor de exactitud medido automáticamente: ajústalo usando una evaluación de exactitud apropiada. |
| `BACKGROUND_OPTION` | `3` | Opción de fondo de MARKOV. En esta configuración, `3` selecciona frecuencias relativas. Confirma la opción apropiada en la ayuda de MARKOV para otros análisis. |

Los años implícitos en los nombres del prefijo y el mapa de salida no ajustan
por sí mismos el horizonte. Configura `PERIODS_BETWEEN_MAPS` y
`PROJECTED_PERIODS` para que correspondan a los intervalos reales entre mapas
y al período que quieres proyectar.

### Parámetros de CA_MARKOV

| Variable | Valor predeterminado | Significado |
|---|---|---|
| `RUN_CA_MARKOV` | `True` | `True` ejecuta MARKOV y después CA_MARKOV; `False` termina tras MARKOV. |
| `SUITABILITY_GROUP` | `transicion_2030.rgf` | Grupo `.rgf` que se entrega como grupo de aptitud de CA_MARKOV. De forma predeterminada usa el grupo de probabilidad generado por MARKOV. Puedes cambiarlo por un grupo de aptitudes válido, por ejemplo, preparado con Land Change Modeler. |
| `OUTPUT_MAP` | `proyeccion_2030.rst` | Nombre del mapa categórico de salida de CA_MARKOV. |
| `CA_ITERATIONS` | `10` | Número de iteraciones de CA_MARKOV usado en este ejemplo. Ajústalo de acuerdo con el objetivo y la configuración del análisis. |
| `CA_FILTER_TYPE` | `1` | Tipo de filtro espacial. `1` selecciona el filtro estándar 5 × 5; `2` corresponde a un filtro definido por el usuario, que requiere la configuración apropiada en TerrSet. |

Si configuras `SUITABILITY_GROUP` con un archivo distinto de
`MARKOV_PROBABILITY_GROUP`, ese `.rgf` debe existir dentro de `PROJECT_DIR`
antes de ejecutar el script.

## Archivos generados

TerrSet escribe las salidas en `PROJECT_DIR`. Con los valores predeterminados,
se esperan, entre otros:

- `mapbiomas_col3_2010_L15-0607E-1036N.rst` y su archivo de documentación `.rdc`.
- `mapbiomas_col3_2020_L15-0607E-1036N.rst` y su archivo de documentación `.rdc`.
- `transicion_2030transition_areas.txt`: áreas de transición de MARKOV.
- `transicion_2030transition_probabilities.txt`: probabilidades de transición.
- `transicion_2030.rgf`: grupo de probabilidades por clase generado por MARKOV.
- `transicion_2030class_*.rst`: mapas intermedios generados por MARKOV.
- `proyeccion_2030.rst` y su archivo de documentación `.RDC`: salida de CA_MARKOV.

Al volver a ejecutar el script, TerrSet puede regenerar archivos con esos
mismos nombres. Revisa y conserva aparte cualquier resultado que quieras
comparar antes de iniciar una nueva ejecución.

## Interpretación y límites

- MARKOV necesita mapas categóricos comparables de al menos dos fechas. No uses
  imágenes RGB sin clasificar como si fueran mapas de cobertura.
- Una proyección requiere justificar las fechas, intervalos, categorías,
  exactitud de clasificación y parámetros temporales; los valores de ejemplo
  no son una calibración universal.
- El grupo `.rgf` que MARKOV genera y que este ejemplo entrega a CA_MARKOV
  permite ejecutar el flujo, pero no representa aptitudes derivadas de
  variables explicativas ni evidencia por sí solo que el modelo sea adecuado.
- Para un análisis espacial explicativo, prepara las superficies de
  potencial/aptitud de transición correspondientes y revisa las definiciones
  de parámetros de cada módulo en la instalación de TerrSet.
- Inspecciona la salida en TerrSet y valida las clases, el patrón espacial y
  las cantidades proyectadas antes de usarla como resultado de investigación
  o para tomar decisiones.

## Solución de problemas

### No se encuentra la carpeta o un mapa de entrada

Comprueba que `datos\mapbiomas_col3` exista y contenga los dos GeoTIFF con los
nombres indicados, o que las versiones `.rst` ya importadas estén allí. Si
cambiaste la ubicación de los datos, actualiza `PROJECT_DIR`.

### Falta `pywin32`

Activa el entorno virtual seleccionado en VS Code e instala el paquete allí:

```powershell
python -m pip install pywin32
```

### Error de activación COM `0x80080005`

Windows no pudo iniciar o conectar con el servidor COM de TerrSet. Confirma
que TerrSet esté instalado y que `IDRISI32.IdrisiAPIServer` esté registrado.
Como primera prueba, cierra TerrSet completamente y ejecuta el script desde la
misma cuenta de Windows y con el mismo nivel de permisos. Si persiste, usa
**Repair** en el instalador de TerrSet o consulta el soporte de Clark Labs.
Evita editar el Registro o ejecutar `regsvr32` con archivos al azar.

### MARKOV o CA_MARKOV no produce el archivo esperado

Lee el mensaje de error de TerrSet y revisa `Idrisi32.log` en la carpeta de
trabajo. Comprueba los nombres de entrada, que los mapas sean compatibles y que
`TRANSITION_AREAS_FILE` y `SUITABILITY_GROUP` coincidan con archivos existentes.
La documentación instalada de la API y de los parámetros de módulos puede
ayudar a confirmar las opciones aceptadas:

- `Documentation\idrisi32_api.pdf`
- `Documentation\Python_API_Example.zip`
- `MacroParams\markov.imp`
- `MacroParams\ca_markov.imp`
- `MacroParams\geotiff.imp`

## Referencias de datos

MapBiomas Colombia, Cobertura y Uso del Suelo, Colección 3.0 (2010 y 2020).
Consulta la [página de descargas de MapBiomas Colombia](https://colombia.mapbiomas.org/descargas/mapas-de-las-colecciones/)
para información y colecciones disponibles. Para comparar años, usa mapas de
la misma colección.
