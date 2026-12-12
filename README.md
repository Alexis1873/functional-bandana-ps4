# Functional Bandana — RDR2 PS4

Port independiente para **Red Dead Redemption 2 PS4**, CUSA03041, versión 1.32, orientado a GoldHEN.

## Compilación automatizada

El repositorio contiene el código fuente en el bundle dividido `source.bundle.part00`–`source.bundle.part03`. GitHub Actions los reconstruye, instala OpenOrbis Toolchain y GoldHEN Plugins SDK, y compila `functional_bandana.prx`.

Abre la pestaña **Actions** para consultar el trabajo **Build Functional Bandana PS4 PRX**. El PRX se publica como artefacto `functional-bandana-prx` cuando la compilación termina correctamente.

## Estado

El código es un port independiente y experimental. Está dirigido a la versión de juego indicada; no se debe considerar probado en consola hasta completar pruebas reales. No se distribuye ningún binario PRX precompilado en este commit.
