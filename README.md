# Automatizar TerrSet desde Python

TerrSet incluye una API de automatización COM para Windows. Este ejemplo llama
a los módulos originales `MARKOV` y `CA_MARKOV`; no vuelve a implementar sus
algoritmos.

## Preparación

1. Abre `terrset_ca_markov.py` y configura `PROJECT_DIR` y los nombres de los
   mapas/archivos para que coincidan con los de tu proyecto TerrSet.
2. Necesitas dos mapas de cobertura IDRISI (`.rst`) de fechas distintas y el
   grupo de aptitud requerido por CA-Markov (`.rgf`). Los mapas deben compartir
   clases y geometría (proyección, extensión y resolución).
3. En una terminal de VS Code instala `pywin32` en el intérprete Python que
   vayas a usar:

   ```powershell
   py -3.11 -m pip install pywin32
   ```

4. Ejecuta el script desde VS Code o desde la terminal:

   ```powershell
   py -3.11 terrset_ca_markov.py
   ```

El programa configura la carpeta de trabajo de TerrSet, ejecuta `MARKOV`,
comprueba el archivo `.txt` de áreas de transición y después ejecuta
`CA_MARKOV`. El mapa proyectado se guarda como `OUTPUT_MAP` en `PROJECT_DIR`.

## Parámetros que debes revisar

- `MARKOV` recibe, en este orden: mapa inicial, mapa final, prefijo de salida,
  opción de fondo, error proporcional, períodos entre mapas y períodos de
  proyección. `BACKGROUND_OPTION = 3` selecciona frecuencias relativas.
- `CA_MARKOV` recibe: mapa base, archivo de áreas de transición `.txt`, grupo
  de aptitud `.rgf`, mapa de salida, iteraciones y filtro. `CA_FILTER_TYPE = 1`
  selecciona el filtro estándar 5×5; `2` usa un filtro definido por el usuario.
- Si el archivo de áreas que genera MARKOV no se llama
  `transicion_2030.txt`, cambia `TRANSITION_AREAS_FILE` al nombre que aparezca
  en la carpeta de trabajo.
- `PROPORTIONAL_ERROR` representa el error proporcional del mapa clasificado;
  `0.15` supone 15 % de error (aprox. 85 % de exactitud), no es la cantidad de
  períodos. Ajústalo con la evaluación de exactitud y usa las fechas reales.

La instalación de TerrSet trae su documentación de API y un ejemplo Python en
`Documentation\idrisi32_api.pdf` y `Documentation\Python_API_Example.zip`.
También contiene las definiciones de parámetros de los módulos en
`MacroParams\markov.imp` y `MacroParams\ca_markov.imp`.
El ZIP trae rásteres de muestra para su propio ejemplo, pero no un par de mapas
de cobertura de dos fechas ni el grupo de aptitud necesario para este análisis.

El equipo tiene TerrSet 20.06 y registra `IDRISI32.IdrisiAPIServer`. En
`D:\SHP_MGN2021_COLOMBIA` encontré shapefiles de cartografía censal, no mapas
ráster de cobertura de dos fechas ni un grupo `.rgf`; esos vectores no bastan
por sí solos para correr esta cadena de Markov.
