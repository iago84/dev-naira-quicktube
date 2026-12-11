# 🎬 QuickTube Downloader — Gestor de Descargas YouTube con PyQt6 + yt-dlp

Una aplicación de escritorio con interfaz moderna para descargar videos y audios de YouTube y otras plataformas soportadas por yt-dlp.

---

## ✨ Características

- UI atractiva (tema Fusion con paleta personalizada, modo oscuro).
- Cola de descargas con progreso y estados por tarea.
- Modos: vídeo (`best`, `bestvideo+bestaudio`, `mp4`, `webm`) y audio (`mp3`, `m4a`, `opus`, `wav`).
- Playlists completas o por rangos (ej. `1-5,7,10-`).
- Plantilla de salida configurable (ej. `%(playlist_index)s - %(title)s.%(ext)s`).
- Directorio de destino persistente mediante `QSettings`.
- Cancelación por elemento y limpieza de completados.
- Aviso si no se detecta `ffmpeg` en `PATH`.

---

## 🖼️ Capturas (placeholder)

> Añade aquí capturas de pantalla para mostrar el flujo: formulario de nueva tarea, cola, progreso y acciones.

---

## 🚀 Instalación

Requisitos:
- Python 3.9+
- [yt-dlp](https://github.com/yt-dlp/yt-dlp)
- [PyQt6](https://pypi.org/project/PyQt6/)
- (Opcional) [ffmpeg](https://ffmpeg.org/) en el `PATH` para unir audio+video y conversiones.

Instala dependencias:

```bash
pip install -r requirements.txt
```

---

## ▶️ Uso

```bash
python mainv2_threads.py
```

- Pega la URL del vídeo o playlist.
- Elige modo (vídeo/audio) y formato.
- Marca "Descargar como playlist" si aplica y opcionalmente define rangos (`1-5,7,10-`).
- Ajusta la plantilla de salida y carpeta de destino.
- Añade a la cola y pulsa "Iniciar cola".

Notas:
- Para `bestvideo+bestaudio` se recomienda tener `ffmpeg` en `PATH` (Windows: añade `C\\ffmpeg\\bin` al PATH; Linux: `sudo apt install ffmpeg`).
- Los rangos de playlist soportan `inicio-fin`, `n` y `inicio-`, separados por comas (ej. `1-5,7,10-`).

---

## 🧱 Build (EXE e instalador)

Requisitos recomendados:
- Python 3.9+ en `.venv` del proyecto
- PyInstaller instalado en esa venv

Compilar EXE manualmente:

```powershell
.# Desde la carpeta del proyecto
.\.venv\Scripts\python.exe -m PyInstaller QuickTube.spec
```

Resultado: `dist\QuickTube\QuickTube.exe` (portable, sin necesidad de Python en el equipo destino).

Script automático recomendado:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\build.ps1
```

- Compila el EXE con PyInstaller.
- Si detecta Inno Setup (ISCC.exe), genera `dist\QuickTube-Setup.exe`.
- Si no tienes Inno Setup, instálalo desde https://jrsoftware.org/isinfo.php o ejecuta solo el EXE con:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\build.ps1 -SkipInstaller
```

Sugerencia: al instalar Inno Setup, marca “Add to PATH” para poder usar `ISCC.exe` desde cualquier consola.

---

## ☕ Apóyame / Donaciones

¿Te ha sido útil? ¡Invítame a un café o haz una donación!

- Buy Me a Coffee:
  
  [![Invítame a un café](https://img.buymeacoffee.com/button-api/?text=Inv%C3%ADtame%20a%20un%20caf%C3%A9&emoji=%E2%98%95%EF%B8%8F&slug=TU_USUARIO&button_colour=FFDD00&font_colour=000000&outline_colour=000000&coffee_colour=ffffff)](https://buymeacoffee.com/TU_USUARIO)

- Ko-fi:
  
  [![Ko-fi](https://storage.ko-fi.com/cdn/kofi5.png)](https://ko-fi.com/TU_USUARIO)

> Reemplaza `TU_USUARIO` por tus usuarios reales en las plataformas.

---

## 🧭 Roadmap breve

- Hecho: descargas concurrentes configurables.
- Hecho: reintentar tareas fallidas.
- Hecho: arrastrar y soltar URLs + detección por portapapeles.
- Hecho: menú contextual en la tabla (abrir carpeta, copiar ruta, copiar URL).

---

## ⚖️ Nota legal

QuickTube Downloader usa `yt-dlp` y está destinado a descargas de contenido donde tengas derechos o permisos. Respeta los términos de uso de las plataformas y las leyes de tu país.

---

## 📄 Licencia

Este proyecto se distribuye bajo la licencia MIT. Consulta el archivo `LICENSE` para los términos completos.
