import os
import sys
import re
import subprocess
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from tkinterdnd2 import DND_FILES, TkinterDnD
import tempfile
import datetime
import unicodedata
import json
import shutil
import stat
import zipfile
import threading

# ═══════════════════════════════════════════════════════════
#  CONFIGURATION
# ═══════════════════════════════════════════════════════════

APP_DIR = os.path.dirname(sys.executable if getattr(sys, 'frozen', False) else __file__)
DEPS_DIR = os.path.join(APP_DIR, "deps")
CONFIG_FILE = os.path.join(APP_DIR, "config.json")
INSTALL_LOG = os.path.join(APP_DIR, "install_log.txt")

PYTHON_VERSION = "3.11.9"
PYTHON_EMBED_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip"
GET_PIP_URL = "https://bootstrap.pypa.io/get-pip.py"
FFMPEG_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
YTDLP_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"

TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"
TORCH_CUDA_INDEX = "https://download.pytorch.org/whl/cu121"

# Modèle Demucs : htdemucs = haute qualité, NON quantized (aucune compilation, pas de diffq)
DEMUCS_MODEL = "htdemucs"

# ── Palette de couleurs ──
C_BG = "#1e1f26"
C_PANEL = "#282a36"
C_PANEL2 = "#2d2f3d"
C_ACCENT = "#7c5cff"
C_ACCENT_HOVER = "#8f73ff"
C_TEXT = "#e8e8ef"
C_MUTED = "#9a9ab0"
C_BORDER = "#3a3c4d"
C_OK = "#3ddc97"
C_ENTRY = "#1a1b22"


# ═══════════════════════════════════════════════════════════
#  LOG D'INSTALLATION (horodaté)
# ═══════════════════════════════════════════════════════════

def install_log(msg):
    """Écrit une ligne horodatée dans install_log.txt (à côté de l'EXE)."""
    try:
        line = f"[{datetime.datetime.now():%H:%M:%S}] {msg}\n"
        with open(INSTALL_LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════
#  CONFIG / SAUVEGARDE / ICÔNE
# ═══════════════════════════════════════════════════════════

def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"installed": False}
    return {"installed": False}


def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f)


def resource_path(relative):
    """Chemin réel d'un fichier, qu'on soit en .py ou en .exe PyInstaller."""
    base = getattr(sys, "_MEIPASS", APP_DIR)   # _MEIPASS = dossier temporaire de l'EXE
    return os.path.join(base, relative)


def set_window_icon(window):
    """Applique app.ico (embarqué dans l'EXE) ; retire la plume si absent."""
    ico = resource_path("app.ico")
    try:
        if os.path.exists(ico):
            window.iconbitmap(ico)
        else:
            empty = os.path.join(tempfile.gettempdir(), "_empty_pws.ico")
            if not os.path.exists(empty):
                data = (b'\x00\x00\x01\x00\x01\x00\x01\x01\x00\x00\x01\x00\x20\x00'
                        b'\x30\x00\x00\x00\x16\x00\x00\x00'
                        b'(\x00\x00\x00\x01\x00\x00\x00\x02\x00\x00\x00'
                        b'\x01\x00\x20\x00\x00\x00\x00\x00\x04\x00\x00\x00'
                        b'\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00'
                        b'\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00')
                with open(empty, "wb") as f:
                    f.write(data)
            window.iconbitmap(default=empty)
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════
#  DÉTECTION GPU
# ═══════════════════════════════════════════════════════════

