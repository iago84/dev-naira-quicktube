@echo off
REM Añade ffmpeg\bin al PATH del usuario de forma permanente
setlocal
set "FFMPEG_BIN=%~dp0ffmpeg\bin"
if not exist "%FFMPEG_BIN%\ffmpeg.exe" (
  echo No se encontró ffmpeg.exe en %FFMPEG_BIN%
  echo Asegurate de que la carpeta ffmpeg\bin existe junto a este bat.
  exit /b 1
)
REM Mostrar ruta a añadir
echo Se añadirá al PATH del usuario: %FFMPEG_BIN%
REM Usar setx para persistir en el perfil del usuario
for /f "usebackq tokens=*" %%A in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','User')"`) do set "USER_PATH=%%~A"
set "NEW_PATH=%USER_PATH%;%FFMPEG_BIN%"
REM Evitar duplicados simples
set "NEW_PATH=%NEW_PATH:;;=;%"
REM Aplicar
setx Path "%NEW_PATH%" >nul
if %ERRORLEVEL% NEQ 0 (
  echo Error al ejecutar setx. Intenta ejecutar como usuario con permisos.
  exit /b 1
) else (
  echo PATH del usuario actualizado. Cierra y vuelve a abrir la terminal para que surta efecto.
)
endlocal
exit /b 0