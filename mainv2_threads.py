#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PyQt6 Download Manager for YouTube using yt-dlp
------------------------------------------------
- Atractivo UI (tema Fusion con paleta personalizada)
- Cola de descargas con progreso por elemento
- Soporta: vídeo (best/bestvideo+bestaudio) y solo audio (mp3, m4a, opus, wav)
- Playlists completas o rangos (ej. 1-5,7,10-)
- Plantilla de salida configurable
- Directorio de destino configurable y persistente
- Hooks de progreso de yt-dlp + señales Qt
- Cancelación de tareas (por elemento)

Requisitos:
  pip install pyqt6 yt-dlp

Ejecución:
  python main.py

Nota: Para combinar audio+vídeo y conversiones, se recomienda tener ffmpeg en PATH.
"""
from __future__ import annotations

import sys
import os
import re
import logging
import tempfile
import json
import time
import uuid
import hashlib
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List

from PyQt6.QtCore import (
    Qt, QThread, pyqtSignal, QObject, QSettings, QSize, QUrl, QTimer, QDateTime
)
from PyQt6.QtGui import QIcon, QAction, QDesktopServices
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QFileDialog, QComboBox, QCheckBox, QTableWidget,
    QTableWidgetItem, QProgressBar, QMessageBox, QGroupBox, QFormLayout,
    QSplitter, QSizePolicy, QSpinBox, QMenu, QDateTimeEdit, QDockWidget,
    QPlainTextEdit, QStyle, QHeaderView, QSystemTrayIcon, QFrame, QScrollArea
)
from i18n import I18N

_LOG_PATH = os.path.join(tempfile.gettempdir(), "QuickTube.log")
_DEBUG = (
    os.environ.get("QUICKTUBE_DEBUG", "").strip().lower() in ("1", "true", "yes", "on")
    or os.environ.get("NAIRADL_DEBUG", "").strip().lower() in ("1", "true", "yes", "on")
)

def _bundle_bases():
    bases = []
    for b in (getattr(sys, "_MEIPASS", None), os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else None, os.path.dirname(__file__)):
        if b and b not in bases:
            bases.append(b)
            ib = os.path.join(b, "_internal")
            if os.path.isdir(ib) and ib not in bases:
                bases.append(ib)
    return bases


# Asegura que ffmpeg\bin esté en PATH cuando se ejecuta como exe (PyInstaller)
def _ensure_ffmpeg_on_path():
    try:
        for base_dir in _bundle_bases():
            ffmpeg_bin = os.path.join(base_dir, "ffmpeg", "bin")
            if os.path.isdir(ffmpeg_bin):
                os.environ["PATH"] = ffmpeg_bin + os.pathsep + os.environ.get("PATH", "")
                return
    except Exception:
        pass

_ensure_ffmpeg_on_path()

# --- yt-dlp import ---
try:
    import yt_dlp
except Exception as e:  # pragma: no cover
    yt_dlp = None

_YTDLP_MISSING = "__YTDLP_MISSING__"
_CANCELLED = "__CANCELLED__"
_YT_403 = "__YT_403__"
_FFMPEG_REQUIRED = "__FFMPEG_REQUIRED__"
_PAUSED = "__PAUSED__"
_TIMEOUT = "__TIMEOUT__"

_STATE_ROLE = Qt.ItemDataRole.UserRole + 1

_DEFAULT_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"


def _setup_logging():
    root = logging.getLogger()
    if root.handlers:
        return
    level = logging.DEBUG if _DEBUG else logging.INFO
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root.setLevel(level)

    fh = logging.FileHandler(_LOG_PATH, encoding="utf-8")
    fh.setLevel(level)
    fh.setFormatter(fmt)
    root.addHandler(fh)

    if _DEBUG:
        ch = logging.StreamHandler(sys.stdout)
        ch.setLevel(level)
        ch.setFormatter(fmt)
        root.addHandler(ch)


class _YTDLPLogger:
    def debug(self, msg):
        logging.getLogger("yt-dlp").debug(str(msg))

    def warning(self, msg):
        logging.getLogger("yt-dlp").warning(str(msg))

    def error(self, msg):
        logging.getLogger("yt-dlp").error(str(msg))

# -----------------------------
# Models & Utilities
# -----------------------------

@dataclass
class DownloadTask:
    task_id: str
    url: str
    mode: str  # 'video' | 'audio'
    video_format: str = "best"  # 'best' or 'bestvideo+bestaudio' or specific format code
    audio_format: str = "mp3"    # 'mp3'|'wav'|'flac'|'aac'|'ogg'
    audio_bitrate_kbps: int = 192
    audio_sample_rate_hz: int = 44100
    audio_channels: int = 2
    playlist: bool = False
    playlist_items: str = ""  # e.g. "1-5,7,10-"
    output_tmpl: str = "%(title)s.%(ext)s"
    outdir: str = os.path.expanduser("~")
    priority: int = 0
    scheduled_at: float = 0.0
    rate_limit_kbps: int = 0
    row: int = -1
    canceled: bool = False
    paused: bool = False
    last_file: str = ""
    checksum_algo: str = "sha256"
    checksum_value: str = ""
    created_at: float = field(default_factory=lambda: time.time())
    updated_at: float = field(default_factory=lambda: time.time())


def human_bytes(n: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    i = 0
    while n >= 1024 and i < len(units)-1:
        n /= 1024.0
        i += 1
    return f"{n:.1f} {units[i]}"


def has_ffmpeg() -> bool:
    return ffmpeg_location() is not None


def ffmpeg_location() -> Optional[str]:
    try:
        for base_dir in _bundle_bases():
            cand = os.path.join(base_dir, "ffmpeg", "bin", "ffmpeg.exe")
            if os.path.exists(cand):
                return os.path.dirname(cand)
    except Exception:
        pass
    try:
        from shutil import which
        exe = which("ffmpeg")
        if exe:
            return os.path.dirname(exe)
    except Exception:
        pass
    return None


def is_valid_playlist_items(items: str) -> bool:
    return bool(re.match(r"^\s*\d+(?:-\d*)?(?:\s*,\s*\d+(?:-\d*)?)*\s*$", items))


def build_video_format_selector(video_format: str) -> str:
    vf = (video_format or "best").strip()
    if vf == "mp4":
        return "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best"
    if vf == "webm":
        return "bestvideo[ext=webm]+bestaudio[ext=webm]/bestvideo+bestaudio/best[ext=webm]/best"
    return vf


def is_youtube_mix_url(url: str) -> bool:
    try:
        return bool(re.search(r"[?&]list=RD", url))
    except Exception:
        return False


def compute_checksum(path: str, algo: str = "sha256") -> str:
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# -----------------------------
# Worker
# -----------------------------

class YTDLPWorker(QThread):
    progress = pyqtSignal(int, float, float, str)  # row, percent, speed(B/s), eta_str
    started_task = pyqtSignal(int, str)  # row, title/url
    finished_task = pyqtSignal(int, bool, str)  # row, success, message

    def __init__(self, task: DownloadTask, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.task = task
        self._abort = False
        self._pause = False
        self._last_progress_ts = time.time()

    def cancel(self):
        self._abort = True

    def pause(self):
        self._pause = True

    # yt-dlp progress hook
    def _hook(self, d: Dict[str, Any]):
        if self._abort or self.task.canceled:
            raise yt_dlp.utils.DownloadError("Cancelled by user")
        if self._pause or self.task.paused:
            raise yt_dlp.utils.DownloadError("Paused by user")

        if d.get('status') == 'downloading':
            self._last_progress_ts = time.time()
            p = d.get('_percent_str', '0.0%').strip().replace('%', '')
            try:
                percent = float(p)
            except Exception:
                percent = 0.0
            speed = d.get('speed') or 0.0
            eta = d.get('eta')
            if eta is None:
                eta_str = "--"
            else:
                # simple mm:ss
                m, s = divmod(int(eta), 60)
                h, m = divmod(m, 60)
                eta_str = f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
            self.progress.emit(self.task.row, percent, float(speed), eta_str)
        elif d.get('status') == 'finished':
            fn = d.get("filename")
            if isinstance(fn, str) and fn:
                self.task.last_file = fn
            self.progress.emit(self.task.row, 100.0, 0.0, "0:00")

    def _pp_hook(self, d: Dict[str, Any]):
        try:
            self._last_progress_ts = time.time()
            fp = d.get("filepath") or d.get("filename")
            if isinstance(fp, str) and fp:
                self.task.last_file = fp
        except Exception:
            pass

    def run(self):
        if yt_dlp is None:
            self.finished_task.emit(self.task.row, False, _YTDLP_MISSING)
            return

        ydl_opts: Dict[str, Any] = {
            'outtmpl': os.path.join(self.task.outdir, self.task.output_tmpl),
            'noplaylist': not self.task.playlist,
            'progress_hooks': [self._hook],
            'postprocessor_hooks': [self._pp_hook],
            'quiet': not _DEBUG,
            'no_warnings': not _DEBUG,
            'ignoreerrors': bool(self.task.playlist),
            'logger': _YTDLPLogger(),
            'continuedl': True,
            'retries': 3,
            'fragment_retries': 3,
        }
        if is_youtube_mix_url(self.task.url) and not self.task.playlist:
            ydl_opts['noplaylist'] = True
        ffmpeg_dir = ffmpeg_location()
        if ffmpeg_dir:
            ydl_opts['ffmpeg_location'] = ffmpeg_dir
        if self.task.rate_limit_kbps and self.task.rate_limit_kbps > 0:
            ydl_opts['ratelimit'] = int(self.task.rate_limit_kbps) * 1024

        # Format selection
        if self.task.mode == 'video':
            fmt = build_video_format_selector(self.task.video_format)
            if '+' in fmt and not has_ffmpeg():
                if self.task.video_format == "mp4":
                    fmt = "best[ext=mp4]/best"
                elif self.task.video_format == "webm":
                    fmt = "best[ext=webm]/best"
                elif self.task.video_format == "bestvideo+bestaudio":
                    fmt = "best"
            ydl_opts['format'] = fmt
            if '+' in fmt and has_ffmpeg():
                ydl_opts['merge_output_format'] = self.task.video_format if self.task.video_format in ("mp4", "webm") else 'mp4'
        else:
            # audio only
            ydl_opts['format'] = 'bestaudio/best'
            if not ffmpeg_dir:
                self.finished_task.emit(self.task.row, False, _FFMPEG_REQUIRED)
                return
            ydl_opts['postprocessors'] = [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': self.task.audio_format,
                'preferredquality': '0'
            }]
            pp_args: List[str] = ["-ar", str(int(self.task.audio_sample_rate_hz)), "-ac", str(int(self.task.audio_channels))]
            if self.task.audio_format in ("mp3", "aac", "ogg"):
                pp_args.extend(["-b:a", f"{int(self.task.audio_bitrate_kbps)}k"])
            ydl_opts['postprocessor_args'] = pp_args

        # Playlist items
        if self.task.playlist and self.task.playlist_items.strip():
            ydl_opts['playlist_items'] = self.task.playlist_items.strip()

        try:
            rc = self._download_with_optional_youtube_fallback(ydl_opts)
            if rc == 0 and self.task.last_file and os.path.exists(self.task.last_file):
                try:
                    self.task.checksum_value = compute_checksum(self.task.last_file, self.task.checksum_algo)
                except Exception:
                    self.task.checksum_value = ""
            self.task.updated_at = time.time()
            self.finished_task.emit(self.task.row, rc == 0, "")
        except Exception as e:
            msg = str(e)
            # Fallback: si el formato seleccionado no está disponible, reintentar con formatos genéricos
            if "Requested format is not available" in msg or "format is not available" in msg.lower():
                try:
                    logging.getLogger("quicktube").warning(
                        "Formato %s no disponible, reintentando con formatos genéricos", ydl_opts.get("format")
                    )
                    ydl_opts_fallback = dict(ydl_opts)
                    if self.task.mode == 'video':
                        ydl_opts_fallback["format"] = "bestvideo+bestaudio/best"
                    else:
                        ydl_opts_fallback["format"] = "bestaudio/best"
                    rc = self._download_with_optional_youtube_fallback(ydl_opts_fallback)
                    if rc == 0 and self.task.last_file and os.path.exists(self.task.last_file):
                        try:
                            self.task.checksum_value = compute_checksum(self.task.last_file, self.task.checksum_algo)
                        except Exception:
                            self.task.checksum_value = ""
                    self.task.updated_at = time.time()
                    self.finished_task.emit(self.task.row, rc == 0, "")
                    return
                except Exception as e2:
                    msg = f"{msg}\nFallback falló: {str(e2)}"
            if "Cancelled by user" in msg:
                self.finished_task.emit(self.task.row, False, _CANCELLED)
            elif "Paused by user" in msg:
                self.finished_task.emit(self.task.row, False, _PAUSED)
            else:
                self.finished_task.emit(self.task.row, False, msg)

    def _download_with_optional_youtube_fallback(self, ydl_opts: Dict[str, Any]) -> int:
        try:
            return self._download_once(ydl_opts)
        except Exception as e:
            msg = str(e)
            if "HTTP Error 403" in msg or "403: Forbidden" in msg or "Forbidden" in msg:
                ydl_opts2 = dict(ydl_opts)
                ydl_opts2["http_headers"] = dict(ydl_opts2.get("http_headers") or {})
                ydl_opts2["http_headers"].setdefault("User-Agent", _DEFAULT_UA)
                extractor_args = dict(ydl_opts2.get("extractor_args") or {})
                yt_args = dict(extractor_args.get("youtube") or {})
                yt_args.setdefault("player_client", ["android"])
                extractor_args["youtube"] = yt_args
                ydl_opts2["extractor_args"] = extractor_args
                return self._download_once(ydl_opts2)
            raise

    def _download_once(self, ydl_opts: Dict[str, Any]) -> int:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            title = None
            try:
                info = ydl.extract_info(self.task.url, download=False)
                if isinstance(info, dict):
                    title = info.get("title")
            except Exception:
                title = None
            self.started_task.emit(self.task.row, title or self.task.url)
            return ydl.download([self.task.url])


# -----------------------------
# Main Window
# -----------------------------

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(800, 600)
        self._workers: List[YTDLPWorker] = []
        self.settings = QSettings("NairaStudio", "QuickTube")
        self.i18n = I18N()
        self.lang = self.settings.value("lang", "es")
        self.setWindowTitle(self.i18n.t(self.lang, "app_title"))
        # Nuevos estados para concurrencia y portapapeles
        self._active_workers: List[YTDLPWorker] = []
        self._pending_rows: List[int] = []
        self._row_to_worker: Dict[int, YTDLPWorker] = {}
        self._row_last_progress: Dict[int, float] = {}
        self._last_clip_checked: str = ""
        self._clipboard_enabled: bool = True
        self._toast_widget: Optional[QWidget] = None
        self._log_dock: Optional[QDockWidget] = None
        self._log_view: Optional[QPlainTextEdit] = None
        self._log_timer: Optional[QTimer] = None
        self._log_offset: int = 0
        # URL de donaciones (Invítame un café)
        self.donate_url = ""
        
        self._build_ui()
        self._build_tray()
        self._load_settings()
        self._load_session_from_settings()

        self._scheduler_timer = QTimer(self)
        self._scheduler_timer.setInterval(2000)
        self._scheduler_timer.timeout.connect(self._tick_scheduler)
        self._scheduler_timer.start()

        self._watchdog_timer = QTimer(self)
        self._watchdog_timer.setInterval(2000)
        self._watchdog_timer.timeout.connect(self._tick_watchdog)
        self._watchdog_timer.start()

    # --- UI ---
    def _build_ui(self):
        # Toolbar acciones
        self.act_start = QAction(self.i18n.t(self.lang, "start_queue"), self)
        self.act_start.triggered.connect(lambda _checked: self.start_queue())
        self.act_start.setShortcut("Ctrl+Return")
        self.act_start_selected = QAction(self.i18n.t(self.lang, "start_selected"), self)
        self.act_start_selected.triggered.connect(lambda _checked: self.start_selected())
        self.act_cancel_all = QAction(self.i18n.t(self.lang, "cancel_all"), self)
        self.act_cancel_all.triggered.connect(lambda _checked: self.cancel_all())
        self.act_cancel_all.setShortcut("Ctrl+Delete")
        self.act_cancel_selected = QAction(self.i18n.t(self.lang, "cancel_selected"), self)
        self.act_cancel_selected.triggered.connect(lambda _checked: self.cancel_selected())
        self.act_clear_done = QAction(self.i18n.t(self.lang, "clear_done"), self)
        self.act_clear_done.triggered.connect(lambda _checked: self.clear_finished_rows())
        self.act_retry_errors = QAction(self.i18n.t(self.lang, "retry_errors"), self)
        self.act_retry_errors.triggered.connect(lambda _checked: self.retry_errors())
        self.act_pause_selected = QAction(self.i18n.t(self.lang, "pause_selected"), self)
        self.act_pause_selected.triggered.connect(lambda _checked: self.pause_selected())
        self.act_pause_all = QAction("Pausar todo", self)
        self.act_pause_all.triggered.connect(lambda _checked: self.pause_all())
        self.act_resume_selected = QAction(self.i18n.t(self.lang, "resume_selected"), self)
        self.act_resume_selected.triggered.connect(lambda _checked: self.resume_selected())
        self.act_save_session = QAction(self.i18n.t(self.lang, "save_session"), self)
        self.act_save_session.triggered.connect(lambda _checked: self.save_session_to_file())
        self.act_load_session = QAction(self.i18n.t(self.lang, "load_session"), self)
        self.act_load_session.triggered.connect(lambda _checked: self.load_session_from_file())
        self.act_toggle_theme = QAction(self.i18n.t(self.lang, "toggle_theme"), self)
        self.act_toggle_theme.triggered.connect(self.toggle_theme)
        self.act_toggle_logs = QAction(self.i18n.t(self.lang, "toggle_logs"), self)
        self.act_toggle_logs.setCheckable(True)
        self.act_toggle_logs.setChecked(True)
        self.act_toggle_logs.triggered.connect(self.toggle_logs_panel)
        self.act_clear_logs = QAction(self.i18n.t(self.lang, "clear_logs"), self)
        self.act_clear_logs.triggered.connect(self.clear_logs)

        self._apply_action_icons()

        self.toolbar = self.addToolBar(self.i18n.t(self.lang, "toolbar_actions"))
        self.toolbar.setIconSize(QSize(20, 20))
        self.toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toolbar.addAction(self.act_start)
        self.toolbar.addAction(self.act_start_selected)
        self.toolbar.addAction(self.act_cancel_all)
        self.toolbar.addAction(self.act_cancel_selected)
        self.toolbar.addAction(self.act_clear_done)
        self.toolbar.addAction(self.act_retry_errors)
        self.toolbar.addAction(self.act_pause_selected)
        self.toolbar.addAction(self.act_pause_all)
        self.toolbar.addAction(self.act_resume_selected)
        self.toolbar.addAction(self.act_save_session)
        self.toolbar.addAction(self.act_load_session)
        self.toolbar.addAction(self.act_toggle_theme)
        self.toolbar.addAction(self.act_toggle_logs)
        self.toolbar.addAction(self.act_clear_logs)

        # Menu bar
        menubar = self.menuBar()
        help_menu = menubar.addMenu(self.i18n.t(self.lang, "menu_help"))
        
        self.act_about = QAction(self.i18n.t(self.lang, "menu_about"), self)
        self.act_about.triggered.connect(self.show_about)
        help_menu.addAction(self.act_about)

        self.act_open_log = QAction(self.i18n.t(self.lang, "open_log_file"), self)
        self.act_open_log.triggered.connect(self.open_log_file)
        help_menu.addAction(self.act_open_log)
        
        # Donate action (toolbar + help menu)
        self.act_donate = QAction(self.i18n.t(self.lang, "menu_donate"), self)
        self.act_donate.triggered.connect(self.show_donate)
        self.toolbar.addAction(self.act_donate)
        help_menu.addAction(self.act_donate)

        # --- Left: Controls ---
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(10)

        self.grp_input = QGroupBox(self.i18n.t(self.lang, "new_task"))
        form = QFormLayout(self.grp_input)

        self.lbl_url = QLabel("URL:")
        self.edt_url = QLineEdit()
        self.edt_url.setPlaceholderText(self.i18n.t(self.lang, "url_placeholder"))

        self.lbl_mode = QLabel(self.i18n.t(self.lang, "mode"))
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItems(["video", "audio"])  # modes

        self.lbl_vfmt = QLabel(self.i18n.t(self.lang, "video_format"))
        self.cmb_vfmt = QComboBox()
        self.cmb_vfmt.addItems(["best", "bestvideo+bestaudio", "mp4", "webm"])  # comunes

        self.lbl_afmt = QLabel(self.i18n.t(self.lang, "audio_format"))
        self.cmb_afmt = QComboBox()
        self.cmb_afmt.addItems(["mp3", "wav", "flac", "aac", "ogg"])  # audio codecs

        self.lbl_abitrate = QLabel(self.i18n.t(self.lang, "audio_bitrate"))
        self.cmb_abitrate = QComboBox()
        self.cmb_abitrate.addItems(["128", "192", "256", "320"])
        self.cmb_abitrate.setCurrentText("192")
        self.lbl_asr = QLabel(self.i18n.t(self.lang, "audio_sample_rate"))
        self.cmb_asr = QComboBox()
        self.cmb_asr.addItems(["44100", "48000", "88200", "96000", "192000"])
        self.lbl_ach = QLabel(self.i18n.t(self.lang, "audio_channels"))
        self.cmb_ach = QComboBox()
        self.cmb_ach.addItem("mono", 1)
        self.cmb_ach.addItem("stereo", 2)
        self.cmb_ach.addItem("5.1", 6)

        self.lbl_ratelimit = QLabel(self.i18n.t(self.lang, "rate_limit"))
        self.spn_ratelimit = QSpinBox()
        self.spn_ratelimit.setRange(0, 500000)
        self.spn_ratelimit.setValue(0)

        self.chk_playlist = QCheckBox(self.i18n.t(self.lang, "as_playlist"))
        self.lbl_items = QLabel(self.i18n.t(self.lang, "playlist_items"))
        self.edt_items = QLineEdit()
        self.edt_items.setPlaceholderText("1-5,7,10-")

        self.edt_template = QLineEdit("%(playlist_index)s - %(title)s.%(ext)s")
        self.lbl_template = QLabel(self.i18n.t(self.lang, "output_template"))

        self.edt_outdir = QLineEdit(os.path.expanduser("~"))
        self.btn_browse = QPushButton(self.i18n.t(self.lang, "choose_folder"))
        self.btn_browse.clicked.connect(self.choose_outdir)
        # Nueva: control de descargas simultáneas
        self.spn_concurrent = QSpinBox()
        self.spn_concurrent.setRange(1, 10)
        self.spn_concurrent.setValue(2)
        self.spn_concurrent.setToolTip("Número de descargas simultáneas. Más velocidad, pero mayor consumo de ancho de banda y riesgo de límites del servicio (YouTube puede limitar peticiones excesivas).")
        self.lbl_concurrent = QLabel(self.i18n.t(self.lang, "concurrent"))
        # Nueva opción: iniciar cola automáticamente al añadir
        self.chk_auto_start = QCheckBox(self.i18n.t(self.lang, "auto_start_on_add"))

        self.lbl_priority = QLabel(self.i18n.t(self.lang, "priority"))
        self.cmb_priority = QComboBox()
        self.cmb_priority.addItem(self.i18n.t(self.lang, "priority_high"), 1)
        self.cmb_priority.addItem(self.i18n.t(self.lang, "priority_normal"), 0)
        self.cmb_priority.addItem(self.i18n.t(self.lang, "priority_low"), -1)

        self.chk_schedule = QCheckBox(self.i18n.t(self.lang, "schedule_enable"))
        self.dt_schedule = QDateTimeEdit()
        self.dt_schedule.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.dt_schedule.setDateTime(QDateTime.currentDateTime())
        self.dt_schedule.setEnabled(False)
        self.chk_schedule.toggled.connect(self.dt_schedule.setEnabled)

        # Selector de idioma
        self.lbl_lang = QLabel(self.i18n.t(self.lang, "lang"))
        self.cmb_lang = QComboBox()
        for code in self.i18n.langs():
            self.cmb_lang.addItem(self.i18n.lang_label(code), code)
        self.cmb_lang.currentIndexChanged.connect(self._on_lang_changed)

        # Ensamblar formulario — básicos siempre visibles
        outdir_row = QHBoxLayout()
        outdir_row.addWidget(self.edt_outdir)
        outdir_row.addWidget(self.btn_browse)
        outdir_wrap = QWidget()
        outdir_wrap.setLayout(outdir_row)
        self.lbl_dest = QLabel(self.i18n.t(self.lang, "dest"))
        form.addRow(self.lbl_url, self.edt_url)
        form.addRow(self.lbl_mode, self.cmb_mode)
        form.addRow(self.lbl_vfmt, self.cmb_vfmt)
        form.addRow(self.lbl_afmt, self.cmb_afmt)
        form.addRow(self.lbl_dest, outdir_wrap)

        # --- Sección plegable: Opciones avanzadas (hallazgo P1 #2/#3) ---
        self.grp_advanced = QGroupBox("Opciones avanzadas")
        self.grp_advanced.setCheckable(True)
        self.grp_advanced.setChecked(False)
        adv_form = QFormLayout(self.grp_advanced)
        adv_form.addRow(self.lbl_lang, self.cmb_lang)
        adv_form.addRow(self.lbl_abitrate, self.cmb_abitrate)
        adv_form.addRow(self.lbl_asr, self.cmb_asr)
        adv_form.addRow(self.lbl_ach, self.cmb_ach)
        adv_form.addRow(self.chk_playlist)
        adv_form.addRow(self.lbl_items, self.edt_items)
        adv_form.addRow(self.lbl_template, self.edt_template)
        adv_form.addRow(self.lbl_concurrent, self.spn_concurrent)
        adv_form.addRow(self.chk_auto_start)
        adv_form.addRow(self.lbl_ratelimit, self.spn_ratelimit)
        adv_form.addRow(self.lbl_priority, self.cmb_priority)
        adv_form.addRow(self.chk_schedule, self.dt_schedule)

        # Detección de portapapeles desactivable (hallazgo P1 #7)
        self.chk_clipboard = QCheckBox("Detectar URL de YouTube en el portapapeles")
        self.chk_clipboard.setChecked(self.settings.value("clipboard_detection", True, type=bool))
        self._clipboard_enabled = self.chk_clipboard.isChecked()
        self.chk_clipboard.toggled.connect(self._on_clipboard_toggled)
        adv_form.addRow(self.chk_clipboard)
        form.addRow(self.grp_advanced)

        # Accesibilidad: asociar etiquetas con controles (buddy para lectores de pantalla)
        self.lbl_url.setBuddy(self.edt_url)
        self.lbl_mode.setBuddy(self.cmb_mode)
        self.lbl_vfmt.setBuddy(self.cmb_vfmt)
        self.lbl_afmt.setBuddy(self.cmb_afmt)
        self.lbl_abitrate.setBuddy(self.cmb_abitrate)
        self.lbl_asr.setBuddy(self.cmb_asr)
        self.lbl_ach.setBuddy(self.cmb_ach)
        self.lbl_ratelimit.setBuddy(self.spn_ratelimit)
        self.lbl_items.setBuddy(self.edt_items)
        self.lbl_template.setBuddy(self.edt_template)
        self.lbl_concurrent.setBuddy(self.spn_concurrent)
        self.lbl_priority.setBuddy(self.cmb_priority)
        self.lbl_lang.setBuddy(self.cmb_lang)
        self.lbl_dest.setBuddy(self.edt_outdir)

        self.btn_add = QPushButton(self.i18n.t(self.lang, "add_to_queue"))
        self.btn_add.clicked.connect(self.add_task_via_button)
        self.btn_add_start = QPushButton(self.i18n.t(self.lang, "download_now"))
        self.btn_add_start.clicked.connect(self.add_and_start)

        left_layout.addWidget(self.grp_input)
        left_layout.addWidget(self.btn_add)
        left_layout.addWidget(self.btn_add_start)
        left_layout.addStretch(1)

        # Scroll del panel izquierdo para que los controles avanzados se lean en ventanas pequeñas
        left_scroll = QScrollArea()
        left_scroll.setWidget(left)
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)

        # --- Right: Table ---
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(10, 10, 10, 10)
        right_layout.setSpacing(8)

        self.table = QTableWidget(0, 8)
        headers = self.i18n.t(self.lang, "table_headers").split(',')
        self.table.setHorizontalHeaderLabels(headers)
        self.table.horizontalHeader().setStretchLastSection(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for i, w in enumerate([35, 180, 70, 90, 70, 70, 70, 110]):
            self.table.setColumnWidth(i, w)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_table_context_menu)

        right_layout.addWidget(self.table)

        # --- Splitter ---
        splitter = QSplitter()
        splitter.addWidget(left_scroll)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)

        self.setCentralWidget(splitter)
        self.statusBar()
        self._init_log_dock()

        QApplication.setStyle("Fusion")
        self._apply_theme()

        # Reactive UI combos
        self.cmb_mode.currentTextChanged.connect(self._toggle_mode)
        self._toggle_mode(self.cmb_mode.currentText())

        # Drag & drop y portapapeles
        self.setAcceptDrops(True)
        QApplication.clipboard().dataChanged.connect(self.on_clipboard_changed)

        # Ajustar selección de idioma por configuración
        idx = self.cmb_lang.findData(self.lang)
        if idx >= 0:
            self.cmb_lang.setCurrentIndex(idx)

    def _table_cell(self, text):
        """Celda de tabla con texto completo en tooltip para evitar truncado (hallazgo P1 #5)."""
        it = QTableWidgetItem(str(text))
        it.setToolTip(str(text))
        return it

    def _apply_theme(self):
        self._dark_theme = bool(self.settings.value("dark_theme", True, type=bool))
        self._set_palette(self._dark_theme)

    def toggle_theme(self):
        try:
            self._dark_theme = not getattr(self, "_dark_theme", True)
            self.settings.setValue("dark_theme", self._dark_theme)
            self._set_palette(self._dark_theme)
        except Exception as e:
            logging.getLogger("quicktube").error("toggle_theme error: %s", e)

    def _set_palette(self, dark: bool):
        from PyQt6.QtGui import QPalette, QColor
        pal = QPalette()
        if dark:
            window = QColor(30, 33, 39)
            base = QColor(24, 26, 31)
            alt = QColor(40, 44, 52)
            text = QColor(230, 233, 238)
            disabled = QColor(140, 145, 155)
            button = QColor(45, 49, 58)
            accent = QColor(61, 174, 233)
            highlight_text = QColor(255, 255, 255)
        else:
            window = QColor(242, 243, 245)
            base = QColor(255, 255, 255)
            alt = QColor(232, 235, 239)
            text = QColor(32, 36, 42)
            disabled = QColor(130, 136, 145)
            button = QColor(245, 246, 248)
            accent = QColor(0, 120, 215)
            highlight_text = QColor(255, 255, 255)
        pal.setColor(QPalette.ColorRole.Window, window)
        pal.setColor(QPalette.ColorRole.WindowText, text)
        pal.setColor(QPalette.ColorRole.Base, base)
        pal.setColor(QPalette.ColorRole.AlternateBase, alt)
        pal.setColor(QPalette.ColorRole.ToolTipBase, base)
        pal.setColor(QPalette.ColorRole.ToolTipText, text)
        pal.setColor(QPalette.ColorRole.Text, text)
        pal.setColor(QPalette.ColorRole.Button, button)
        pal.setColor(QPalette.ColorRole.ButtonText, text)
        pal.setColor(QPalette.ColorRole.BrightText, highlight_text)
        pal.setColor(QPalette.ColorRole.Highlight, accent)
        pal.setColor(QPalette.ColorRole.HighlightedText, highlight_text)
        pal.setColor(QPalette.ColorRole.Link, accent)
        pal.setColor(QPalette.ColorRole.PlaceholderText, disabled)
        for group in (QPalette.ColorGroup.Disabled,):
            pal.setColor(group, QPalette.ColorRole.WindowText, disabled)
            pal.setColor(group, QPalette.ColorRole.Text, disabled)
            pal.setColor(group, QPalette.ColorRole.ButtonText, disabled)
            pal.setColor(group, QPalette.ColorRole.Highlight, alt)
            pal.setColor(group, QPalette.ColorRole.HighlightedText, disabled)
        QApplication.instance().setPalette(pal)
        self.setPalette(pal)
        self.setStyleSheet(
            "QToolTip { color: %s; background-color: %s; border: 1px solid %s; }"
            % (text.name(), base.name(), alt.name())
        )

    def _toggle_mode(self, mode: str):
        try:
            is_audio = (mode == 'audio')
            self.cmb_vfmt.setEnabled(not is_audio)
            self.cmb_afmt.setEnabled(is_audio)
            self.cmb_abitrate.setEnabled(is_audio)
            self.cmb_asr.setEnabled(is_audio)
            self.cmb_ach.setEnabled(is_audio)
        except Exception as e:
            logging.getLogger("quicktube").error("_toggle_mode error: %s", e)

    # --- Settings ---
    def _load_settings(self):
        # Campos existentes
        self.edt_outdir.setText(self.settings.value("outdir", self.edt_outdir.text()))
        self.edt_template.setText(self.settings.value("tmpl", self.edt_template.text()))
        # Nuevos: persistencia de controles
        self.cmb_mode.setCurrentText(self.settings.value("mode", self.cmb_mode.currentText()))
        self.cmb_vfmt.setCurrentText(self.settings.value("vfmt", self.cmb_vfmt.currentText()))
        self.cmb_afmt.setCurrentText(self.settings.value("afmt", self.cmb_afmt.currentText()))
        try:
            self.cmb_abitrate.setCurrentText(str(self.settings.value("abitrate", "192")))
        except Exception:
            pass
        try:
            asr = str(self.settings.value("asr", self.cmb_asr.currentText()))
            if asr:
                self.cmb_asr.setCurrentText(asr)
        except Exception:
            pass
        try:
            ach = int(self.settings.value("ach", int(self.cmb_ach.currentData())))
            idx = self.cmb_ach.findData(ach)
            if idx >= 0:
                self.cmb_ach.setCurrentIndex(idx)
        except Exception:
            pass
        self.chk_playlist.setChecked(self.settings.value("playlist", self.chk_playlist.isChecked(), type=bool))
        self.edt_items.setText(self.settings.value("items", self.edt_items.text()))
        # Nueva: concurrencia
        val = self.settings.value("max_concurrent", self.spn_concurrent.value())
        try:
            self.spn_concurrent.setValue(int(val))
        except Exception:
            pass
        # Nueva: auto inicio al añadir
        self.chk_auto_start.setChecked(self.settings.value("auto_start_on_add", self.chk_auto_start.isChecked(), type=bool))
        try:
            self.spn_ratelimit.setValue(int(self.settings.value("ratelimit", self.spn_ratelimit.value())))
        except Exception:
            pass
        try:
            pr = int(self.settings.value("priority", int(self.cmb_priority.currentData())))
            idx = self.cmb_priority.findData(pr)
            if idx >= 0:
                self.cmb_priority.setCurrentIndex(idx)
        except Exception:
            pass
        try:
            se = self.settings.value("schedule_enabled", self.chk_schedule.isChecked(), type=bool)
            self.chk_schedule.setChecked(se)
            dt_iso = str(self.settings.value("schedule_dt", ""))
            if dt_iso:
                self.dt_schedule.setDateTime(QDateTime.fromString(dt_iso, Qt.DateFormat.ISODate))
        except Exception:
            pass
        # Idioma
        self.lang = self.settings.value("lang", self.lang)
        self._retranslate_ui()

    def _save_settings(self):
        self.settings.setValue("outdir", self.edt_outdir.text())
        self.settings.setValue("tmpl", self.edt_template.text())
        # Nuevos: persistencia de controles
        self.settings.setValue("mode", self.cmb_mode.currentText())
        self.settings.setValue("vfmt", self.cmb_vfmt.currentText())
        self.settings.setValue("afmt", self.cmb_afmt.currentText())
        self.settings.setValue("abitrate", self.cmb_abitrate.currentText())
        self.settings.setValue("asr", self.cmb_asr.currentText())
        self.settings.setValue("ach", int(self.cmb_ach.currentData()))
        self.settings.setValue("playlist", self.chk_playlist.isChecked())
        self.settings.setValue("items", self.edt_items.text())
        # Nueva: concurrencia
        self.settings.setValue("max_concurrent", self.spn_concurrent.value())
        # Nueva: auto inicio al añadir
        self.settings.setValue("auto_start_on_add", self.chk_auto_start.isChecked())
        self.settings.setValue("ratelimit", self.spn_ratelimit.value())
        self.settings.setValue("priority", int(self.cmb_priority.currentData()))
        self.settings.setValue("schedule_enabled", self.chk_schedule.isChecked())
        self.settings.setValue("schedule_dt", self.dt_schedule.dateTime().toString(Qt.DateFormat.ISODate))
        # Idioma
        self.settings.setValue("lang", self.lang)
        
    def _on_lang_changed(self, idx: int):
        code = self.cmb_lang.itemData(idx)
        if not code or code == self.lang:
            return
        self.lang = code
        self._save_settings()
        self._retranslate_ui()

    def _retranslate_ui(self):
        t = lambda k: self.i18n.t(self.lang, k)

        # Título de ventana y toolbar
        self.setWindowTitle(t("app_title"))
        try:
            self.toolbar.setWindowTitle(t("toolbar_actions"))
        except Exception:
            pass

        # Acciones de toolbar
        self.act_start.setText(t("start_queue"))
        self.act_start_selected.setText(t("start_selected"))
        self.act_cancel_all.setText(t("cancel_all"))
        self.act_cancel_selected.setText(t("cancel_selected"))
        self.act_clear_done.setText(t("clear_done"))
        self.act_retry_errors.setText(t("retry_errors"))
        self.act_pause_selected.setText(t("pause_selected"))
        self.act_resume_selected.setText(t("resume_selected"))
        self.act_save_session.setText(t("save_session"))
        self.act_load_session.setText(t("load_session"))
        self.act_toggle_theme.setText(t("toggle_theme"))
        self.act_toggle_logs.setText(t("toggle_logs"))
        self.act_clear_logs.setText(t("clear_logs"))
        try:
            self.act_donate.setText(t("menu_donate"))
        except Exception:
            pass
        
        # Actualizar menú
        self.act_about.setText(t("menu_about"))
        try:
            self.act_open_log.setText(t("open_log_file"))
        except Exception:
            pass
        # Actualizar título del menú Help
        menubar = self.menuBar()
        if menubar.actions():
            help_menu = menubar.actions()[0].menu()  # Primer menú (Help)
            if help_menu:
                help_menu.setTitle(t("menu_help"))

        # Grupo y etiquetas del formulario
        self.grp_input.setTitle(t("new_task"))
        self.lbl_mode.setText(t("mode"))
        self.lbl_vfmt.setText(t("video_format"))
        self.lbl_afmt.setText(t("audio_format"))
        self.lbl_abitrate.setText(t("audio_bitrate"))
        self.lbl_asr.setText(t("audio_sample_rate"))
        self.lbl_ach.setText(t("audio_channels"))
        self.chk_playlist.setText(t("as_playlist"))
        self.lbl_items.setText(t("playlist_items"))
        self.lbl_template.setText(t("output_template"))
        self.btn_browse.setText(t("choose_folder"))
        self.lbl_concurrent.setText(t("concurrent"))
        self.chk_auto_start.setText(t("auto_start_on_add"))
        self.lbl_ratelimit.setText(t("rate_limit"))
        self.lbl_priority.setText(t("priority"))
        self.cmb_priority.setItemText(0, t("priority_high"))
        self.cmb_priority.setItemText(1, t("priority_normal"))
        self.cmb_priority.setItemText(2, t("priority_low"))
        self.chk_schedule.setText(t("schedule_enable"))
        self.lbl_lang.setText(t("lang"))
        self.lbl_dest.setText(t("dest"))
        self.btn_add.setText(t("add_to_queue"))
        self.btn_add_start.setText(t("download_now"))
        self.edt_url.setPlaceholderText(t("url_placeholder"))

        # Cabeceras de tabla
        headers = t("table_headers").split(',')
        try:
            self.table.setHorizontalHeaderLabels(headers)
        except Exception:
            pass

        # Actualizar textos visibles por fila
        for r in range(self.table.rowCount()):
            state_item = self.table.item(r, 3)
            if state_item:
                state_code = state_item.data(_STATE_ROLE)
                if state_code:
                    state_key = f"state_{state_code}"
                    state_item.setText(self._state_badge(state_code))
            self._refresh_row_controls(r)

        if self._log_dock is not None:
            self._log_dock.setWindowTitle(t("system_logs"))

    def _get_task(self, row: int) -> Optional[DownloadTask]:
        item = self.table.item(row, 0)
        if not item:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _state_badge(self, code: str) -> str:
        """Distintivo visual por estado de cola (no depende solo del color)."""
        badges = {
            "queued": "⏳",
            "downloading": "⬇️",
            "done": "✅",
            "paused": "⏸️",
            "canceled": "🚫",
            "error": "❌",
        }
        badge = badges.get(code, "")
        text = self.i18n.t(self.lang, f"state_{code}")
        return f"{badge} {text}".strip()

    def _set_state(self, row: int, code: str):
        state_item = self.table.item(row, 3)
        if state_item is None:
            state_item = QTableWidgetItem()
            self.table.setItem(row, 3, state_item)
        state_item.setText(self._state_badge(code))
        state_item.setData(_STATE_ROLE, code)
        self._save_session_to_settings()

    def _get_state(self, row: int) -> str:
        state_item = self.table.item(row, 3)
        if not state_item:
            return ""
        v = state_item.data(_STATE_ROLE)
        return str(v) if v else ""

    def _ensure_row_selector(self, row: int):
        if self.table.cellWidget(row, 0) is not None:
            return
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(6)
        cb = QCheckBox()
        cb.setObjectName("row_select")
        lbl = QLabel(str(row + 1))
        lbl.setObjectName("row_num")
        lay.addWidget(cb)
        lay.addWidget(lbl)
        lay.addStretch(1)
        self.table.setCellWidget(row, 0, wrap)
        cb.stateChanged.connect(lambda _=0, r=row: self._on_row_checked_changed(r))

    def _set_row_number(self, row: int, n: int):
        w = self.table.cellWidget(row, 0)
        if w:
            lbl = w.findChild(QLabel, "row_num")
            if lbl:
                lbl.setText(str(n))

    def _is_row_checked(self, row: int) -> bool:
        w = self.table.cellWidget(row, 0)
        if not w:
            return False
        cb = w.findChild(QCheckBox, "row_select")
        return bool(cb and cb.isChecked())

    def _set_row_checked(self, row: int, checked: bool):
        w = self.table.cellWidget(row, 0)
        if not w:
            return
        cb = w.findChild(QCheckBox, "row_select")
        if cb:
            cb.setChecked(checked)

    def _on_row_checked_changed(self, row: int):
        self._save_session_to_settings()

    def _make_actions_widget(self, row: int) -> QWidget:
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(6)
        btn_pause = QPushButton(self.i18n.t(self.lang, "pause"))
        btn_pause.setObjectName("btn_pause")
        btn_pause.clicked.connect(lambda _=False, r=row: self.toggle_pause_row(r))
        btn_cancel = QPushButton(self.i18n.t(self.lang, "cancel"))
        btn_cancel.setObjectName("btn_cancel")
        btn_cancel.clicked.connect(lambda _=False, r=row: self.cancel_row(r))
        lay.addWidget(btn_pause)
        lay.addWidget(btn_cancel)
        lay.addStretch(1)
        return wrap

    def _refresh_row_controls(self, row: int):
        self._ensure_row_selector(row)
        w = self.table.cellWidget(row, 7)
        if w is None:
            self.table.setCellWidget(row, 7, self._make_actions_widget(row))
            w = self.table.cellWidget(row, 7)
        if not w:
            return
        btn_pause = w.findChild(QPushButton, "btn_pause")
        btn_cancel = w.findChild(QPushButton, "btn_cancel")
        if btn_cancel:
            btn_cancel.setText(self.i18n.t(self.lang, "cancel"))
        if btn_pause:
            code = self._get_state(row)
            if code == "paused":
                btn_pause.setText(self.i18n.t(self.lang, "resume"))
            elif code in ("downloading",):
                btn_pause.setText(self.i18n.t(self.lang, "pause"))
            else:
                btn_pause.setText(self.i18n.t(self.lang, "pause"))

    def _save_session_to_settings(self):
        rows: List[Dict[str, Any]] = []
        for r in range(self.table.rowCount()):
            task = self._get_task(r)
            if not task:
                continue
            prog = self.table.cellWidget(r, 4)
            progress = int(prog.value()) if isinstance(prog, QProgressBar) else 0
            rows.append({
                "task_id": task.task_id,
                "url": task.url,
                "mode": task.mode,
                "video_format": task.video_format,
                "audio_format": task.audio_format,
                "audio_bitrate_kbps": task.audio_bitrate_kbps,
                "audio_sample_rate_hz": task.audio_sample_rate_hz,
                "audio_channels": task.audio_channels,
                "playlist": task.playlist,
                "playlist_items": task.playlist_items,
                "output_tmpl": task.output_tmpl,
                "outdir": task.outdir,
                "priority": task.priority,
                "scheduled_at": task.scheduled_at,
                "rate_limit_kbps": task.rate_limit_kbps,
                "canceled": task.canceled,
                "paused": task.paused,
                "last_file": task.last_file,
                "checksum_algo": task.checksum_algo,
                "checksum_value": task.checksum_value,
                "created_at": task.created_at,
                "updated_at": task.updated_at,
                "state": self._get_state(r),
                "progress": progress,
                "checked": self._is_row_checked(r),
                "title": (self.table.item(r, 1).text() if self.table.item(r, 1) else task.url),
            })
        self.settings.setValue("session_json", json.dumps(rows, ensure_ascii=False))

    def _load_session_from_settings(self):
        raw = self.settings.value("session_json", "")
        if not raw:
            return
        try:
            data = json.loads(str(raw))
        except Exception:
            return
        if not isinstance(data, list):
            return
        self.table.setRowCount(0)
        for entry in data:
            if not isinstance(entry, dict):
                continue
            self._add_task_row_from_dict(entry)

    def _add_task_row_from_dict(self, entry: Dict[str, Any]) -> Optional[int]:
        try:
            url = str(entry.get("url") or "").strip()
            if not url:
                return None
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            self._ensure_row_selector(row)
            self.table.setItem(row, 1, self._table_cell(str(entry.get("title") or url)))
            mode = str(entry.get("mode") or "video")
            self.table.setItem(row, 2, QTableWidgetItem(mode))
            self.table.setItem(row, 3, QTableWidgetItem(""))
            self.table.setCellWidget(row, 4, QProgressBar())
            prog = self.table.cellWidget(row, 4)
            if isinstance(prog, QProgressBar):
                prog.setRange(0, 100)
                prog.setValue(int(entry.get("progress") or 0))
            self.table.setItem(row, 5, QTableWidgetItem("–"))
            self.table.setItem(row, 6, QTableWidgetItem("–"))
            self.table.setCellWidget(row, 7, self._make_actions_widget(row))

            task = DownloadTask(
                task_id=str(entry.get("task_id") or uuid.uuid4().hex),
                url=url,
                mode=mode,
                video_format=str(entry.get("video_format") or "best"),
                audio_format=str(entry.get("audio_format") or "mp3"),
                audio_bitrate_kbps=int(entry.get("audio_bitrate_kbps") or 192),
                audio_sample_rate_hz=int(entry.get("audio_sample_rate_hz") or 44100),
                audio_channels=int(entry.get("audio_channels") or 2),
                playlist=bool(entry.get("playlist") or False),
                playlist_items=str(entry.get("playlist_items") or ""),
                output_tmpl=str(entry.get("output_tmpl") or "%(title)s.%(ext)s"),
                outdir=str(entry.get("outdir") or os.path.expanduser("~")),
                priority=int(entry.get("priority") or 0),
                scheduled_at=float(entry.get("scheduled_at") or 0.0),
                rate_limit_kbps=int(entry.get("rate_limit_kbps") or 0),
                row=row,
                canceled=bool(entry.get("canceled") or False),
                paused=bool(entry.get("paused") or False),
                last_file=str(entry.get("last_file") or ""),
                checksum_algo=str(entry.get("checksum_algo") or "sha256"),
                checksum_value=str(entry.get("checksum_value") or ""),
                created_at=float(entry.get("created_at") or time.time()),
                updated_at=float(entry.get("updated_at") or time.time()),
            )
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, task)
            self._set_row_checked(row, bool(entry.get("checked") or False))
            state = str(entry.get("state") or "queued")
            if state not in ("queued", "downloading", "done", "error", "canceled", "paused"):
                state = "queued"
            self._set_state(row, state)
            if task.checksum_value and task.last_file:
                self.table.item(row, 1).setToolTip(f"{task.last_file}\n{task.checksum_algo}:{task.checksum_value}")
            self._refresh_row_controls(row)
            return row
        except Exception:
            return None

    def save_session_to_file(self):
        path, _ = QFileDialog.getSaveFileName(self, self.i18n.t(self.lang, "save_session"), "", "JSON (*.json)")
        if not path:
            return
        self._save_session_to_settings()
        raw = self.settings.value("session_json", "")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(str(raw))
            self.statusBar().showMessage(self.i18n.t(self.lang, "session_saved"), 5000)
            self._toast(self.i18n.t(self.lang, "session_saved"))
        except Exception:
            pass

    def load_session_from_file(self):
        path, _ = QFileDialog.getOpenFileName(self, self.i18n.t(self.lang, "load_session"), "", "JSON (*.json)")
        if not path:
            return
        try:
            raw = open(path, "r", encoding="utf-8").read()
            self.settings.setValue("session_json", raw)
            self._load_session_from_settings()
            self.statusBar().showMessage(self.i18n.t(self.lang, "session_loaded"), 5000)
            self._toast(self.i18n.t(self.lang, "session_loaded"))
        except Exception:
            pass

    def start_selected(self):
        try:
            rows = [r for r in range(self.table.rowCount()) if self._is_row_checked(r) and self._get_state(r) == "queued"]
            if rows:
                self.start_queue(rows=rows)
        except Exception as e:
            logging.getLogger("quicktube").error("start_selected error: %s", e)

    def cancel_selected(self):
        try:
            for r in range(self.table.rowCount()):
                if self._is_row_checked(r):
                    self.cancel_row(r)
        except Exception as e:
            logging.getLogger("quicktube").error("cancel_selected error: %s", e)

    def pause_selected(self):
        try:
            for r in range(self.table.rowCount()):
                if self._is_row_checked(r):
                    self.pause_row(r)
        except Exception as e:
            logging.getLogger("quicktube").error("pause_selected error: %s", e)

    def resume_selected(self):
        try:
            for r in range(self.table.rowCount()):
                if self._is_row_checked(r):
                    self.resume_row(r)
        except Exception as e:
            logging.getLogger("quicktube").error("resume_selected error: %s", e)

    def toggle_pause_row(self, row: int):
        if self._get_state(row) == "paused":
            self.resume_row(row)
        else:
            self.pause_row(row)

    def pause_row(self, row: int):
        if self._get_state(row) not in ("queued", "downloading"):
            return
        task = self._get_task(row)
        if not task:
            return
        task.paused = True
        task.canceled = False
        self._pending_rows = [r for r in self._pending_rows if r != row]
        w = self._row_to_worker.get(row)
        if w is not None:
            w.pause()
        self._set_state(row, "paused")
        self._refresh_row_controls(row)
        QApplication.beep()

    def pause_all(self):
        """Pausa todas las descargas en cola o activas (diferenciada de cancelar todo)."""
        for row in range(self.table.rowCount()):
            if self._get_state(row) in ("queued", "downloading"):
                self.pause_row(row)

    def resume_all(self):
        """Reanuda todas las descargas en pausa."""
        for row in range(self.table.rowCount()):
            if self._get_state(row) == "paused":
                self.resume_row(row)

    def resume_row(self, row: int):
        try:
            if self._get_state(row) != "paused":
                return
            task = self._get_task(row)
            if not task:
                return
            task.paused = False
            task.canceled = False
            self._set_state(row, "queued")
            self._refresh_row_controls(row)
            self.start_queue(rows=[row])
        except Exception as e:
            logging.getLogger("quicktube").error("resume_row error: %s", e)

    def _tick_scheduler(self):
        now = time.time()
        rows = []
        for r in range(self.table.rowCount()):
            if self._get_state(r) != "queued":
                continue
            task = self._get_task(r)
            if not task:
                continue
            if task.scheduled_at and task.scheduled_at > now:
                continue
            rows.append(r)
        if rows and self.chk_auto_start.isChecked():
            self.start_queue(rows=rows)

    def _tick_watchdog(self):
        timeout_sec = int(self.settings.value("worker_timeout_sec", 180))
        now = time.time()
        for row, w in list(self._row_to_worker.items()):
            last = self._row_last_progress.get(row, now)
            if now - last > timeout_sec:
                try:
                    w.cancel()
                except Exception:
                    pass
                self._row_last_progress[row] = now
                self.on_finished(row, False, _TIMEOUT)

    def _on_table_context_menu(self, pos):
        try:
            idx = self.table.indexAt(pos)
            row = idx.row()
            if row < 0:
                return

            item = self.table.item(row, 0)
            if not item:
                return
            task: DownloadTask = item.data(Qt.ItemDataRole.UserRole)
            if not task:
                return

            menu = QMenu(self)

            act_open_folder = menu.addAction(self.i18n.t(self.lang, "open_download_folder"))
            act_copy_path = menu.addAction(self.i18n.t(self.lang, "copy_file_path"))
            act_copy_url = menu.addAction(self.i18n.t(self.lang, "copy_url"))

            chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
            if chosen == act_open_folder:
                folder = os.path.dirname(task.last_file) if task.last_file else task.outdir
                if folder and os.path.isdir(folder):
                    QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
                else:
                    QMessageBox.information(self, self.i18n.t(self.lang, "info"), self.i18n.t(self.lang, "no_folder_available"))
            elif chosen == act_copy_path:
                if task.last_file:
                    QApplication.clipboard().setText(task.last_file)
                else:
                    QMessageBox.information(self, self.i18n.t(self.lang, "info"), self.i18n.t(self.lang, "no_file_yet"))
            elif chosen == act_copy_url:
                QApplication.clipboard().setText(task.url)
        except Exception as e:
            logging.getLogger("quicktube").error("_on_table_context_menu error: %s", e)

    def choose_outdir(self):
        try:
            d = QFileDialog.getExistingDirectory(self, self.i18n.t(self.lang, "choose_folder_title"), self.edt_outdir.text())
            if d:
                self.edt_outdir.setText(d)
        except Exception as e:
            logging.getLogger("quicktube").error("choose_outdir error: %s", e)

    def show_about(self):
        """Muestra el diálogo About con información de QuickTube"""
        try:
            title = self.i18n.t(self.lang, "about_title")
            text = self.i18n.t(self.lang, "about_text")
            QMessageBox.about(self, title, text)
        except Exception as e:
            logging.getLogger("quicktube").error("show_about error: %s", e)

    def show_donate(self):
        """Abre la página de donaciones"""
        try:
            url = getattr(self, "donate_url", "")
            title = self.i18n.t(self.lang, "donate_title")
            text = self.i18n.t(self.lang, "donate_text").replace("{url}", url)
            QMessageBox.information(self, title, text)
            QDesktopServices.openUrl(QUrl(url))
        except Exception as e:
            logging.getLogger("quicktube").error("show_donate error: %s", e)

    def open_log_file(self):
        try:
            if os.path.exists(_LOG_PATH):
                QDesktopServices.openUrl(QUrl.fromLocalFile(_LOG_PATH))
            else:
                QMessageBox.information(self, self.i18n.t(self.lang, "log_file"), _LOG_PATH)
        except Exception:
            QMessageBox.information(self, self.i18n.t(self.lang, "log_file"), _LOG_PATH)

    def _apply_action_icons(self):
        st = self.style()
        self.act_start.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.act_start_selected.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.act_pause_selected.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_MediaPause))
        self.act_resume_selected.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.act_cancel_all.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_BrowserStop))
        self.act_cancel_selected.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_BrowserStop))
        self.act_retry_errors.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_BrowserReload))
        self.act_clear_done.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_TrashIcon))
        self.act_save_session.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.act_load_session.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self.act_toggle_theme.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogResetButton))
        self.act_toggle_logs.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView))
        self.act_clear_logs.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_LineEditClearButton))

        self.act_start.setToolTip(self.i18n.t(self.lang, "start_queue"))
        self.act_start_selected.setToolTip(self.i18n.t(self.lang, "start_selected"))
        self.act_pause_selected.setToolTip(self.i18n.t(self.lang, "pause_selected"))
        self.act_resume_selected.setToolTip(self.i18n.t(self.lang, "resume_selected"))
        self.act_cancel_all.setToolTip(self.i18n.t(self.lang, "cancel_all"))
        self.act_cancel_selected.setToolTip(self.i18n.t(self.lang, "cancel_selected"))
        self.act_retry_errors.setToolTip(self.i18n.t(self.lang, "retry_errors"))
        self.act_clear_done.setToolTip(self.i18n.t(self.lang, "clear_done"))
        self.act_save_session.setToolTip(self.i18n.t(self.lang, "save_session"))
        self.act_load_session.setToolTip(self.i18n.t(self.lang, "load_session"))
        self.act_toggle_theme.setToolTip(self.i18n.t(self.lang, "toggle_theme"))
        self.act_toggle_logs.setToolTip(self.i18n.t(self.lang, "toggle_logs"))
        self.act_clear_logs.setToolTip(self.i18n.t(self.lang, "clear_logs"))

    def _build_tray(self):
        """Systray con menú contextual y notificaciones discretas."""
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = None
            return
        self._tray = QSystemTrayIcon(self)
        try:
            self._tray.setIcon(QIcon(os.path.join(os.path.dirname(__file__), 'assets', 'QuickTube.ico')))
        except Exception:
            pass
        self._tray.setToolTip(self.i18n.t(self.lang, "app_title"))

        menu = QMenu(self)
        self.act_tray_show = QAction(self.i18n.t(self.lang, "show_window"), self)
        self.act_tray_show.triggered.connect(lambda _checked: self.show_normal_from_tray())
        menu.addAction(self.act_tray_show)

        self.act_tray_start = QAction(self.i18n.t(self.lang, "start_queue"), self)
        self.act_tray_start.triggered.connect(lambda _checked: self.start_queue())
        menu.addAction(self.act_tray_start)

        self.act_tray_pause_all = QAction("Pausar todo", self)
        self.act_tray_pause_all.triggered.connect(lambda _checked: self.pause_all())
        menu.addAction(self.act_tray_pause_all)

        self.act_tray_resume_all = QAction("Reanudar todo", self)
        self.act_tray_resume_all.triggered.connect(lambda _checked: self.resume_all())
        menu.addAction(self.act_tray_resume_all)

        self.act_tray_cancel_all = QAction(self.i18n.t(self.lang, "cancel_all"), self)
        self.act_tray_cancel_all.triggered.connect(lambda _checked: self.cancel_all())
        menu.addAction(self.act_tray_cancel_all)

        menu.addSeparator()

        self.act_tray_quit = QAction("Salir", self)
        self.act_tray_quit.triggered.connect(lambda _checked: QApplication.quit())
        menu.addAction(self.act_tray_quit)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_normal_from_tray()

    def show_normal_from_tray(self):
        if self.isMinimized() or self.isHidden():
            self.showNormal()
        self.activateWindow()
        self.raise_()

    def closeEvent(self, event):
        """Al cerrar, minimiza al systray en lugar de salir (si está disponible)."""
        if self._tray is not None and self._tray.isSystemTrayAvailable():
            event.ignore()
            self.hide()
            self._tray.showMessage(
                self.i18n.t(self.lang, "app_title"),
                "QuickTube sigue ejecutándose en la bandeja del sistema.",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )
        else:
            event.accept()

    def _init_log_dock(self):
        dock = QDockWidget(self.i18n.t(self.lang, "system_logs"), self)
        dock.setObjectName("system_logs_dock")
        dock.setAllowedAreas(Qt.DockWidgetArea.BottomDockWidgetArea | Qt.DockWidgetArea.TopDockWidgetArea)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        dock.setWidget(view)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        self._log_dock = dock
        self._log_view = view
        self._log_offset = 0
        self._refresh_log_view(reset=True)
        self._log_timer = QTimer(self)
        self._log_timer.setInterval(600)
        self._log_timer.timeout.connect(self._refresh_log_view)
        self._log_timer.start()

    def toggle_logs_panel(self):
        try:
            if self._log_dock is None:
                return
            visible = self.act_toggle_logs.isChecked()
            self._log_dock.setVisible(visible)
            if visible:
                self._refresh_log_view(reset=True)
        except Exception as e:
            logging.getLogger("quicktube").error("toggle_logs_panel error: %s", e)

    def clear_logs(self):
        try:
            if os.path.exists(_LOG_PATH):
                open(_LOG_PATH, "w", encoding="utf-8").close()
        except Exception:
            pass
        self._log_offset = 0
        if self._log_view is not None:
            self._log_view.clear()

    def _refresh_log_view(self, reset: bool = False):
        if self._log_view is None:
            return
        try:
            if not os.path.exists(_LOG_PATH):
                if reset:
                    self._log_view.setPlainText(_LOG_PATH)
                return
            with open(_LOG_PATH, "rb") as f:
                if reset:
                    f.seek(0, os.SEEK_END)
                    size = f.tell()
                    start = max(0, size - 150_000)
                    f.seek(start, os.SEEK_SET)
                    data = f.read()
                    self._log_offset = size
                    txt = data.decode("utf-8", errors="replace")
                    self._log_view.setPlainText(txt)
                    self._log_view.verticalScrollBar().setValue(self._log_view.verticalScrollBar().maximum())
                    return
                f.seek(0, os.SEEK_END)
                size = f.tell()
                if self._log_offset > size:
                    self._log_offset = 0
                if size == self._log_offset:
                    return
                f.seek(self._log_offset, os.SEEK_SET)
                data = f.read()
                self._log_offset = size
            if data:
                txt = data.decode("utf-8", errors="replace")
                self._log_view.appendPlainText(txt.rstrip("\n"))
                sb = self._log_view.verticalScrollBar()
                sb.setValue(sb.maximum())
                block_count = self._log_view.blockCount()
                if block_count > 2000:
                    cur = self._log_view.toPlainText().splitlines()[-1500:]
                    self._log_view.setPlainText("\n".join(cur))
        except Exception:
            return
    def _toast(self, text: str, timeout_ms: int = 3500):
        try:
            if self._toast_widget is not None:
                self._toast_widget.hide()
                self._toast_widget.deleteLater()
        except Exception:
            pass

        w = QWidget(self, Qt.WindowType.ToolTip)
        w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 8)
        lab = QLabel(text)
        lab.setWordWrap(True)
        lay.addWidget(lab)
        w.setStyleSheet("background-color: rgba(30,30,30,220); color: white; border-radius: 8px;")
        w.adjustSize()
        g = self.geometry()
        x = g.x() + g.width() - w.width() - 20
        y = g.y() + g.height() - w.height() - 20
        w.move(max(0, x), max(0, y))
        w.show()
        self._toast_widget = w
        QTimer.singleShot(timeout_ms, lambda w=w: self._safe_toast_hide(w))

    def _safe_toast_hide(self, w):
        try:
            w.hide()
            w.deleteLater()
        except Exception:
            pass

    def add_task(self) -> Optional[int]:
        try:
            url = self.edt_url.text().strip()
            if not url:
                QMessageBox.warning(self, self.i18n.t(self.lang, "warn_missing_url"), self.i18n.t(self.lang, "warn_enter_url"))
                return None
            if not re.match(r"^https?://", url):
                QMessageBox.warning(self, self.i18n.t(self.lang, "warn_invalid_url"), self.i18n.t(self.lang, "warn_url_prefix"))
                return None
            
            mode = self.cmb_mode.currentText()
            vfmt = self.cmb_vfmt.currentText()
            afmt = self.cmb_afmt.currentText()
            abitrate = int(self.cmb_abitrate.currentText())
            asr = int(self.cmb_asr.currentText() or "44100")
            ach = int(self.cmb_ach.currentData() or 2)
            playlist = self.chk_playlist.isChecked()
            items = self.edt_items.text().strip()
            if self._is_youtube_url(url) and is_youtube_mix_url(url) and not playlist:
                playlist = False
                self.chk_playlist.setChecked(False)
                self.edt_items.setText("")
                url = self._normalize_single_video_url(url)
                self.edt_url.setText(url)
            # Validación de rangos de playlist (ej.: 1-5,7,10-)
            if playlist and items:
                if not is_valid_playlist_items(items):
                    QMessageBox.warning(self, self.i18n.t(self.lang, "warn_invalid_ranges"), self.i18n.t(self.lang, "warn_ranges_format"))
                    return
            tmpl = self.edt_template.text().strip() or "%(title)s.%(ext)s"
            outdir = self.edt_outdir.text().strip()
            ratelimit = int(self.spn_ratelimit.value())
            priority = int(self.cmb_priority.currentData() or 0)
            scheduled_at = 0.0
            if self.chk_schedule.isChecked():
                try:
                    scheduled_at = float(self.dt_schedule.dateTime().toSecsSinceEpoch())
                except Exception:
                    scheduled_at = 0.0
            if not os.path.isdir(outdir):
                QMessageBox.warning(self, self.i18n.t(self.lang, "warn_invalid_folder"), self.i18n.t(self.lang, "warn_folder_not_exists"))
                return None

            # Evitar duplicados en la cola: si la URL ya existe y no está en error, reutilizar la fila
            existing_row: Optional[int] = None
            for r in range(self.table.rowCount()):
                item_url = self.table.item(r, 1)
                if item_url and item_url.text().strip() == url:
                    existing_row = r
                    break
            if existing_row is not None:
                state_item = self.table.item(existing_row, 3)
                state_code = state_item.data(_STATE_ROLE) if state_item else None
                if state_code in ("queued", "downloading", "done"):
                    QMessageBox.information(self, self.i18n.t(self.lang, "duplicate_title"), self.i18n.t(self.lang, "duplicate_text"))
                    return existing_row
                elif state_code in ("error", "canceled"):
                    # Reutilizar la fila marcándola como en cola
                    self._set_state(existing_row, "queued")
                    item = self.table.item(existing_row, 0)
                    if item:
                        task: DownloadTask = item.data(Qt.ItemDataRole.UserRole)
                        if task:
                            task.canceled = False
                            task.paused = False
                    return existing_row

            row = self.table.rowCount()
            self.table.insertRow(row)

            # columns
            self.table.setItem(row, 0, QTableWidgetItem(str(row+1)))
            self._ensure_row_selector(row)
            self.table.setItem(row, 1, self._table_cell(url))
            self.table.setItem(row, 2, QTableWidgetItem(mode))
            self.table.setItem(row, 3, QTableWidgetItem(""))
            self._set_state(row, "queued")

            prog = QProgressBar()
            prog.setRange(0, 100)
            prog.setValue(0)
            self.table.setCellWidget(row, 4, prog)

            self.table.setItem(row, 5, QTableWidgetItem("–"))
            self.table.setItem(row, 6, QTableWidgetItem("–"))

            self.table.setCellWidget(row, 7, self._make_actions_widget(row))

            task = DownloadTask(
                task_id=uuid.uuid4().hex,
                url=url,
                mode=mode,
                video_format=vfmt,
                audio_format=afmt,
                audio_bitrate_kbps=abitrate,
                audio_sample_rate_hz=asr,
                audio_channels=ach,
                playlist=playlist,
                playlist_items=items,
                output_tmpl=tmpl,
                outdir=outdir,
                priority=priority,
                scheduled_at=scheduled_at,
                rate_limit_kbps=ratelimit,
                row=row
            )
            # store task object in row for later reference
            self.table.item(row, 0).setData(Qt.ItemDataRole.UserRole, task)
            self._save_settings()
            self._save_session_to_settings()
            self._refresh_row_controls(row)
            return row
        except Exception as e:
            logging.getLogger("quicktube").error("add_task error: %s", e)
            try:
                QMessageBox.critical(self, self.i18n.t(self.lang, "error"), str(e))
            except Exception:
                pass
            return None

    def start_queue(self, rows: Optional[List[int]] = None):
        # Gestor de cola con límite de concurrencia
        try:
            logging.getLogger("quicktube").debug("start_queue called rows=%s", rows)
            if rows is None:
                rows = []
                for r in range(self.table.rowCount()):
                    try:
                        state_item = self.table.item(r, 3)
                        if not state_item:
                            continue
                        if state_item.data(_STATE_ROLE) == "queued":
                            task = self._get_task(r)
                            if not task:
                                continue
                            if task.scheduled_at and task.scheduled_at > time.time():
                                continue
                            rows.append(r)
                    except Exception:
                        continue
            # Agrega a pendientes sin duplicar
            for r in rows:
                if isinstance(r, int) and r not in self._pending_rows:
                    self._pending_rows.append(r)
            # Ordenar por prioridad (descendente), luego scheduled_at, luego fila
            sort_entries = []
            for r in self._pending_rows:
                try:
                    task = self._get_task(r)
                    if task:
                        sort_entries.append((-int(task.priority), float(task.scheduled_at or 0.0), int(r)))
                    else:
                        sort_entries.append((0, 0.0, int(r)))
                except Exception:
                    sort_entries.append((0, 0.0, int(r)))
            sort_entries.sort()
            self._pending_rows = [r for _, _, r in sort_entries]
            self._start_next_if_possible()
        except Exception as e:
            logging.getLogger("quicktube").error("start_queue error: %s", e)
            try:
                QMessageBox.critical(self, self.i18n.t(self.lang, "error"), str(e))
            except Exception:
                pass

    def _start_next_if_possible(self):
        try:
            max_c = self.spn_concurrent.value()
            while len(self._active_workers) < max_c and self._pending_rows:
                row = self._pending_rows.pop(0)
                logging.getLogger("quicktube").debug("starting row=%s active=%s/%s", row, len(self._active_workers), max_c)
                state_item = self.table.item(row, 3)
                if state_item is None:
                    continue
                # Solo lanzar si está en cola
                if state_item.data(_STATE_ROLE) != "queued":
                    continue
                item0 = self.table.item(row, 0)
                if item0 is None:
                    continue
                task: DownloadTask = item0.data(Qt.ItemDataRole.UserRole)
                if not task:
                    continue
                task.canceled = False
                task.paused = False
                worker = YTDLPWorker(task)
                worker.started_task.connect(self.on_started)
                worker.progress.connect(self.on_progress)
                worker.finished_task.connect(self.on_finished)
                worker.finished_task.connect(lambda _row_signal, _success, _message, _row=row, _w=worker: self._on_worker_done(_row, _w))
                self._workers.append(worker)
                self._active_workers.append(worker)
                self._row_to_worker[row] = worker
                state_item.setText(self._state_badge("downloading"))
                state_item.setData(_STATE_ROLE, "downloading")
                worker.start()
        except Exception as e:
            logging.getLogger("quicktube").error("_start_next_if_possible error: %s", e)
            try:
                QMessageBox.critical(self, self.i18n.t(self.lang, "error"), str(e))
            except Exception:
                pass

    def _on_worker_done(self, row: int, worker: YTDLPWorker):
        if worker in self._active_workers:
            self._active_workers.remove(worker)
        if self._row_to_worker.get(row) is worker:
            self._row_to_worker.pop(row, None)
        self._start_next_if_possible()

    def cancel_row(self, row: int):
        try:
            item = self.table.item(row, 0)
            if not item:
                return
            task: DownloadTask = item.data(Qt.ItemDataRole.UserRole)
            task.canceled = True
            task.paused = False
            self._pending_rows = [r for r in self._pending_rows if r != row]
            w = self._row_to_worker.get(row)
            if w is not None:
                try:
                    w.cancel()
                    w.requestInterruption()
                    w.wait(3000)
                    if w.isRunning():
                        w.terminate()
                        w.wait(1000)
                except Exception:
                    pass
            self._set_state(row, "canceled")
            self._refresh_row_controls(row)
            try:
                QApplication.beep()
            except Exception:
                pass
        except Exception as e:
            logging.getLogger("quicktube").error("cancel_row error: %s", e)

    def cancel_all(self):
        try:
            self._pending_rows = []
            for row in range(self.table.rowCount()):
                self.cancel_row(row)
        except Exception as e:
            logging.getLogger("quicktube").error("cancel_all error: %s", e)

    def clear_finished_rows(self):
        try:
            # remove rows with Estado in {Completado, Cancelado, Error}
            rows_to_remove = []
            for row in range(self.table.rowCount()):
                state_item = self.table.item(row, 3)
                code = state_item.data(_STATE_ROLE) if state_item else None
                if code in ("done", "canceled", "error"):
                    rows_to_remove.append(row)
            for i, row in enumerate(rows_to_remove):
                self.table.removeRow(row - i)
            # renumber
            for row in range(self.table.rowCount()):
                it = self.table.item(row, 0)
                if it is None:
                    it = QTableWidgetItem()
                    self.table.setItem(row, 0, it)
                it.setText(str(row + 1))
                task = it.data(Qt.ItemDataRole.UserRole)
                if task:
                    task.row = row
                self._set_row_number(row, row + 1)
                self._refresh_row_controls(row)
            self._save_session_to_settings()
        except Exception as e:
            logging.getLogger("quicktube").error("clear_finished_rows error: %s", e)

    # --- Signals ---
    def on_started(self, row: int, title: str):
        try:
            self.table.item(row, 1).setText(title)
            self._set_state(row, "downloading")
            self._row_last_progress[row] = time.time()
            self._refresh_row_controls(row)
        except Exception as e:
            logging.getLogger("quicktube").error("on_started error: %s", e)

    def on_progress(self, row: int, percent: float, speed: float, eta: str):
        try:
            self._row_last_progress[row] = time.time()
            w = self.table.cellWidget(row, 4)
            if isinstance(w, QProgressBar):
                w.setValue(int(percent))
            self.table.setItem(row, 5, QTableWidgetItem(human_bytes(speed) if speed else "–"))
            self.table.setItem(row, 6, QTableWidgetItem(eta))
            self._save_session_to_settings()
        except Exception as e:
            logging.getLogger("quicktube").error("on_progress error: %s", e)

    def on_finished(self, row: int, success: bool, message: str):
        try:
            task = self._get_task(row)

            if message == _CANCELLED:
                if task:
                    task.canceled = True
                    task.paused = False
                self._set_state(row, "canceled")
                self._refresh_row_controls(row)
                try:
                    self._toast(self.i18n.t(self.lang, "state_canceled"))
                except Exception:
                    pass
                return

            if message == _PAUSED:
                if task:
                    task.paused = True
                    task.canceled = False
                self._set_state(row, "paused")
                self._refresh_row_controls(row)
                try:
                    self._toast(self.i18n.t(self.lang, "state_paused"))
                except Exception:
                    pass
                return

            if success:
                self._set_state(row, "done")
                if task and task.last_file:
                    tip = task.last_file
                    if task.checksum_value:
                        tip = f"{tip}\n{task.checksum_algo}:{task.checksum_value}"
                    it = self.table.item(row, 1)
                    if it:
                        it.setToolTip(tip)
                self._refresh_row_controls(row)
                try:
                    QApplication.beep()
                except Exception:
                    pass
                try:
                    title = self.table.item(row, 1).text() if self.table.item(row, 1) else ""
                    self._toast(f"{self.i18n.t(self.lang, 'state_done')}: {title}" if title else self.i18n.t(self.lang, "state_done"))
                except Exception:
                    pass
                return

            self._set_state(row, "error")
            title = self.i18n.t(self.lang, "error_row_title").format(row=row + 1)
            if message == _YTDLP_MISSING:
                body = self.i18n.t(self.lang, "err_ytdlp_missing")
            elif message == _FFMPEG_REQUIRED:
                body = self.i18n.t(self.lang, "err_ffmpeg_required")
            elif "HTTP Error 403" in message or "403: Forbidden" in message or "Forbidden" in message:
                body = self.i18n.t(self.lang, "err_youtube_403")
            elif message == _TIMEOUT:
                body = self.i18n.t(self.lang, "err_timeout")
            elif "private" in message.lower() or "unavailable" in message.lower():
                body = self.i18n.t(self.lang, "err_video_unavailable")
            elif "age-restrict" in message.lower() or "age restrict" in message.lower():
                body = self.i18n.t(self.lang, "err_age_restricted")
            elif "copyright" in message.lower():
                body = self.i18n.t(self.lang, "err_copyright")
            elif "permission" in message.lower():
                body = self.i18n.t(self.lang, "err_permission")
            elif "network" in message.lower() or "connection" in message.lower():
                body = self.i18n.t(self.lang, "err_network")
            elif "Requested format is not available" in message:
                body = self.i18n.t(self.lang, "err_format_not_available")
            elif "Signature solving failed" in message or "signature" in message.lower():
                body = self.i18n.t(self.lang, "err_signature_failed")
            elif "JavaScript runtime" in message or "js runtime" in message.lower():
                body = self.i18n.t(self.lang, "err_js_runtime")
            else:
                body = message
            QMessageBox.warning(self, title, body)
            self._refresh_row_controls(row)
            try:
                self._toast(f"{self.i18n.t(self.lang, 'state_error')}: {body}")
            except Exception:
                pass
        except Exception as e:
            logging.getLogger("quicktube").error("on_finished error row=%s: %s", row, e)
            try:
                QMessageBox.critical(self, self.i18n.t(self.lang, "error"), str(e))
            except Exception:
                pass

    def add_and_start(self):
        row = self.add_task()
        if row is not None:
            self.start_queue(rows=[row])

    def _auto_start_last_if_pref(self, row: Optional[int] = None):
        if self.chk_auto_start.isChecked():
            if row is None:
                if self.table.rowCount() > 0:
                    row = self.table.rowCount() - 1
                else:
                    return
            self.start_queue(rows=[row])

    def add_task_via_button(self):
        try:
            row = self.add_task()
            if row is not None:
                self._auto_start_last_if_pref(row)
        except Exception as e:
            logging.getLogger("quicktube").error("add_task_via_button error: %s", e)

    def retry_errors(self):
        try:
            rows = []
            for r in range(self.table.rowCount()):
                state_item = self.table.item(r, 3)
                if not state_item:
                    continue
                if state_item.data(_STATE_ROLE) == "error":
                    self._set_state(r, "queued")
                    item = self.table.item(r, 0)
                    if item:
                        task: DownloadTask = item.data(Qt.ItemDataRole.UserRole)
                        task.canceled = False
                        task.paused = False
                    rows.append(r)
            if rows:
                if self.chk_auto_start.isChecked():
                    self.start_queue(rows=rows)
        except Exception as e:
            logging.getLogger("quicktube").error("retry_errors error: %s", e)

    def _on_clipboard_toggled(self, checked: bool):
        self._clipboard_enabled = checked
        self.settings.setValue("clipboard_detection", checked)

    def on_clipboard_changed(self):
        if not self._clipboard_enabled:
            return
        text = QApplication.clipboard().text().strip()
        if text and self._is_youtube_url(text) and text != self._last_clip_checked:
            self._last_clip_checked = text
            # Notificación discreta del systray (hallazgo P1 #7)
            if self._tray is not None and self._tray.isSystemTrayAvailable():
                self._tray.showMessage(
                    self.i18n.t(self.lang, "yt_detected_title"),
                    self.i18n.t(self.lang, "yt_detected_text"),
                    QSystemTrayIcon.MessageIcon.Information,
                    5000,
                )
            self._prompt_youtube_url_action(text)

    def _is_youtube_url(self, s: str) -> bool:
        return bool(re.match(r'^https?://(www\.)?(youtube\.com|youtu\.be)/', s))

    def dragEnterEvent(self, event):
        md = event.mimeData()
        if md.hasUrls():
            for u in md.urls():
                if self._is_youtube_url(u.toString()):
                    event.acceptProposedAction()
                    return
        if md.hasText() and self._is_youtube_url(md.text()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        md = event.mimeData()
        url = None
        if md.hasUrls():
            for u in md.urls():
                s = u.toString()
                if self._is_youtube_url(s):
                    url = s
                    break
        elif md.hasText():
            s = md.text()
            if self._is_youtube_url(s):
                url = s
        if url:
            self._prompt_youtube_url_action(url)
            event.acceptProposedAction()

    def _prompt_youtube_url_action(self, url: str):
        msg = QMessageBox(self)
        msg.setWindowTitle(self.i18n.t(self.lang, "yt_detected_title"))
        msg.setText(self.i18n.t(self.lang, "yt_detected_text"))
        btn_add_video = msg.addButton(self.i18n.t(self.lang, "add_video_queue"), QMessageBox.ButtonRole.ActionRole)
        btn_add_audio = msg.addButton(self.i18n.t(self.lang, "add_audio_queue"), QMessageBox.ButtonRole.ActionRole)
        btn_download_now = msg.addButton(self.i18n.t(self.lang, "download_now_video"), QMessageBox.ButtonRole.ActionRole)
        is_playlist = ('list=' in url) or ('playlist' in url)
        btn_add_playlist = None
        btn_download_playlist_now = None
        if is_playlist:
            btn_add_playlist = msg.addButton(self.i18n.t(self.lang, "add_playlist_queue"), QMessageBox.ButtonRole.ActionRole)
            btn_download_playlist_now = msg.addButton(self.i18n.t(self.lang, "download_playlist_now"), QMessageBox.ButtonRole.ActionRole)
        msg.addButton(QMessageBox.StandardButton.Cancel)
        msg.exec()

        clicked = msg.clickedButton()
        if clicked == btn_add_video:
            self.cmb_mode.setCurrentText("video")
            self.chk_playlist.setChecked(False)
            self.edt_items.setText("")
            self.edt_url.setText(self._normalize_single_video_url(url))
            r = self.add_task()
            if r is not None:
                self._auto_start_last_if_pref(r)
        elif clicked == btn_add_audio:
            self.cmb_mode.setCurrentText("audio")
            self.chk_playlist.setChecked(False)
            self.edt_items.setText("")
            self.edt_url.setText(self._normalize_single_video_url(url))
            r = self.add_task()
            if r is not None:
                self._auto_start_last_if_pref(r)
        elif clicked == btn_download_now:
            self.cmb_mode.setCurrentText("video")
            self.chk_playlist.setChecked(False)
            self.edt_items.setText("")
            self.edt_url.setText(self._normalize_single_video_url(url))
            r = self.add_task()
            if r is not None:
                self.start_queue(rows=[r])
        elif is_playlist and clicked == btn_add_playlist:
            self.cmb_mode.setCurrentText("video")
            self.chk_playlist.setChecked(True)
            self.edt_url.setText(url)
            r = self.add_task()
            if r is not None:
                self._auto_start_last_if_pref(r)
        elif is_playlist and clicked == btn_download_playlist_now:
            self.cmb_mode.setCurrentText("video")
            self.chk_playlist.setChecked(True)
            self.edt_url.setText(url)
            r = self.add_task()
            if r is not None:
                self.start_queue(rows=[r])
        else:
            pass

    def _normalize_single_video_url(self, url: str) -> str:
        try:
            m = re.search(r"[?&]v=([A-Za-z0-9_-]{6,})", url)
            if m:
                return f"https://www.youtube.com/watch?v={m.group(1)}"
            m = re.search(r"youtu\.be/([A-Za-z0-9_-]{6,})", url)
            if m:
                return f"https://www.youtube.com/watch?v={m.group(1)}"
        except Exception:
            pass
        return url


# -----------------------------
# Entry point
# -----------------------------

def main():
    _setup_logging()
    logging.getLogger("quicktube").info("Starting app; debug=%s; log=%s", _DEBUG, _LOG_PATH)
    try:
        print(f"QuickTube: log={_LOG_PATH} debug={_DEBUG}", flush=True)
        if not _DEBUG:
            print("QuickTube: para más logs: set QUICKTUBE_DEBUG=1", flush=True)
    except Exception:
        pass
    # Fijar AppUserModelID para que Windows muestre el icono correcto en la barra de tareas
    try:
        import ctypes  # type: ignore
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NairaStudio.QuickTube")
    except Exception:
        pass

    app = QApplication(sys.argv)

    # --- Verificación de licencia NAIRA STUDIO ---
    # Clave pública del servidor de licencias (license.naira-studio.com).
    # En producción sobrescribir con NAIRA_LICENSE_PUBLIC_KEY del entorno.
    NAIRA_LICENSE_PUBLIC_KEY = os.environ.get(
        "NAIRA_LICENSE_PUBLIC_KEY",
        "p_4KMgnq4SmrbU5K_zO6I3YJ5Q4yTIUV6evG9wWX590",
    )
    from license_dialog import ensure_licensed

    if not ensure_licensed(
        app,
        product="naira-quicktube",
        app_version="0.0.1",
        public_key=NAIRA_LICENSE_PUBLIC_KEY,
    ):
        # Usuario canceló o no hay licencia válida: salir sin mostrar ventana
        sys.exit(1)

    # Establecer icono de la aplicación y ventana (funciona en exe empaquetado y en dev)
    try:
        base_dir = getattr(sys, '_MEIPASS', os.path.dirname(__file__))
        icon_path = os.path.join(base_dir, 'assets', 'QuickTube.ico')
        if not os.path.exists(icon_path):
            icon_path = os.path.join(base_dir, 'assets', 'QuickTube.ico')
        if os.path.exists(icon_path):
            app.setWindowIcon(QIcon(icon_path))
    except Exception:
        pass

    win = MainWindow()
    try:
        # También lo aplicamos a la ventana principal
        if 'icon_path' in locals() and os.path.exists(icon_path):
            win.setWindowIcon(QIcon(icon_path))
    except Exception:
        pass
    win.show()

    # Tips si falta ffmpeg
    if not has_ffmpeg():
        QMessageBox.information(win, win.i18n.t(win.lang, "recommend"), win.i18n.t(win.lang, "no_ffmpeg_tip"))

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