def _find_nvidia_smi():
    """Retourne le chemin de nvidia-smi.exe, ou None."""
    import glob
    # 1) Dans le PATH
    found = shutil.which("nvidia-smi")
    if found:
        return found
    # 2) Emplacements connus
    candidates = [
        os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                     "NVIDIA Corporation", "NVSMI", "nvidia-smi.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                     "NVIDIA Corporation", "Nsight System", "nvidia-smi.exe"),
    ]
    candidates += glob.glob(os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                                         "NVIDIA Corporation", "*", "nvidia-smi.exe"))
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def _gpu_via_wmi():
    """Détecte un GPU NVIDIA via WMI (PowerShell). Retourne (nom, vram_mb) ou (None, 0)."""
    ps = ("$c = Get-CimInstance Win32_VideoController | "
          "Where-Object { $_.Name -match 'NVIDIA|GeForce|RTX|Quadro|Tesla|TITAN' } | "
          "Select-Object -First 1; "
          "if ($c) { Write-Output ($c.Name + '|' + [math]::Round($c.AdapterRAM/1MB)) }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True, text=True,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)
        out = r.stdout.strip()
        if "|" in out:
            name, ram = out.split("|", 1)
            try:
                vram = int(float(ram))
            except ValueError:
                vram = 0
            return name.strip(), vram
    except Exception:
        pass
    return None, 0


def has_nvidia_gpu():
    smi = _find_nvidia_smi()
    if smi:
        try:
            result = subprocess.run(
                [smi, "--query-gpu=name", "--format=csv,noheader"],
                capture_output=True, text=True, timeout=8,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            if result.returncode == 0 and result.stdout.strip():
                return True, result.stdout.strip().split("\n")[0]
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass
    # Repli WMI (fonctionne même sans nvidia-smi / sans console)
    name, _ = _gpu_via_wmi()
    if name:
        return True, name
    return False, None


def has_enough_vram(min_mb=4096):
    smi = _find_nvidia_smi()
    if smi:
        try:
            result = subprocess.run(
                [smi, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=8,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            if result.returncode == 0:
                vram_mb = int(result.stdout.strip().split("\n")[0])
                return vram_mb >= min_mb, vram_mb
        except (FileNotFoundError, subprocess.TimeoutExpired, ValueError):
            pass
    # Repli WMI
    _, vram = _gpu_via_wmi()
    if vram > 0:
        return vram >= min_mb, vram
    return False, 0


# ═══════════════════════════════════════════════════════════
#  BOOTSTRAP : installation complète
# ═══════════════════════════════════════════════════════════

def _iter_curl_progress(stream):
    """Extrait les pourcentages du flux stderr de curl (ex: '###  42.3%')."""
    buf = ""
    while True:
        ch = stream.read(1)
        if not ch:
            break
        if ch in ("\r", "\n"):
            m = re.search(r"(\d+(?:\.\d+)?)%", buf)
            if m:
                yield int(float(m.group(1)))
            buf = ""
        else:
            buf += ch


def download_file(url, dest, progress_callback=None):
    """Téléchargement via curl.exe (rapide, progression réelle sur stderr)."""
    if progress_callback:
        progress_callback(0)

    proc = subprocess.Popen(
        ["curl.exe", "-L", "-o", dest, "--ssl-no-revoke", "--fail", url],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW, text=True
    )
    last = -1
    for pct in _iter_curl_progress(proc.stderr):
        if pct != last and progress_callback:
            progress_callback(pct)
            last = pct
    proc.wait()

    ok = proc.returncode == 0 and os.path.exists(dest) and os.path.getsize(dest) > 0
    if not ok:
        # Repli si curl indisponible
        ps2 = ("[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; "
               f"Invoke-WebRequest -Uri '{url}' -OutFile '{dest}' -UseBasicParsing")
        r2 = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps2],
                            capture_output=True, text=True,
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=1800)
        if r2.returncode != 0 or not os.path.exists(dest) or os.path.getsize(dest) == 0:
            raise RuntimeError(f"Échec téléchargement {url} (curl code {proc.returncode})")

    if progress_callback:
        progress_callback(100)


def extract_zip(zip_path, dest):
    with zipfile.ZipFile(zip_path, 'r') as z:
        z.extractall(dest)


def get_python_embed_dir():
    return os.path.join(DEPS_DIR, "python")


def get_python_exe():
    return os.path.join(get_python_embed_dir(), "python.exe")


def setup_python_embed(progress_callback):
    py_dir = get_python_embed_dir()
    py_exe = get_python_exe()
    if os.path.exists(py_exe):
        return

    progress_callback(("Python", 0))
    tmp_zip = os.path.join(DEPS_DIR, "python_embed.zip")
    download_file(PYTHON_EMBED_URL, tmp_zip, lambda p: progress_callback(("Python", p)))
    os.makedirs(py_dir, exist_ok=True)
    extract_zip(tmp_zip, py_dir)
    os.remove(tmp_zip)

    pth_file = None
    for f in os.listdir(py_dir):
        if f.endswith("._pth"):
            pth_file = os.path.join(py_dir, f)
            break
    if pth_file:
        with open(pth_file, "r") as f:
            content = f.read()
        content = content.replace("#import site", "import site")
        if "Lib\\site-packages" not in content:
            content = "Lib\\site-packages\n" + content
        with open(pth_file, "w") as f:
            f.write(content)

    progress_callback("Installation de pip...")
    get_pip_path = os.path.join(py_dir, "get-pip.py")
    download_file(GET_PIP_URL, get_pip_path)
    subprocess.run([py_exe, get_pip_path, "--no-warn-script-location"],
                   check=True, capture_output=True, text=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    os.remove(get_pip_path)


def install_torch(progress_callback, use_cuda=False):
    py = get_python_exe()
    index = TORCH_CUDA_INDEX if use_cuda else TORCH_CPU_INDEX
    progress_callback("Installation de PyTorch (long, 2 à 5 min)...")
    cmd = [py, "-m", "pip", "install", "--no-cache-dir",
           "--trusted-host", "pypi.org",
           "--trusted-host", "files.pythonhosted.org",
           "--trusted-host", "download.pytorch.org",
           "--index-url", index,
           "--extra-index-url", "https://pypi.org/simple/",
           "torch", "torchaudio"]
    result = subprocess.run(cmd, capture_output=True, text=True,
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=3600)
    if result.returncode != 0:
        install_log("ECHEC PyTorch : " + (result.stderr[:800] if result.stderr else "inconnu"))
        raise RuntimeError(f"Échec PyTorch :\n{result.stderr[:1000]}")


def install_demucs(progress_callback):
    """Installe demucs (htdemucs, non quantized) : aucune compilation requise."""
    py = get_python_exe()
    progress_callback("Installation de Demucs...")

    cmd = [py, "-m", "pip", "install", "--no-cache-dir",
           "--only-binary=:all:",
           "--trusted-host", "pypi.org",
           "--trusted-host", "files.pythonhosted.org",
           "demucs", "soundfile"]
    result = subprocess.run(cmd, capture_output=True, text=True,
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=1800)
    if result.returncode == 0:
        return

    # Repli : autoriser la compilation pour les rares paquets source-only restants
    install_log("Repli Demucs : --only-binary a échoué, tentative --prefer-binary")
    cmd2 = [py, "-m", "pip", "install", "--no-cache-dir",
            "--prefer-binary",
            "--trusted-host", "pypi.org",
            "--trusted-host", "files.pythonhosted.org",
            "demucs", "soundfile"]
    r2 = subprocess.run(cmd2, capture_output=True, text=True,
                        creationflags=subprocess.CREATE_NO_WINDOW, timeout=1800)
    if r2.returncode != 0:
        install_log("ECHEC Demucs : " + (r2.stderr[:1200] if r2.stderr else "inconnu"))
        raise RuntimeError(
            "Échec Demucs.\n\n" + (r2.stderr[:1200] if r2.stderr else result.stderr[:1200]))


def install_ffmpeg(progress_callback):
    ffmpeg_dir = os.path.join(DEPS_DIR, "ffmpeg")
    ffmpeg_exe = os.path.join(ffmpeg_dir, "bin", "ffmpeg.exe")
    if os.path.exists(ffmpeg_exe):
        return
    progress_callback(("FFmpeg", 0))
    tmp = os.path.join(DEPS_DIR, "ffmpeg.zip")
    download_file(FFMPEG_URL, tmp, lambda p: progress_callback(("FFmpeg", p)))
    extract_zip(tmp, ffmpeg_dir)
    os.remove(tmp)
    for item in os.listdir(ffmpeg_dir):
        item_path = os.path.join(ffmpeg_dir, item)
        if os.path.isdir(item_path) and "ffmpeg" in item.lower():
            for sub in os.listdir(item_path):
                shutil.move(os.path.join(item_path, sub), os.path.join(ffmpeg_dir, sub))
            os.rmdir(item_path)
            break


def install_ytdlp(progress_callback):
    ytdlp_dir = os.path.join(DEPS_DIR, "yt-dlp")
    ytdlp_exe = os.path.join(ytdlp_dir, "yt-dlp.exe")
    if os.path.exists(ytdlp_exe):
        return
    progress_callback(("yt-dlp", 0))
    os.makedirs(ytdlp_dir, exist_ok=True)
    download_file(YTDLP_URL, ytdlp_exe, lambda p: progress_callback(("yt-dlp", p)))

VC_REDIST_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"

def install_vcredist(progress_callback):
    """Installe le Visual C++ Redistributable (requis par PyTorch)."""
    # Détection : si msvcp140.dll est déjà dans System32, inutile de le réinstaller
    if os.path.exists(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                                   "System32", "msvcp140.dll")):
        install_log("VC++ Redistributable déjà présent - skip")
        return

    progress_callback("Installation du Visual C++ Redistributable...")
    tmp = os.path.join(DEPS_DIR, "vc_redist.x64.exe")
    download_file(VC_REDIST_URL, tmp)
    result = subprocess.run(
        [tmp, "/install", "/quiet", "/norestart"],   # installation 100 % silencieuse
        capture_output=True, text=True,
        creationflags=subprocess.CREATE_NO_WINDOW, timeout=600
    )
    try:
        os.remove(tmp)
    except OSError:
        pass
    # 0 = installé, 1638/1641 = déjà installé ou redémarrage requis => OK
    if result.returncode not in (0, 1638, 1641, 3010):
        raise RuntimeError(f"Échec VC++ Redistributable (code {result.returncode})")

def full_install(progress_callback, use_cuda=False):
    os.makedirs(DEPS_DIR, exist_ok=True)
    install_log(f"=== Début install. GPU={use_cuda} ===")

    install_log("DEBUT Python embeddable")
    setup_python_embed(progress_callback)
    install_log("OK Python embeddable")

    install_log("DEBUT FFmpeg")
    install_ffmpeg(progress_callback)
    install_log("OK FFmpeg")

    install_log("DEBUT yt-dlp")
    install_ytdlp(progress_callback)
    install_log("OK yt-dlp")

    install_log("DEBUT VC++ Redistributable")
    install_vcredist(progress_callback)        # ← NOUVEAU (avant PyTorch)
    install_log("OK VC++ Redistributable")

    install_log("DEBUT PyTorch")
    install_torch(progress_callback, use_cuda=use_cuda)
    install_log("OK PyTorch")

    install_log("DEBUT Demucs")
    install_demucs(progress_callback)
    install_log("OK Demucs")

    save_config({"installed": True, "version": "1.0",
                 "cuda": use_cuda, "python_version": PYTHON_VERSION})
    install_log("=== Fin install OK ===")


# ═══════════════════════════════════════════════════════════
#  CHEMINS DES EXÉCUTABLES
# ═══════════════════════════════════════════════════════════

def get_paths():
    return {
        "ffmpeg": os.path.join(DEPS_DIR, "ffmpeg", "bin", "ffmpeg.exe"),
        "ffmpeg_dir": os.path.join(DEPS_DIR, "ffmpeg", "bin"),
        "yt-dlp": os.path.join(DEPS_DIR, "yt-dlp", "yt-dlp.exe"),
        "python_demucs": get_python_exe(),
    }


# ═══════════════════════════════════════════════════════════
#  UTILITAIRES
# ═══════════════════════════════════════════════════════════

def force_delete_folder(path):
    if not os.path.exists(path):
        return
    def remove_readonly(func, p, exc):
        try:
            os.chmod(p, stat.S_IWRITE)
        except OSError:
            pass
        func(p)
    shutil.rmtree(path, onerror=remove_readonly)


def write_log(log_path, content):
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(content + "\n")


def run(cmd, log_path):
    write_log(log_path, f"[CMD] {' '.join(cmd)}")
    try:
        result = subprocess.run(
            cmd, check=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            creationflags=subprocess.CREATE_NO_WINDOW   # ← supprime la fenêtre noire
        )
        if result.stdout:
            write_log(log_path, "[STDOUT] " + result.stdout[-3000:])
        if result.stderr:
            write_log(log_path, "[STDERR] " + result.stderr[-3000:])
    except subprocess.CalledProcessError as e:
        write_log(log_path, f"[ERROR] {e.stderr}")
        raise

def update_ytdlp(ytdlp):
    """Met à jour yt-dlp en silence (best-effort). N'interrompt jamais le traitement."""
    try:
        subprocess.run([ytdlp, "--update"],
                       capture_output=True, text=True,
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=120)
    except Exception:
        pass

def get_youtube_title(url, ytdlp, log_path):
    try:
        result = subprocess.run([ytdlp, "--print", "title", "--skip-download", url],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                creationflags=subprocess.CREATE_NO_WINDOW 
                                )
        title = result.stdout.strip() or "video"
        write_log(log_path, f"[INFO] Titre: {title}")
        return title
    except Exception as e:
        write_log(log_path, f"[WARN] Titre indisponible: {e}")
        return "video"


def normalize_filename(name, underscores=False):
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = "".join(c if c.isalnum() or c in "-_ " else "_" for c in name)
    if underscores:
        name = name.replace(" ", "_")
    return name.strip("_")


# ═══════════════════════════════════════════════════════════
#  TRAITEMENT AUDIO
# ═══════════════════════════════════════════════════════════

def extract_audio(input_path, output_path, ffmpeg, log):
    run([ffmpeg, "-y", "-i", input_path, "-vn", "-ac", "2", "-ar", "44100",
         "-sample_fmt", "s16", output_path], log)


def pitch_shift(input_wav, output_wav, semitones, ffmpeg, log):
    factor = 2 ** (semitones / 12)
    tempo_correction = 1.0 / factor
    if tempo_correction < 0.5 or tempo_correction > 2.0:
        half = tempo_correction ** 0.5
        filter_str = f"asetrate=44100*{factor:.6f},aresample=44100,atempo={half:.6f},atempo={half:.6f}"
    else:
        filter_str = f"asetrate=44100*{factor:.6f},aresample=44100,atempo={tempo_correction:.6f}"
    run([ffmpeg, "-y", "-i", input_wav, "-af", filter_str, output_wav], log)


def change_tempo(input_wav, output_mp3, factor, ffmpeg, log):
    run([ffmpeg, "-y", "-i", input_wav, "-af", f"atempo={factor}",
         "-codec:a", "libmp3lame", "-b:a", "320k", output_mp3], log)


def separate_stems(input_wav, output_dir, python_demucs, log):
    run([python_demucs, "-m", "demucs", "-n", DEMUCS_MODEL,
         "-o", output_dir, "--mp3", input_wav], log)


def mix_tracks(inputs, output, ffmpeg, log):
    filter_complex = f"amix=inputs={len(inputs)}:normalize=0:duration=longest"
    run([ffmpeg, "-y", *sum([["-i", x] for x in inputs], []),
         "-filter_complex", filter_complex,
         "-codec:a", "libmp3lame", "-b:a", "320k", output], log)


def find_stem(stems_dir, name):
    for ext in [".mp3", ".wav", ".flac"]:
        path = os.path.join(stems_dir, name + ext)
        if os.path.exists(path):
            return path
    return None


def create_backing_tracks(stems_dir, base, export_dir, semitones, ffmpeg, log, options):
    v = find_stem(stems_dir, "vocals")
    b = find_stem(stems_dir, "bass")
    d = find_stem(stems_dir, "drums")
    o = find_stem(stems_dir, "other")

    backings_dir = os.path.join(export_dir, "BackingsTracks")
    os.makedirs(backings_dir, exist_ok=True)

    tracks = {
        "Sans_Guitare": ([v, b, d], options["Sans_Guitare"]),
        "Sans_Voix": ([b, d, o], options["Sans_Voix"]),
        "Sans_Batterie": ([v, b, o], options["Sans_Batterie"]),
        "Sans_Basse": ([v, d, o], options["Sans_Basse"]),
        "Sans_Voix_Et_Sans_Guitare": ([b, d], options["Sans_Voix_Et_Sans_Guitare"]),
    }
    for name, (stems, enabled) in tracks.items():
        stems = [s for s in stems if s and os.path.exists(s)]
        if enabled and len(stems) >= 2:
            suffix = f"_{semitones:+d}" if semitones else ""   # ← "" quand semitones == 0
            out = os.path.join(backings_dir, f"{base}_{name}{suffix}.mp3")
            mix_tracks(stems, out, ffmpeg, log)


# ═══════════════════════════════════════════════════════════
#  PIPELINE PRINCIPAL
# ═══════════════════════════════════════════════════════════

def process(input_path, semitones, export_dir, separate,
            rename_auto, rename_underscores,
            backing_options, tempo_options, log_path, gui):
    try:
        paths = get_paths()
        ffmpeg = paths["ffmpeg"]
        ffmpeg_dir = paths["ffmpeg_dir"]
        ytdlp = paths["yt-dlp"]
        py_demucs = paths["python_demucs"]
        
        update_ytdlp(ytdlp)
        
        write_log(log_path, "=== START PROCESS ===")
        is_youtube = input_path.startswith("http")

        if is_youtube:
            title = get_youtube_title(input_path, ytdlp, log_path)
            clean_title = normalize_filename(title, rename_underscores)
            temp_video = os.path.join(tempfile.gettempdir(), clean_title + ".mp4")
            run([ytdlp, "-f", "bestaudio/best", "-x", "--audio-format", "mp3",
                 "--audio-quality", "0", "--ffmpeg-location", ffmpeg_dir, "-o", temp_video + ".%(ext)s",
                 "--no-mtime", "--restrict-filenames", "--no-overwrites",
                 input_path], log_path)
            downloaded = temp_video + ".mp3"
            if not os.path.exists(downloaded):
                write_log(log_path, "[FATAL] Téléchargement échoué.")
                gui.root.after(0, lambda: show_log_window(log_path))
                return
            audio_path = os.path.join(export_dir, clean_title + ".mp3")
            shutil.move(downloaded, audio_path)
            input_path = audio_path
            base_name = clean_title if rename_auto else os.path.splitext(os.path.basename(audio_path))[0]
        else:
            base_name = os.path.splitext(os.path.basename(input_path))[0]

        temp = tempfile.mkdtemp()
        wav_orig = os.path.join(temp, f"{base_name}_orig.wav")
        wav_shift = os.path.join(temp, f"{base_name}_modif.wav")

        extract_audio(input_path, wav_orig, ffmpeg, log_path)
        do_shift = (semitones != 0)
        if do_shift:
            pitch_shift(wav_orig, wav_shift, semitones, ffmpeg, log_path)

        mp3_orig = os.path.join(export_dir, f"{base_name}_original.mp3")
        run([ffmpeg, "-y", "-i", wav_orig, "-codec:a", "libmp3lame", "-b:a", "320k", mp3_orig], log_path)

        if do_shift:
            mp3_shift = os.path.join(export_dir, f"{base_name}_modif_{semitones:+d}.mp3")
            run([ffmpeg, "-y", "-i", wav_shift, "-codec:a", "libmp3lame", "-b:a", "320k", mp3_shift], log_path)

        for factor, enabled in tempo_options.items():
            if not enabled:
                continue
            pct = int(factor * 100)
            out_t = os.path.join(export_dir, f"{base_name}_tempo_{pct}pct.mp3")
            change_tempo(wav_orig, out_t, factor, ffmpeg, log_path)
            if do_shift:
                out_ts = os.path.join(export_dir, f"{base_name}_modif_{semitones:+d}_tempo_{pct}pct.mp3")
                change_tempo(wav_shift, out_ts, factor, ffmpeg, log_path)

        if separate:
            stems_root = os.path.join(export_dir, "PistesSeparees")
            os.makedirs(stems_root, exist_ok=True)
            separate_stems(wav_orig, stems_root, py_demucs, log_path)
            demucs_out = os.path.join(stems_root, DEMUCS_MODEL, base_name + "_orig")
            stems_orig = os.path.join(stems_root, base_name + "_orig")
            if os.path.exists(demucs_out):
                os.rename(demucs_out, stems_orig)
            if do_shift:
                separate_stems(wav_shift, stems_root, py_demucs, log_path)
                demucs_out_s = os.path.join(stems_root, DEMUCS_MODEL, base_name + "_modif")
                stems_shift = os.path.join(stems_root, base_name + "_modif")
                if os.path.exists(demucs_out_s):
                    os.rename(demucs_out_s, stems_shift)
                create_backing_tracks(stems_shift, base_name, export_dir, semitones, ffmpeg, log_path, backing_options)
            create_backing_tracks(stems_orig, base_name, export_dir, 0, ffmpeg, log_path, backing_options)
            force_delete_folder(os.path.join(stems_root, DEMUCS_MODEL))

        force_delete_folder(temp)
        write_log(log_path, "=== END PROCESS ===")
        gui.root.after(0, lambda: messagebox.showinfo("Terminé", "Traitement terminé."))

    except Exception as e:
        write_log(log_path, f"[FATAL] {e}")
        gui.root.after(0, lambda: show_log_window(log_path))


def show_log_window(log_path):
    win = tk.Toplevel()
    win.title("Logs")
    win.geometry("900x600")
    win.configure(bg=C_BG)
    set_window_icon(win)
    txt = scrolledtext.ScrolledText(win, width=110, height=40, font=("Consolas", 9),
                                    bg=C_ENTRY, fg=C_TEXT, insertbackground=C_TEXT)
    txt.pack(fill="both", expand=True, padx=5, pady=5)
    with open(log_path, "r", encoding="utf-8") as f:
        txt.insert("1.0", f.read())
    txt.tag_configure("error", foreground="#ff6b6b")


# ═══════════════════════════════════════════════════════════
#  THÈME COMMUN
# ═══════════════════════════════════════════════════════════

def apply_theme():
    style = ttk.Style()
    style.theme_use("clam")

    style.configure(".", background=C_BG, foreground=C_TEXT, fieldbackground=C_ENTRY,
                    bordercolor=C_BORDER, font=("Segoe UI", 9))
    style.configure("TFrame", background=C_BG)
    style.configure("Panel.TFrame", background=C_PANEL)
    style.configure("TLabel", background=C_BG, foreground=C_TEXT, font=("Segoe UI", 9))
    style.configure("Muted.TLabel", background=C_BG, foreground=C_MUTED, font=("Segoe UI", 8))
    style.configure("TLabelframe", background=C_PANEL, foreground=C_TEXT,
                    bordercolor=C_BORDER, relief="flat", borderwidth=1)
    style.configure("TLabelframe.Label", background=C_PANEL, foreground=C_ACCENT,
                    font=("Segoe UI", 9, "bold"))
    style.configure("TCheckbutton", background=C_PANEL, foreground=C_TEXT, font=("Segoe UI", 9))
    style.map("TCheckbutton", background=[("active", C_PANEL)], foreground=[("selected", C_ACCENT)])
    style.configure("TSpinbox", background=C_ENTRY, foreground=C_TEXT, fieldbackground=C_ENTRY,
                    bordercolor=C_BORDER, arrowcolor=C_TEXT, insertbackground=C_TEXT)
    style.configure("Accent.TButton", background=C_ACCENT, foreground="#ffffff",
                    bordercolor=C_ACCENT, focusthickness=0, font=("Segoe UI", 10, "bold"),
                    padding=(14, 9))
    style.map("Accent.TButton", background=[("active", C_ACCENT_HOVER), ("disabled", C_BORDER)],
              foreground=[("disabled", C_MUTED)])
    style.configure("TButton", background=C_PANEL2, foreground=C_TEXT, bordercolor=C_BORDER,
                    focusthickness=0, font=("Segoe UI", 9), padding=(10, 5))
    style.map("TButton", background=[("active", C_ACCENT)], foreground=[("active", "#ffffff")])
    style.configure("TEntry", fieldbackground=C_ENTRY, foreground=C_TEXT,
                    insertbackground=C_TEXT, bordercolor=C_BORDER)
    style.configure("Horizontal.TProgressbar", background=C_ACCENT, troughcolor=C_PANEL2,
                    bordercolor=C_BORDER, lightcolor=C_ACCENT, darkcolor=C_ACCENT)


# ═══════════════════════════════════════════════════════════
#  FENÊTRE D'INSTALLATION
# ═══════════════════════════════════════════════════════════

class InstallWindow:
    def __init__(self, root):
        self.root = root
        self._running = False
        root.title("Première configuration de PlayWithStems")
        root.geometry("520x320")
        root.resizable(False, False)
        root.configure(bg=C_BG)
        apply_theme()
        set_window_icon(root)

        ttk.Label(root, text="🎵  PlayWithStems", font=("Segoe UI", 16, "bold"),
                  foreground=C_ACCENT).pack(pady=(22, 2))
        ttk.Label(root, text="Installation des composants nécessaires",
                  style="Muted.TLabel").pack()

        self.has_gpu, self.gpu_name = has_nvidia_gpu()
        gpu_ok, vram = has_enough_vram(4096)
        if self.has_gpu and gpu_ok:
            gpu_text = f"🖥️  GPU détecté : {self.gpu_name} ({vram} Mo VRAM)"
        elif self.has_gpu:
            gpu_text = f"🖥️  GPU détecté mais VRAM insuffisante ({vram} Mo)"
        else:
            gpu_text = "🖥️  Aucun GPU NVIDIA détecté"
        ttk.Label(root, text=gpu_text, foreground=C_OK).pack(pady=(12, 4))

        self.cuda_var = tk.BooleanVar(value=(self.has_gpu and gpu_ok))
        ttk.Checkbutton(root, text="Utiliser l'accélération GPU (plus rapide, ~2,5 Go)",
                        variable=self.cuda_var).pack()
        ttk.Label(root, text="CPU : ~300 Mo   |   GPU : ~2,8 Go",
                  style="Muted.TLabel").pack(pady=(2, 8))

        self.status_var = tk.StringVar(value="Prêt à installer")
        ttk.Label(root, textvariable=self.status_var).pack(pady=4)

        self.progress = ttk.Progressbar(root, length=420, mode="determinate")
        self.progress.pack(pady=2)

        self.btn = ttk.Button(root, text="🚀  Installer PlayWithStems", style="Accent.TButton",
                              command=self.start_install)
        self.btn.pack(pady=14)

    def start_install(self):
        if self._running:
            return
        self._running = True
        self.btn.configure(state="disabled", text="⏳  Installation en cours...")
        use_cuda = self.cuda_var.get()
        threading.Thread(target=self._install, args=(use_cuda,), daemon=True).start()

    def _animate(self):
        if self.progress.cget("mode") == "indeterminate":
            self.progress.step(2)
            self.root.after(80, self._animate)

    def _install(self, use_cuda):
        def callback(msg):
            if isinstance(msg, tuple):
                label, pct = msg
                self.root.after(0, lambda: self.progress.configure(mode="determinate"))
                self.root.after(0, lambda: self.status_var.set(f"{label} : {pct}%"))
                self.root.after(0, lambda: self.progress.configure(value=pct))
            else:
                self.root.after(0, lambda: self.status_var.set(str(msg)))
                self.root.after(0, lambda: self.progress.configure(mode="indeterminate"))
                self.root.after(0, self._animate)

        try:
            full_install(callback, use_cuda=use_cuda)
            self.root.after(0, self._launch_app)
        except Exception as e:
            install_log(f"ECHEC GLOBALE : {e}")
            self.root.after(0, lambda: self._enable_button())
            self.root.after(0, lambda: messagebox.showerror(
                "Erreur d'installation",
                f"Impossible d'installer les composants :\n\n{e}\n\n"
                "Vérifiez votre connexion internet.\n"
                "Consultez install_log.txt pour le détail.\n"
                "Si le problème persiste, supprimez le dossier 'deps' et relancez."
            ))

    def _launch_app(self):
        # On réutilise le même root : pas de recréation Tk fragile
        for w in self.root.winfo_children():
            w.destroy()
        self.root.title("Play With Stems")
        self.root.geometry("920x560")
        self.root.minsize(840, 480)
        App(root=self.root)

    def _enable_button(self):
        self._running = False
        self.progress.configure(mode="determinate", value=0)
        self.btn.configure(state="normal", text="🚀  Installer PlayWithStems")


# ═══════════════════════════════════════════════════════════
#  INTERFACE PRINCIPALE
# ═══════════════════════════════════════════════════════════

class App:
    def __init__(self, root=None):
        self.root = root if root is not None else TkinterDnD.Tk()
        self.root.title("Play With Stems")
        self.root.geometry("920x560")
        self.root.minsize(840, 480)
        self.root.configure(bg=C_BG)
        apply_theme()
        set_window_icon(self.root)

        header = tk.Frame(self.root, bg=C_PANEL, height=46)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)
        tk.Label(header, text="🎵  Play With Stems", bg=C_PANEL, fg=C_ACCENT,
                 font=("Segoe UI", 13, "bold")).pack(side="left", padx=16)
        tk.Label(header, text="Isolation · Transposition · Backing Tracks · Tempo",
                 bg=C_PANEL, fg=C_MUTED, font=("Segoe UI", 9)).pack(side="right", padx=16)

        main = ttk.Frame(self.root)
        main.pack(fill="both", expand=True, padx=10, pady=8)
        left = ttk.Frame(main)
        right = ttk.Frame(main)
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        right.pack(side="right", fill="both", expand=True, padx=(6, 0))

        self.build_ui(left, right)
        self.root.mainloop()

    def build_ui(self, left, right):
        # Source
        box = ttk.LabelFrame(left, text="🎵  Source audio local ou URL YouTube")
        box.pack(fill="x", pady=4)
        self.input_box = tk.Text(box, height=4, width=65, font=("Segoe UI", 10),
                                 bg=C_ENTRY, fg=C_TEXT, insertbackground=C_TEXT,
                                 relief="flat", padx=8, pady=6, wrap="word")
        self.input_box.pack(pady=6, padx=8, fill="x")
        ttk.Button(box, text="📋 Coller", command=self.paste_clipboard).pack(pady=(0, 6))

        self.root.drop_target_register(DND_FILES)
        self.root.dnd_bind("<<Drop>>", self.drop)

        # Transposition
        box = ttk.LabelFrame(left, text="🎚️  Transposition (nombre de demi-tons)")
        box.pack(fill="x", pady=4)
        self.semi_var = tk.IntVar(value=0)
        row = ttk.Frame(box)
        row.pack(pady=8)
        ttk.Spinbox(row, from_=-12, to=12, textvariable=self.semi_var, width=6).pack(side="left")
        ttk.Label(row, text="   (positif = plus aigu)").pack(side="left")

        # Export
        box = ttk.LabelFrame(left, text="📁  Dossier de destination")
        box.pack(fill="x", pady=4)
        self.export_var = tk.StringVar()
        ttk.Entry(box, textvariable=self.export_var).pack(fill="x", pady=6, padx=8)
        row = ttk.Frame(box)
        row.pack(pady=(0, 6))
        ttk.Button(row, text="📂 Choisir", command=self.choose_export).pack(side="left", padx=4)
        ttk.Button(row, text="📁 Ouvrir", command=self.open_export).pack(side="left", padx=4)

        # Options
        box = ttk.LabelFrame(right, text="⚙️  Options")
        box.pack(fill="x", pady=4)
        self.rename_auto_var = tk.BooleanVar(value=True)
        self.rename_underscores_var = tk.BooleanVar()
        self.stems_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(box, text="Renommer automatiquement", variable=self.rename_auto_var).pack(anchor="w", padx=10, pady=1)
        ttk.Checkbutton(box, text="Remplacer les espaces par des _", variable=self.rename_underscores_var).pack(anchor="w", padx=10, pady=1)
        ttk.Checkbutton(box, text="Séparer les pistes (Demucs)", variable=self.stems_var).pack(anchor="w", padx=10, pady=1)

        # Tempo
        box = ttk.LabelFrame(right, text="⏱️  Versions ralenties")
        box.pack(fill="x", pady=4)
        self.tempo_vars = {}
        for pct in [80, 85, 90, 95]:
            var = tk.BooleanVar()
            self.tempo_vars[pct / 100] = var
            ttk.Checkbutton(box, text=f"{pct} %", variable=var).pack(anchor="w", padx=10, pady=1)

        # Backing tracks
        box = ttk.LabelFrame(right, text="🥁  Backing Tracks")
        box.pack(fill="x", pady=4)
        self.bt_vars = {}
        for label in ["Sans guitare", "Sans voix", "Sans batterie", "Sans basse", "Sans voix et sans guitare"]:
            var = tk.BooleanVar(value=True)
            self.bt_vars[label] = var
            ttk.Checkbutton(box, text=label, variable=var).pack(anchor="w", padx=10, pady=1)

        # Bouton lancer
        bottom = ttk.Frame(self.root)
        bottom.pack(fill="x", pady=(4, 12))
        self.launch_btn = ttk.Button(bottom, text="🚀  Lancer le traitement",
                                     style="Accent.TButton", command=self.start)
        self.launch_btn.pack()

    def paste_clipboard(self):
        try:
            text = self.root.clipboard_get()
            if text.strip():
                self.input_box.insert("end", text.strip() + "\n")
        except tk.TclError:
            messagebox.showwarning("Presse-papier", "Aucun texte dans le presse-papier.")

    def drop(self, event):
        self.input_box.insert("end", event.data.strip("{}") + "\n")

    def choose_export(self):
        folder = filedialog.askdirectory()
        if folder:
            self.export_var.set(folder)

    def open_export(self):
        folder = self.export_var.get
        if folder and os.path.isdir(folder):
            os.startfile(folder)

    def start(self):
        raw = self.input_box.get("1.0", "end")
        input_paths = [p.strip().strip('"') for p in raw.splitlines() if p.strip()]
        export_dir = self.export_var.get()

        if not input_paths:
            messagebox.showerror("Erreur", "Ajoutez au moins un fichier local ou un lien YouTube.")
            return
        if not export_dir:
            messagebox.showerror("Erreur", "Choisissez un dossier de destination.")
            return

        os.makedirs(export_dir, exist_ok=True)
        semitones = self.semi_var.get()
        separate = self.stems_var.get()
        rename_auto = self.rename_auto_var.get()
        rename_underscores = self.rename_underscores_var.get()
        backing_options = {
            "Sans_Guitare": self.bt_vars["Sans guitare"].get(),
            "Sans_Voix": self.bt_vars["Sans voix"].get(),
            "Sans_Batterie": self.bt_vars["Sans batterie"].get(),
            "Sans_Basse": self.bt_vars["Sans basse"].get(),
            "Sans_Voix_Et_Sans_Guitare": self.bt_vars["Sans voix et sans guitare"].get(),
        }

        self.launch_btn.configure(state="disabled", text="⏳  Traitement en cours...")

        def run_all():
            for path in input_paths:
                log_path = os.path.join(
                    export_dir,
                    f"log_{datetime.datetime.now():%Y%m%d_%H%M%S}_{normalize_filename(os.path.basename(path))}.txt"
                )
                process(path, semitones, export_dir, separate,
                        rename_auto, rename_underscores,
                        backing_options, self.tempo_vars, log_path, self)
            self.root.after(0, lambda: self.launch_btn.configure(
                state="normal", text="🚀  Lancer le traitement"))

        threading.Thread(target=run_all, daemon=True).start()


# ═══════════════════════════════════════════════════════════
#  POINT D'ENTRÉE
# ═══════════════════════════════════════════════════════════

if __name__ == "__main__":
    cfg = load_config()
    if not cfg.get("installed"):
        root = TkinterDnD.Tk()
        InstallWindow(root)
        root.mainloop()
    else:
        App()
