# Functional Bandana — RDR2 PS4

Port experimental del mod **Functional Bandana 1.2** para **Red Dead Redemption 2 PS4**, limitado a **CUSA03041 / 01.32**, con GoldHEN Plugin Loader.

## Revisión técnica

- EBOOT objetivo: SHA-256 `4da1b0b9e1539bb2b042c0cd4bb7bd077899e7cd93ac1489e2fb85def049dc97`.
- Ocho firmas de handlers nativos verificadas contra ese EBOOT.
- Dos destinos RIP-relative de los hooks de recompensa comprobados.
- 11 pruebas host y sus ejecuciones ASan/UBSan superadas en la auditoría local.
- Objeto FreeBSD x86-64 compilado con avisos estrictos y análisis estático Clang sin diagnósticos.
- El workflow reconstruye el bundle y aplica el parche versionado `patches/audit27-main.patch` antes de compilar; no modifica el código de forma improvisada durante la compilación.

## Funciones

- Detección de 55 nombres de componentes/modelos de máscara extraídos del ASI original.
- Control del indicador de ped 467, conservando el estado previo mientras se lleva máscara.
- `_REPORT_CRIME`: bounty del delito a cero y sospechoso conocido a falso para el jugador 0.
- `ADD_BOUNTY`: bloquea aumentos positivos.
- `SET_BOUNTY`: impide aumentos y permite reducciones.
- Verificación de Title ID, versión y firmas de código antes de instalar hooks.
- Reubicación de operandos RIP-relative en los trampolines.

## Límites conocidos

- La ruta independiente `PURSUIT::SET_PLAYER_PRICE_ON_A_HEAD` no está identificada; no se garantiza bloquear todos los mecanismos de recompensa de la ley.
- El indicador 467 (`PCF_DisableHonorModifiers`) podría bloquear también ganancias de honor, no solo pérdidas.
- Los globales de honor/identidad derivados del ASI de PC no se escriben en PS4 sin los scripts compilados de PS4 que demuestren que esos índices son equivalentes.
- Reconocimiento probabilístico, cooldown por localidad y desactivación durante misiones no están portados; aparecen desactivados en el INI original.
- No descargar ni reemplazar el plugin con RDR2 abierto: el SDK no proporciona sincronización para esperar a que terminen las llamadas que ya están dentro de los hooks.

## Instalación

1. Descarga el artefacto `functional-bandana-prx` de GitHub Actions.
2. Copia `functional_bandana.prx` a `/data/GoldHEN/plugins/`.
3. Añade a `/data/GoldHEN/plugins.ini`:

```ini
[CUSA03041]
/data/GoldHEN/plugins/functional_bandana.prx=true
```

4. Activa Plugin Loader en GoldHEN y arranca RDR2 01.32.

La compilación del PRX no sustituye la prueba final en consola.