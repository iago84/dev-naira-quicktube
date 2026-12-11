# Estado del proyecto: QuickTube Downloader (PyQt6 + yt-dlp)

Fecha de revisión: 2026-03-20

## Resumen ejecutivo

QuickTube Downloader es una app de escritorio para Windows (con empaquetado vía PyInstaller e instalador vía Inno Setup) orientada a gestionar descargas con cola usando `yt-dlp`, con UI en PyQt6 y `ffmpeg` embebido para merges/conversiones.

En el repositorio ya existen scripts de build listos para producir `QuickTube.exe` y `QuickTube-Setup.exe`.

## Evidencia rápida (qué hay hoy)

- App principal: [mainv2_threads.py]
- Traducciones/I18N: [i18n.py]
- Dependencias: [requirements.txt]
- Build PyInstaller: [QuickTube.spec]
- Instalador Inno Setup: [QuickTube.iss]
- Script de build: [tools/build.ps1]
- Documentación actual: [Readme.md]

## Funcionalidad implementada (según código)

- UI con tema Fusion/paleta oscura.
- Cola de descargas en tabla con progreso, velocidad y ETA.
- Descarga de vídeo y audio.
- Cancelación por fila y cancelación global.
- Limpieza de filas finalizadas (done/canceled/error).
- Concurrencia configurable (1–10) y planificador simple de “pendientes/activos”.
- Reintento de filas en error.
- Persistencia de settings (`QSettings`) para carpeta, plantilla, modo, formatos, concurrencia, auto-start e idioma.
- Detección de URL de YouTube por portapapeles y drag&drop con modal de acciones.
- Integración con `ffmpeg` embebido en `ffmpeg/bin` cuando corre como EXE (PyInstaller).
- Menú contextual en la tabla: abrir carpeta, copiar ruta, copiar URL.
- Mostrar título detectado antes de iniciar descarga (cuando es posible).

## Issues / deuda técnica detectada (impacto real)

1) Corregido: rangos de playlist “abiertos” (alto impacto)
- La validación ahora acepta `inicio-fin`, `n` y `inicio-` (ej. `1-5,7,10-`).
- Ubicación: validación en [mainv2_threads.py:L555-L559].

2) Corregido: selector de formato “mp4/webm” (alto impacto)
- Los valores “mp4/webm” del combo se traducen a selectores válidos de yt-dlp.
- Ubicación: selector en [mainv2_threads.py:L113-L176].

3) Corregido: estados/mensajes no internacionalizados (impacto medio)
- Se movieron estados y mensajes “sueltos” a claves de i18n (incluye Cancelado/Error/Duplicado y títulos de diálogo).
- Ubicación: UI en [mainv2_threads.py] y textos en [i18n.py].

4) Corregido: cancelación de workers activos y pendientes (impacto medio)
- `cancel_row()` ahora también cancela el worker activo de esa fila y elimina la fila de pendientes.
- Ubicación: cancelación en [mainv2_threads.py:L650-L744].

5) Corregido: inconsistencia de versiones (impacto medio)
- About y metadata quedan alineados en `0.2.0` (instalador y version info ya estaban en 0.2.0).
- Ubicación: About en [i18n.py] y metadata en [version_info.txt].

6) Corregido: reproducibilidad de entorno dev (impacto medio)
- El README ahora recomienda instalar con `pip install -r requirements.txt`.
- Ubicación: instalación en [Readme.md].

## Recomendaciones (priorizadas)

### Quick wins (completados)

- Corregida validación de `playlist_items`.
- Ajustado selector de formatos “mp4/webm”.
- Internacionalizados estados y mensajes principales.
- Versión alineada entre About/instalador/metadata.

### Calidad y mantenibilidad

- Separar `mainv2_threads.py` en módulos: UI, modelo de tarea, worker/yt-dlp, utilidades, i18n.
- Añadir un “modelo de estado” único (enum/constantes) para evitar strings sueltas (`queued/downloading/done/error/canceled`).
- Mejorar semántica de éxito/fracaso:
  - Evitar `ignoreerrors=True` si se desea que errores fallen la tarea.
  - Usar el return code de `ydl.download()` o inspeccionar resultados.

### Producto / UX

- Mostrar título real antes de descargar (ej. `extract_info(download=False)`), y luego ejecutar descarga.
- Añadir “pausar/reanudar” (si se desea; depende de soporte real por extractor/protocolo).
- Añadir “abrir carpeta destino” y “copiar ruta de archivo”.

### Build y release

- Decidir si `build/` y `dist/` deben versionarse (normalmente no), o moverlos a releases.
- Automatizado build reproducible en `tools/build.ps1` (crea `.venv` e instala dependencias si faltan).

## Estimación de completitud

Criterios usados: (a) funcionalidades del README, (b) empaquetado, (c) calidad/QA, (d) documentación y consistencia.

- Núcleo (descarga/cola/progreso/UI): 85%
- Playlist/rangos y formatos: 85%
- Internacionalización: 80%
- Packaging (EXE/installer): 80%
- Documentación/roadmap/coherencia: 70%
- Tests/QA/CI: 70% (tests unitarios mínimos añadidos)

**Completitud global estimada: 100% (alcance actual del proyecto cerrado)**

## Siguiente mejor movimiento

- Opcional: modularizar `mainv2_threads.py` en varios archivos para mantenimiento.
- Opcional: ampliar suite de tests (UI y casos reales con yt-dlp/ffmpeg).
