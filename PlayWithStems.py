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

APP_VERSION = "2.1.0"  # Remplacé automatiquement par le CI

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

DEMUCS_MODEL = "htdemucs"

# Paliers de volume (0/25/50/75/100% du volume initial)
VOLUME_LEVELS = [0.0, 0.25, 0.50, 0.75, 1.00]
VOLUME_LABELS = ["0%", "25%", "50%", "75%", "100%"]

# Stems connus (4 avec Demucs, jusqu'aux sous-éléments avec modèles UVR spécialisés)
ALL_STEMS = ["vocals", "drums", "bass", "guitar", "piano", "other",
             "kick", "snare", "hihat", "cymbals", "tom", "piano"]
STEM_LABELS = {
    "vocals": "Voix", "drums": "Batterie", "bass": "Basse",
    "guitar": "Guitare", "piano": "Piano", "other": "Autres",
    "kick": "Grosse caisse", "snare": "Caisse claire", "hihat": "Charley",
    "cymbals": "Cymbales", "tom": "Toms",
}

UVR6_SEARCH_PATHS = [
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ultimate Vocal Remover 6"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ultimate Vocal Remover"),
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Ultimate Vocal Remover 6"),
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Ultimate Vocal Remover"),
]

C_BG = "#1e1f26"; C_PANEL = "#282a36"; C_PANEL2 = "#2d2f3d"
C_ACCENT = "#7c5cff"; C_ACCENT_HOVER = "#8f73ff"
C_TEXT = "#e8e8ef"; C_MUTED = "#9a9ab0"; C_BORDER = "#3a3c4d"
C_OK = "#3ddc97"; C_ENTRY = "#1a1b22"; C_WARN = "#ffb347"


# ═══════════════════════════════════════════════════════════
#  DÉTECTION UVR6
# ═══════════════════════════════════════════════════════════

def find_uvr6():
    for path in UVR6_SEARCH_PATHS:
        if os.path.isdir(path):
            return path
    return None


def find_uvr6_models(uvr6_path):
    if not uvr6_path:
        return []
    models = []
    for root, dirs, files in os.walk(uvr6_path):
        dirs[:] = [d for d in dirs if d.lower() not in ("cache", "logs", "__pycache__")]
        for f in files:
            if f.endswith((".pth", ".onnx", ".pt")) and "rembg" not in f.lower():
                models.append(os.path.join(root, f))
    return sorted(set(models))


# ═══════════════════════════════════════════════════════════
#  LOG / CONFIG / ICÔNE
# ═══════════════════════════════════════════════════════════

def install_log(msg):
    try:
        with open(INSTALL_LOG, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now():%H:%M:%S}] {msg}\n")
    except Exception:
        pass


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
    base = getattr(sys, "_MEIPASS", APP_DIR)
    return os.path.join(base, relative)


def set_window_icon(window):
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
    import glob
    found = shutil.which("nvidia-smi")
    if found:
        return found
    candidates = [
        os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                     "NVIDIA Corporation", "NVSMI", "nvidia-smi.exe"),
    ]
    candidates += glob.glob(os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                                         "NVIDIA Corporation", "*", "nvidia-smi.exe"))
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def _gpu_via_wmi():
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
            result = subprocess.run([smi, "--query-gpu=name", "--format=csv,noheader"],
                                    capture_output=True, text=True, timeout=8,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode == 0 and result.stdout.strip():
                return True, result.stdout.strip().split("\n")[0]
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass
    name, _ = _gpu_via_wmi()
    if name:
        return True, name
    return False, None


def has_enough_vram(min_mb=4096):
    smi = _find_nvidia_smi()
    if smi:
        try:
            result = subprocess.run([smi, "--query-gpu=memory.total",
                                     "--format=csv,noheader,nounits"],
                                    capture_output=True, text=True, timeout=8,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode == 0:
                vram_mb = int(result.stdout.strip().split("\n")[0])
                return vram_mb >= min_mb, vram_mb
        except (FileNotFoundError, subprocess.TimeoutExpired, ValueError):
            pass
    _, vram = _gpu_via_wmi()
    if vram > 0:
        return vram >= min_mb, vram
    return False, 0


# ═══════════════════════════════════════════════════════════
#  BOOTSTRAP : installation complète
# ═══════════════════════════════════════════════════════════

def _iter_curl_progress(stream):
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
    if progress_callback:
        progress_callback(0)
    proc = subprocess.Popen(
        ["curl.exe", "-L", "-o", dest, "--ssl-no-revoke", "--fail", url],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW, text=True)
    last = -1
    for pct in _iter_curl_progress(proc.stderr):
        if pct != last and progress_callback:
            progress_callback(pct)
            last = pct
    proc.wait()
    ok = proc.returncode == 0 and os.path.exists(dest) and os.path.getsize(dest) > 0
    if not ok:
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
           "--trusted-host", "pypi.org", "--trusted-host", "files.pythonhosted.org",
           "--trusted-host", "download.pytorch.org", "--index-url", index,
           "--extra-index-url", "https://pypi.org/simple/", "torch", "torchaudio"]
    result = subprocess.run(cmd, capture_output=True, text=True,
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=3600)
    if result.returncode != 0:
        install_log("ECHEC PyTorch : " + (result.stderr[:800] if result.stderr else "inconnu"))
        raise RuntimeError(f"Échec PyTorch :\n{result.stderr[:1000]}")


def install_demucs(progress_callback):
    py = get_python_exe()
    progress_callback("Installation de Demucs...")
    cmd = [py, "-m", "pip", "install", "--no-cache-dir", "--only-binary=:all:",
           "--trusted-host", "pypi.org", "--trusted-host", "files.pythonhosted.org",
           "demucs", "soundfile"]
    result = subprocess.run(cmd, capture_output=True, text=True,
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=1800)
    if result.returncode == 0:
        return
    install_log("Repli Demucs : --prefer-binary")
    cmd2 = [py, "-m", "pip", "install", "--no-cache-dir", "--prefer-binary",
            "--trusted-host", "pypi.org", "--trusted-host", "files.pythonhosted.org",
            "demucs", "soundfile"]
    r2 = subprocess.run(cmd2, capture_output=True, text=True,
                        creationflags=subprocess.CREATE_NO_WINDOW, timeout=1800)
    if r2.returncode != 0:
        install_log("ECHEC Demucs : " + (r2.stderr[:1200] if r2.stderr else "inconnu"))
        raise RuntimeError("Échec Demucs.\n\n" + (r2.stderr[:1200] if r2.stderr else result.stderr[:1200]))


def install_audio_separator(progress_callback):
    """Installe le moteur UVR (audio-separator) + onnxruntime dans le Python embarqué."""
    py = get_python_exe()
    progress_callback("Installation du moteur UVR (audio-separator)...")
    # onnxruntime d'abord (moteur d'inférence requis par audio-separator)
    for pkg in (["onnxruntime"], ["audio-separator"]):
        cmd = [py, "-m", "pip", "install", "--no-cache-dir",
               "--trusted-host", "pypi.org", "--trusted-host", "files.pythonhosted.org",
               *pkg]
        r = subprocess.run(cmd, capture_output=True, text=True,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=1800)
        if r.returncode != 0:
            install_log(f"ECHEC {' '.join(pkg)} : " + (r.stderr[:1200] if r.stderr else "?"))
            raise RuntimeError(f"Échec {' '.join(pkg)} :\n" + (r.stderr[:1000] if r.stderr else "?"))
    install_log("OK audio-separator + onnxruntime installés")

def is_audio_separator_installed():
    py = get_python_exe()
    try:
        r = subprocess.run([py, "-c", "import audio_separator"],
                           capture_output=True, text=True,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=60)
        return r.returncode == 0
    except Exception:
        return False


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
    if os.path.exists(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                                   "System32", "msvcp140.dll")):
        install_log("VC++ Redistributable déjà présent - skip")
        return
    progress_callback("Installation du Visual C++ Redistributable...")
    tmp = os.path.join(DEPS_DIR, "vc_redist.x64.exe")
    download_file(VC_REDIST_URL, tmp)
    result = subprocess.run([tmp, "/install", "/quiet", "/norestart"],
                            capture_output=True, text=True,
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=600)
    try:
        os.remove(tmp)
    except OSError:
        pass
    if result.returncode not in (0, 1638, 1641, 3010):
        raise RuntimeError(f"Échec VC++ Redistributable (code {result.returncode})")


def full_install(progress_callback, use_cuda=False):
    os.makedirs(DEPS_DIR, exist_ok=True)
    install_log(f"=== Début install. GPU={use_cuda} v{APP_VERSION} ===")
    install_log("DEBUT Python embeddable"); setup_python_embed(progress_callback); install_log("OK Python")
    install_log("DEBUT FFmpeg"); install_ffmpeg(progress_callback); install_log("OK FFmpeg")
    install_log("DEBUT yt-dlp"); install_ytdlp(progress_callback); install_log("OK yt-dlp")
    install_log("DEBUT VC++"); install_vcredist(progress_callback); install_log("OK VC++")
    install_log("DEBUT PyTorch"); install_torch(progress_callback, use_cuda=use_cuda); install_log("OK PyTorch")
    install_log("DEBUT Demucs"); install_demucs(progress_callback); install_log("OK Demucs")
    install_log("DEBUT audio-separator"); install_audio_separator(progress_callback); install_log("OK audio-separator")
    save_config({"installed": True, "version": APP_VERSION,
                 "cuda": use_cuda, "python_version": PYTHON_VERSION})
    install_log("=== Fin install OK ===")


# ═══════════════════════════════════════════════════════════
#  CHEMINS / UTILITAIRES
# ═══════════════════════════════════════════════════════════

def get_paths():
    return {
        "ffmpeg": os.path.join(DEPS_DIR, "ffmpeg", "bin", "ffmpeg.exe"),
        "ffmpeg_dir": os.path.join(DEPS_DIR, "ffmpeg", "bin"),
        "yt-dlp": os.path.join(DEPS_DIR, "yt-dlp", "yt-dlp.exe"),
        "python_demucs": get_python_exe(),
    }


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
        result = subprocess.run(cmd, check=True, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        if result.stdout:
            write_log(log_path, "[STDOUT] " + result.stdout[-3000:])
        if result.stderr:
            write_log(log_path, "[STDERR] " + result.stderr[-3000:])
    except subprocess.CalledProcessError as e:
        write_log(log_path, f"[ERROR] {e.stderr}")
        raise


def update_ytdlp(ytdlp):
    try:
        subprocess.run([ytdlp, "--update"], capture_output=True, text=True,
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=120)
    except Exception:
        pass


def get_youtube_title(url, ytdlp, log_path):
    try:
        result = subprocess.run([ytdlp, "--print", "title", "--skip-download", url],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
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


# ── Moteur UVR (audio-separator) via API, en boucle multi-modèles ──
_UVR_WRAPPER = '''
import os, sys, shutil, glob
from audio_separator.separator import Separator

input_wav, output_dir, models_csv = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(output_dir, exist_ok=True)
models = [m for m in models_csv.split("|") if m.strip()]

SUFFIX_MAP = [
    ("(Vocals)", "vocals"), ("(Karaoke)", "vocals"), ("(Instrumental)", "other"),
    ("(Drums)", "drums"), ("(Bass)", "bass"), ("(Other)", "other"),
    ("(Guitar)", "guitar"), ("(Piano)", "piano"),
    ("(Kicks)", "kick"), ("(Kick)", "kick"), ("(Snares)", "snare"), ("(Snare)", "snare"),
    ("(Hi-Hats)", "hihat"), ("(HiHat)", "hihat"), ("(Cymbals)", "cymbals"),
    ("(Toms)", "tom"), ("(Tom)", "tom"), ("(Vocal)", "vocals"),
]

def guess_name(path, model_file):
    base = os.path.basename(path)
    low = base.lower()
    for suf, key in SUFFIX_MAP:
        if suf.lower() in low:
            return key
    ml = model_file.lower()
    for key in ("kick", "snare", "hihat", "hi-hat", "cymbal", "tom", "drum", "bass",
                "guitar", "piano", "vocal", "karaoke"):
        if key in ml:
            return {"hi-hat": "hihat", "drum": "drums", "karaoke": "vocals"}.get(key, key)
    return "other"

for model_path in models:
    model_dir = os.path.dirname(model_path)
    model_file = os.path.basename(model_path)
    try:
        sep = Separator(model_file_dir=model_dir, output_dir=output_dir)
        sep.load_model(model_filename=model_file)
        out = sep.separate(input_wav)
        files = out if isinstance(out, (list, tuple)) else [out]
        for f in files:
            if not f:
                continue
            p = f if os.path.isabs(f) else os.path.join(output_dir, f)
            if not os.path.exists(p):
                continue
            name = guess_name(p, model_file)
            dst = os.path.join(output_dir, name + ".wav")
            if os.path.abspath(dst) != os.path.abspath(p):
                if os.path.exists(dst):
                    os.remove(dst)
                shutil.move(p, dst)
        print("OK_MODEL:" + model_file)
    except Exception as e:
        print("ERR_MODEL:" + model_file + " :: " + str(e))
print("SEPARATED_DONE")
'''


def separate_stems_uvr(input_wav, output_dir, python_exe, model_paths, log):
    """
    Séparation via l'API audio-separator, en BOUCLE sur plusieurs modèles
    (modèles généraux + modèles spécialisés). Tous les stems produits sont
    fusionnés dans output_dir (vocals.wav, bass.wav, kick.wav, snare.wav...).
    """
    wrapper = os.path.join(DEPS_DIR, "_uvr_separate.py")
    with open(wrapper, "w", encoding="utf-8") as f:
        f.write(_UVR_WRAPPER)
    models_csv = "|".join(model_paths)
    run([python_exe, wrapper, input_wav, output_dir, models_csv], log)


def find_stem(stems_dir, name):
    for ext in [".wav", ".mp3", ".flac"]:
        path = os.path.join(stems_dir, name + ext)
        if os.path.exists(path):
            return path
    return None


def detect_stems(stems_dir):
    found = {}
    for name in ALL_STEMS:
        path = find_stem(stems_dir, name)
        if path and name not in found:
            found[name] = path
    return found


# ═══════════════════════════════════════════════════════════
#  FADE EN PALIERS (volume + eval=frame, échappement \\,)
# ═══════════════════════════════════════════════════════════
#  start_sec = 0  -> fade dès le début
#  start_sec = 15 -> plein volume 15 s puis descente
#  fade_dur       -> durée totale du fade (4 paliers : 100->75->50->25->0%)

def build_step_fade_expression(start_sec, fade_dur):
    levels = [1.0, 0.75, 0.50, 0.25, 0.0]
    step = max(1, int(round(fade_dur / (len(levels) - 1))))
    expr = f"{levels[-1]}"
    for i in range(len(levels) - 2, -1, -1):
        t_boundary = start_sec + (i + 1) * step
        expr = f"if(lt(t\\,{t_boundary})\\,{levels[i]}\\,{expr})"
    return expr


def apply_step_fade(input_path, output_path, start_sec, fade_dur, ffmpeg, log):
    expr = build_step_fade_expression(start_sec, fade_dur)
    af_filter = f"volume='{expr}':eval=frame"
    cmd = [ffmpeg, "-y", "-i", input_path, "-af", af_filter,
           "-codec:a", "libmp3lame", "-b:a", "320k", output_path]
    run(cmd, log)


# ═══════════════════════════════════════════════════════════
#  MIXAGE AVEC VOLUMES INDIVIDUELS
# ═══════════════════════════════════════════════════════════

def mix_tracks_with_volumes(inputs, volumes, output, ffmpeg, log):
    if not inputs:
        return
    if len(inputs) == 1:
        vol = volumes[0] if volumes else 1.0
        if vol == 1.0:
            shutil.copy2(inputs[0], output)
        else:
            run([ffmpeg, "-y", "-i", inputs[0], "-af", f"volume={vol}",
                 "-codec:a", "libmp3lame", "-b:a", "320k", output], log)
        return
    filter_parts = [f"[{i}:a]volume={vol}[a{i}]" for i, vol in enumerate(volumes)]
    labels = "".join(f"[a{i}]" for i in range(len(inputs)))
    filter_parts.append(f"{labels}amix=inputs={len(inputs)}:normalize=0:duration=longest[out]")
    filter_str = ";".join(filter_parts)
    cmd = [ffmpeg, "-y", *sum([["-i", x] for x in inputs], []),
           "-filter_complex", filter_str, "-map", "[out]",
           "-codec:a", "libmp3lame", "-b:a", "320k", output]
    run(cmd, log)


# ═══════════════════════════════════════════════════════════
#  CRÉATION DES BACKING TRACKS
# ═══════════════════════════════════════════════════════════

def create_backing_tracks(stems_dir, base, export_dir, semitones, ffmpeg, log,
                          backing_options):
    """
    backing_options[preset] = {
        "enabled": bool,
        "include": [stem,...],          # stems GARDÉS (logique d'inclusion)
        "volumes": {stem: 0..1},
        "fade_start": int|None,         # None = pas de fade
        "fade_dur": int,                # durée du fade (s)
    }
    """
    stems_found = detect_stems(stems_dir)
    if not stems_found:
        return
    backings_dir = os.path.join(export_dir, "BackingsTracks")
    os.makedirs(backings_dir, exist_ok=True)
    temp = tempfile.mkdtemp()

    try:
        for name, opt in backing_options.items():
            if not opt.get("enabled", False):
                continue
            include = opt.get("include", list(stems_found.keys()))
            selected = [s for s in include if s in stems_found]
            if not selected:
                continue
            volumes_dict = opt.get("volumes", {})
            fade_start = opt.get("fade_start", None)
            fade_dur = opt.get("fade_dur", 20)

            inputs, volumes = [], []
            for s in selected:
                vol = float(volumes_dict.get(s, 1.0))
                if vol <= 0:
                    continue
                path = stems_found[s]
                # Le fade s'applique aux stems dont le volume est > 0 ET qui
                # sont "assistants" : on fade TOUS les stems sélectionnés si
                # fade_start est défini (la piste entière disparaît progressivement).
                if fade_start is not None:
                    tmp = os.path.join(temp, f"{name}_{s}.mp3")
                    try:
                        apply_step_fade(path, tmp, fade_start, fade_dur, ffmpeg, log)
                        path = tmp
                    except Exception as e:
                        write_log(log, f"[WARN] Fade {s} ignoré: {e}")
                inputs.append(path)
                volumes.append(vol)

            if not inputs:
                continue
            suffix = f"_{semitones:+d}" if semitones else ""
            fade_tag = f"_fade{fade_start}s" if fade_start is not None else ""
            out = os.path.join(backings_dir, f"{base}_{name}{fade_tag}{suffix}.mp3")
            mix_tracks_with_volumes(inputs, volumes, out, ffmpeg, log)
    finally:
        force_delete_folder(temp)


# ═══════════════════════════════════════════════════════════
#  PIPELINE PRINCIPAL
# ═══════════════════════════════════════════════════════════

def process(input_path, semitones, export_dir, separate,
            rename_auto, rename_underscores,
            backing_options, tempo_options, log_path, gui,
            use_uvr6=False, uvr_python=None, uvr_models=None):
    try:
        paths = get_paths()
        ffmpeg = paths["ffmpeg"]; ffmpeg_dir = paths["ffmpeg_dir"]
        ytdlp = paths["yt-dlp"]; py_demucs = paths["python_demucs"]
        update_ytdlp(ytdlp)
        write_log(log_path, "=== START PROCESS ===")
        write_log(log_path, f"[CONFIG] UVR6={'OUI' if use_uvr6 else 'NON'}, "
                            f"Modèles={[os.path.basename(m) for m in (uvr_models or [])] if use_uvr6 else DEMUCS_MODEL}")

        is_youtube = input_path.startswith("http")
        if is_youtube:
            title = get_youtube_title(input_path, ytdlp, log_path)
            clean_title = normalize_filename(title, rename_underscores)
            temp_video = os.path.join(tempfile.gettempdir(), clean_title + ".mp4")
            run([ytdlp, "-f", "bestaudio/best", "-x", "--audio-format", "mp3",
                 "--audio-quality", "0", "--ffmpeg-location", ffmpeg_dir,
                 "-o", temp_video + ".%(ext)s", "--no-mtime", "--restrict-filenames",
                 "--no-overwrites", input_path], log_path)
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

            def run_separation(wav, tag):
                out = os.path.join(stems_root, base_name + "_" + tag)
                if use_uvr6 and uvr_python and uvr_models:
                    os.makedirs(out, exist_ok=True)
                    try:
                        separate_stems_uvr(wav, out, uvr_python, uvr_models, log_path)
                        return out
                    except Exception as e:
                        write_log(log_path, f"[WARN] UVR6 échoué, repli Demucs: {e}")
                separate_stems(wav, stems_root, py_demucs, log_path)
                demucs_out = os.path.join(stems_root, DEMUCS_MODEL, base_name + "_" + tag)
                if os.path.exists(demucs_out):
                    if os.path.exists(out):
                        force_delete_folder(out)
                    os.rename(demucs_out, out)
                return out

            stems_orig = run_separation(wav_orig, "orig")
            if do_shift:
                stems_shift = run_separation(wav_shift, "modif")
                create_backing_tracks(stems_shift, base_name, export_dir, semitones,
                                      ffmpeg, log_path, backing_options)
            create_backing_tracks(stems_orig, base_name, export_dir, 0,
                                  ffmpeg, log_path, backing_options)
            force_delete_folder(os.path.join(stems_root, DEMUCS_MODEL))

        force_delete_folder(temp)
        write_log(log_path, "=== END PROCESS ===")
        gui.root.after(0, lambda: messagebox.showinfo("Terminé", "Traitement terminé."))
    except Exception as e:
        write_log(log_path, f"[FATAL] {e}")
        gui.root.after(0, lambda: show_log_window(log_path))

            # DOSSIER DÉDIÉ par piste -> évite l'écrasement orig/modif (bug UVR)
            def run_separation(wav, tag):
    out = os.path.join(stems_root, base_name + "_" + tag)
    if use_uvr6 and uvr_python and uvr_models:
        os.makedirs(out, exist_ok=True)
            try:
            separate_stems_uvr(wav, out, uvr_python, uvr_models, log_path)
            return out
        except Exception as e:
            write_log(log_path, f"[WARN] UVR6 échoué, repli Demucs: {e}")
    # Branche Demucs : on ne pré-crée PAS 'out' (sinon rename -> WinError 183)
    separate_stems(wav, stems_root, py_demucs, log_path)
    demucs_out = os.path.join(stems_root, DEMUCS_MODEL, base_name + "_" + tag)
    if os.path.exists(demucs_out):
        if os.path.exists(out):
            force_delete_folder(out)          # sécurité si dossier résiduel
        os.rename(demucs_out, out)
    return out

            stems_orig = run_separation(wav_orig, "orig")
            if do_shift:
                stems_shift = run_separation(wav_shift, "modif")
                create_backing_tracks(stems_shift, base_name, export_dir, semitones,
                                      ffmpeg, log_path, backing_options)
            create_backing_tracks(stems_orig, base_name, export_dir, 0,
                                  ffmpeg, log_path, backing_options)
            force_delete_folder(os.path.join(stems_root, DEMUCS_MODEL))

        force_delete_folder(temp)
        write_log(log_path, "=== END PROCESS ===")
        gui.root.after(0, lambda: messagebox.showinfo("Terminé", "Traitement terminé."))
    except Exception as e:
        write_log(log_path, f"[FATAL] {e}")
        gui.root.after(0, lambda: show_log_window(log_path))


def show_log_window(log_path):
    win = tk.Toplevel()
    win.title("Logs"); win.geometry("900x600"); win.configure(bg=C_BG)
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
    style.configure("TRadiobutton", background=C_PANEL, foreground=C_TEXT, font=("Segoe UI", 8))
    style.map("TRadiobutton", background=[("active", C_PANEL)], foreground=[("selected", C_ACCENT)])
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
    style.configure("TCombobox", fieldbackground=C_ENTRY, background=C_PANEL2,
                    foreground=C_TEXT, arrowcolor=C_TEXT)
    style.configure("Horizontal.TProgressbar", background=C_ACCENT, troughcolor=C_PANEL2,
                    bordercolor=C_BORDER, lightcolor=C_ACCENT, darkcolor=C_ACCENT)


# ═══════════════════════════════════════════════════════════
#  WIDGETS SPÉCIFIQUES
# ═══════════════════════════════════════════════════════════

class VolumeSlider(ttk.Frame):
    """Curseur à 5 crans : 0/25/50/75/100% (snap au cran le plus proche)."""
    def __init__(self, parent, label, default_idx=4):
        super().__init__(parent, style="Panel.TFrame")
        self.var = tk.IntVar(value=default_idx)
        tk.Label(self, text=label, bg=C_PANEL, fg=C_TEXT, width=11, anchor="w",
                 font=("Segoe UI", 9)).pack(side="left")
        self.scale = ttk.Scale(self, from_=0, to=len(VOLUME_LEVELS) - 1, orient="horizontal",
                               variable=self.var, length=110)
        self.scale.pack(side="left", padx=4)
        self.lbl_val = tk.Label(self, text=VOLUME_LABELS[default_idx], bg=C_PANEL,
                                fg=C_ACCENT, width=5, font=("Segoe UI", 9, "bold"))
        self.lbl_val.pack(side="left")
        self.scale.bind("<ButtonRelease-1>", self._snap)
        self.scale.bind("<KeyRelease>", self._snap)

    def _snap(self, event=None):
        idx = max(0, min(len(VOLUME_LEVELS) - 1, round(self.var.get())))
        self.var.set(idx)
        self.lbl_val.configure(text=VOLUME_LABELS[idx])

    def get_volume(self):
        return VOLUME_LEVELS[round(self.var.get())]

    def disable(self):
        self.scale.configure(state="disabled")
        self.lbl_val.configure(text="—", fg=C_MUTED)


class StepSlider(ttk.Frame):
    """Curseur à pas fixe (ex. 0,5,10,...,60). Retourne l'entier choisi."""
    def __init__(self, parent, label, step=5, max_val=60, default=0, width=11):
        super().__init__(parent, style="Panel.TFrame")
        self.step = step
        self.max_val = max_val
        self.var = tk.IntVar(value=default)
        tk.Label(self, text=label, bg=C_PANEL, fg=C_MUTED, width=width, anchor="w",
                 font=("Segoe UI", 8)).pack(side="left")
        self.scale = ttk.Scale(self, from_=0, to=max_val // step, orient="horizontal",
                               variable=self.var, length=120)
        self.scale.pack(side="left", padx=4)
        self.lbl_val = tk.Label(self, text=f"{default}s", bg=C_PANEL, fg=C_ACCENT,
                                width=5, font=("Segoe UI", 9, "bold"))
        self.lbl_val.pack(side="left")
        self.scale.bind("<ButtonRelease-1>", self._snap)
        self.scale.bind("<KeyRelease>", self._snap)

    def _snap(self, event=None):
        idx = max(0, min(self.max_val // self.step, round(self.var.get())))
        self.var.set(idx)
        self.lbl_val.configure(text=f"{idx * self.step}s")

    def get(self):
        return round(self.var.get()) * self.step


class FadeRow(ttk.Frame):
    """
    UNE seule ligne de réglage du fade pour un backing track :
      - 'Début du fade' : 0 = dès le début, 5,10,...,60 s (0 s = piste qui disparaît
        progressivement dès le départ ; sinon plein volume jusqu'à ce point).
      - 'Durée du fade' : 5,10,...,60 s (descendance 100->75->50->25->0%).
    'Aucun fade' => la piste est retirée totalement dès le début (comportement
    'sans voix' classique).
    """
    def __init__(self, parent):
        super().__init__(parent, style="Panel.TFrame")
        self.none_var = tk.BooleanVar(value=False)  # False = fade actif par défaut
        ttk.Checkbutton(self, text="Aucun fade (retrait total)",
                        variable=self.none_var, command=self._toggle).pack(anchor="w", padx=2)
        row = ttk.Frame(self, style="Panel.TFrame"); row.pack(fill="x")
        self.start = StepSlider(row, "Début du fade :", step=5, max_val=60, default=0, width=13)
        self.dur = StepSlider(row, "Durée du fade :", step=5, max_val=60, default=20, width=13)
        self.start.pack(side="left")
        self.dur.pack(side="left")
        self._toggle()

    def _toggle(self):
        state = "disabled" if self.none_var.get() else "normal"
        for s in (self.start.scale, self.dur.scale):
            s.configure(state=state)

    def get(self):
        """Retourne (fade_start, fade_dur). fade_start=None si aucun fade."""
        if self.none_var.get():
            return None, 20
        return self.start.get(), self.dur.get()


# ═══════════════════════════════════════════════════════════
#  FENÊTRE D'INSTALLATION
# ═══════════════════════════════════════════════════════════

class InstallWindow:
    def __init__(self, root):
        self.root = root
        self._running = False
        root.title("Première configuration de PlayWithStems")
        root.geometry("520x340"); root.resizable(False, False); root.configure(bg=C_BG)
        apply_theme(); set_window_icon(root)
        ttk.Label(root, text=f"🎵  PlayWithStems v{APP_VERSION}",
                  font=("Segoe UI", 16, "bold"), foreground=C_ACCENT).pack(pady=(22, 2))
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
        ttk.Label(root, text="CPU : ~300 Mo   |   GPU : ~2,8 Go", style="Muted.TLabel").pack(pady=(2, 8))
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
            self.progress.step(2); self.root.after(80, self._animate)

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
            self.root.after(0, self._enable_button)
            self.root.after(0, lambda: messagebox.showerror(
                "Erreur d'installation",
                f"Impossible d'installer les composants :\n\n{e}\n\n"
                "Vérifiez votre connexion internet.\nConsultez install_log.txt pour le détail.\n"
                "Si le problème persiste, supprimez le dossier 'deps' et relancez."))

    def _launch_app(self):
        for w in self.root.winfo_children():
            w.destroy()
        self.root.title("Play With Stems")
        self.root.geometry("1040x720"); self.root.minsize(960, 620)
        App(root=self.root)

    def _enable_button(self):
        self._running = False
        self.progress.configure(mode="determinate", value=0)
        self.btn.configure(state="normal", text="🚀  Installer PlayWithStems")


# ═══════════════════════════════════════════════════════════
#  INTERFACE PRINCIPALE
# ═══════════════════════════════════════════════════════════

# Ordre d'affichage des presets de base (demande utilisateur)
BASE_PRESET_ORDER = [
    ("Sans_Voix", "Sans voix", ["vocals"]),
    ("Sans_Guitare", "Sans guitare", ["guitar", "other"]),
    ("Sans_Batterie", "Sans batterie", ["drums"]),
    ("Sans_Basse", "Sans basse", ["bass"]),
    ("Sans_Voix_Et_Sans_Guitare", "Sans voix et sans guitare", ["vocals", "guitar", "other"]),
]
CUSTOM_PRESETS = ["Custom_1", "Custom_2"]


class App:
    def __init__(self, root=None):
        self.root = root if root is not None else TkinterDnD.Tk()
        self.root.title("Play With Stems")
        self.root.geometry("1040x720"); self.root.minsize(960, 620)
        self.root.configure(bg=C_BG); apply_theme(); set_window_icon(self.root)

        header = tk.Frame(self.root, bg=C_PANEL, height=46)
        header.pack(fill="x", side="top"); header.pack_propagate(False)
        tk.Label(header, text="🎵  Play With Stems", bg=C_PANEL, fg=C_ACCENT,
                 font=("Segoe UI", 13, "bold")).pack(side="left", padx=16)
        tk.Label(header, text=f"v{APP_VERSION} · Isolation · Transposition · Backing Tracks · Tempo",
                 bg=C_PANEL, fg=C_MUTED, font=("Segoe UI", 9)).pack(side="right", padx=16)

        main = ttk.Frame(self.root)
        main.pack(fill="both", expand=True, padx=10, pady=8)
        left = ttk.Frame(main); right = ttk.Frame(main)
        left.pack(side="left", fill="both", expand=False, padx=(0, 6))
        right.pack(side="right", fill="both", expand=True, padx=(6, 0))

        # Colonne droite scrollable (entièrement dédiée aux Backing Tracks)
        canvas = tk.Canvas(right, bg=C_BG, highlightthickness=0)
        vsb = ttk.Scrollbar(right, orient="vertical", command=canvas.yview)
        self.right_inner = ttk.Frame(canvas)
        self.right_inner.bind("<Configure>",
                              lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self.right_inner, anchor="nw")
        canvas.configure(yscrollcommand=vsb.set)
        canvas.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        right.bind_all("<MouseWheel>",
                       lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))

        self.build_ui(left, self.right_inner)
        self.root.mainloop()

    def build_ui(self, left, right):
        # ── Source ──
        box = ttk.LabelFrame(left, text="🎵  Source audio local ou URL YouTube")
        box.pack(fill="x", pady=4)
        self.input_box = tk.Text(box, height=4, width=52, font=("Segoe UI", 10),
                                 bg=C_ENTRY, fg=C_TEXT, insertbackground=C_TEXT,
                                 relief="flat", padx=8, pady=6, wrap="word")
        self.input_box.pack(pady=6, padx=8, fill="x")
        ttk.Button(box, text="📋 Coller", command=self.paste_clipboard).pack(pady=(0, 6))
        self.root.drop_target_register(DND_FILES)
        self.root.dnd_bind("<<Drop>>", self.drop)

        # ── Transposition ──
        box = ttk.LabelFrame(left, text="🎚️  Transposition (nombre de demi-tons)")
        box.pack(fill="x", pady=4)
        self.semi_var = tk.IntVar(value=0)
        row = ttk.Frame(box); row.pack(pady=8)
        ttk.Spinbox(row, from_=-12, to=12, textvariable=self.semi_var, width=6).pack(side="left")
        ttk.Label(row, text="   (positif = plus aigu)").pack(side="left")

        # ── Dossier de destination ──
        box = ttk.LabelFrame(left, text="📁  Dossier de destination")
        box.pack(fill="x", pady=4)
        self.export_var = tk.StringVar()
        ttk.Entry(box, textvariable=self.export_var).pack(fill="x", pady=6, padx=8)
        row = ttk.Frame(box); row.pack(pady=(0, 6))
        ttk.Button(row, text="📂 Choisir", command=self.choose_export).pack(side="left", padx=4)
        ttk.Button(row, text="📁 Ouvrir", command=self.open_export).pack(side="left", padx=4)

        # ── Options (SOUS le dossier de destination, comme demandé) ──
        box = ttk.LabelFrame(left, text="⚙️  Options")
        box.pack(fill="x", pady=4)
        self.rename_auto_var = tk.BooleanVar(value=True)
        self.rename_underscores_var = tk.BooleanVar()
        self.stems_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(box, text="Renommer d'après le titre YouTube",
                        variable=self.rename_auto_var).pack(anchor="w", padx=10, pady=1)
        ttk.Checkbutton(box, text="Remplacer les espaces par des _",
                        variable=self.rename_underscores_var).pack(anchor="w", padx=10, pady=1)
        ttk.Checkbutton(box, text="Séparer les pistes", variable=self.stems_var).pack(anchor="w", padx=10, pady=1)

        # ── Moteur de séparation (AU-DESSUS des versions ralenties) ──
        box = ttk.LabelFrame(left, text="🔊  Moteur de séparation")
        box.pack(fill="x", pady=4)
        self.uvr6_path = find_uvr6()
        self.uvr6_models = find_uvr6_models(self.uvr6_path) if self.uvr6_path else []
        self.uvr_python = get_python_exe()
        self.use_uvr6_var = tk.BooleanVar(value=False)
        self.uvr_model_vars = {}
        if self.uvr6_models:
            ttk.Checkbutton(box, text=f"Utiliser les modèles UVR6 ({len(self.uvr6_models)} détectés)",
                            variable=self.use_uvr6_var).pack(anchor="w", padx=10, pady=2)
            self.uvr_status = tk.StringVar(value="Cochez les modèles à combiner (multi-stems).")
            ttk.Label(box, textvariable=self.uvr_status, style="Muted.TLabel",
                      justify="left").pack(anchor="w", padx=10, pady=2)
            # Liste scrollable des modèles cochables
            mdl_frame = ttk.Frame(box); mdl_frame.pack(fill="both", padx=10, pady=2)
            mdl_canvas = tk.Canvas(mdl_frame, bg=C_PANEL, height=120, highlightthickness=0)
            mvsb = ttk.Scrollbar(mdl_frame, orient="vertical", command=mdl_canvas.yview)
            mdl_inner = ttk.Frame(mdl_canvas)
            mdl_inner.bind("<Configure>", lambda e: mdl_canvas.configure(scrollregion=mdl_canvas.bbox("all")))
            mdl_canvas.create_window((0, 0), window=mdl_inner, anchor="nw")
            mdl_canvas.configure(yscrollcommand=mvsb.set)
            mdl_canvas.pack(side="left", fill="both", expand=True)
            mvsb.pack(side="right", fill="y")
            for m in self.uvr6_models:
                nm = os.path.splitext(os.path.basename(m))[0]
                v = tk.BooleanVar(value=False)
                self.uvr_model_vars[m] = v
                ttk.Checkbutton(mdl_inner, text=nm, variable=v).pack(anchor="w")
            self.use_uvr6_var.trace_add("write", self._on_uvr6_toggle)
        else:
            ttk.Label(box, text="Aucun modèle UVR6 détecté — Demucs (htdemucs, 4 stems) utilisé.",
                      style="Muted.TLabel", wraplength=300, justify="left").pack(anchor="w", padx=10, pady=4)

        # ── Versions ralenties ──
        box = ttk.LabelFrame(left, text="⏱️  Versions ralenties")
        box.pack(fill="x", pady=4)
        self.tempo_vars = {}
        for pct in [80, 85, 90, 95]:
            var = tk.BooleanVar(); self.tempo_vars[pct / 100] = var
            ttk.Checkbutton(box, text=f"{pct} %", variable=var).pack(anchor="w", padx=10, pady=1)

        # ── Backing Tracks (colonne droite) ──
        self.bt_widgets = {}
        self._build_backing_section(right)

        bottom = ttk.Frame(self.root)
        bottom.pack(fill="x", pady=(4, 12))
        self.launch_btn = ttk.Button(bottom, text="🚀  Lancer le traitement",
                                     style="Accent.TButton", command=self.start)
        self.launch_btn.pack()

    # ── Installation à la demande du moteur UVR ──
    def _on_uvr6_toggle(self, *args):
        if not self.use_uvr6_var.get():
            self._rebuild_presets(); return
        if is_audio_separator_installed():
            self.uvr_status.set("Moteur UVR prêt. Cochez les modèles à combiner.")
            self._rebuild_presets(); return
        self.use_uvr6_var.set(False)
        if not messagebox.askyesno(
                "Activer UVR6",
                "Le moteur UVR (audio-separator) n'est pas encore installé.\n"
                "Voulez-vous l'installer maintenant (~200-400 Mo, 1 à 3 min) ?"):
            return
        self._install_uvr_async()

    def _install_uvr_async(self):
        win = tk.Toplevel(self.root)
        win.title("Installation du moteur UVR")
        win.geometry("420x140"); win.configure(bg=C_BG); win.transient(self.root)
        win.resizable(False, False)
        ttk.Label(win, text="Installation du moteur UVR en cours...",
                  foreground=C_ACCENT).pack(pady=(16, 4))
        status = tk.StringVar(value="Préparation...")
        ttk.Label(win, textvariable=status, style="Muted.TLabel").pack()
        bar = ttk.Progressbar(win, length=360, mode="indeterminate"); bar.pack(pady=10); bar.start(15)

        def cb(msg):
            self.root.after(0, lambda: status.set(str(msg)))

        def work():
            try:
                install_audio_separator(cb)
                self.root.after(0, lambda: self._finish_uvr_install(win, bar, True))
            except Exception as e:
                self.root.after(0, lambda: self._finish_uvr_install(win, bar, False, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _finish_uvr_install(self, win, bar, ok, err=""):
        try:
            bar.stop(); win.destroy()
        except Exception:
            pass
        if ok:
            self.use_uvr6_var.set(True)
            self.uvr_status.set("Moteur UVR installé et prêt.")
            self._rebuild_presets()
        else:
            self.use_uvr6_var.set(False)
            messagebox.showerror("Échec moteur UVR",
                                 f"Impossible d'installer le moteur UVR :\n\n{err}\n\n"
                                 "Consultez install_log.txt. Demucs reste utilisable.")

    # ── Stems disponibles selon les modèles cochés ──
    def _available_stems(self):
        if not (self.use_uvr6_var.get() and any(v.get() for v in self.uvr_model_vars.values())):
            return {"vocals", "drums", "bass", "other"}
        # On ne peut pas deviner les tiges exactes d'un modèle sans l'exécuter :
        # en mode UVR multi-modèles, on expose l'ensemble des stems connus.
        return set(ALL_STEMS)

    def _rebuild_presets(self):
        if hasattr(self, "bt_frame") and self.bt_frame.winfo_exists():
            self.bt_frame.destroy()
        self.bt_widgets = {}
        self._build_backing_section(self.right_inner)

    def _build_backing_section(self, container):
        box = ttk.LabelFrame(container,
                             text="🥁  Backing Tracks (volumes 0/25/50/75/100% · fade réglable)")
        box.pack(fill="x", pady=4)
        self.bt_frame = box
        available = self._available_stems()
        for pname, plabel, exclude in BASE_PRESET_ORDER:
            self._build_preset_row(box, pname, plabel, exclude=exclude,
                                   default_on=True, available=available)
        for cname in CUSTOM_PRESETS:
            self._build_preset_row(box, cname, cname.replace("_", " "),
                                   exclude=[], default_on=False, available=available)
        if "guitar" not in available:
            tk.Label(box, text="Mode Demucs : la guitare est fondue dans « Autres ».\n"
                               "Cochez UVR6 + un modèle spécialisé pour un stem Guitare/Piano dédié.",
                     bg=C_PANEL, fg=C_WARN, font=("Segoe UI", 8),
                     wraplength=360, justify="left").pack(anchor="w", padx=8, pady=2)

    def _build_preset_row(self, container, pname, plabel, exclude, default_on, available):
        frame = ttk.LabelFrame(container, text=plabel)
        frame.pack(fill="x", padx=6, pady=3)
        enabled = tk.BooleanVar(value=default_on)
        ttk.Checkbutton(frame, text="Activer", variable=enabled).pack(anchor="w", padx=8, pady=1)

        # Logique d'INCLUSION : on liste les stems GARDÉS -> « Autres » apparaît
        # toujours sauf exclusion explicite (corrige le bug des presets guitare).
        included = [s for s in ALL_STEMS if s not in exclude]
        sliders = {}
        for stem in included:
            sl = VolumeSlider(frame, STEM_LABELS[stem], default_idx=len(VOLUME_LEVELS) - 1)
            sl.pack(fill="x", padx=8)
            if stem not in available:
                sl.disable()
            sliders[stem] = sl

        # UNE seule ligne de fade (début + durée), pas de ligne ajoutée par option.
        fade = FadeRow(frame)
        fade.pack(fill="x", padx=8, pady=2)

        exclude_vars = {}
        if not exclude:  # presets Custom : choix des stems à exclure
            sub = ttk.Frame(frame, style="Panel.TFrame"); sub.pack(fill="x", padx=8, pady=1)
            tk.Label(sub, text="Exclure :", bg=C_PANEL, fg=C_MUTED,
                     font=("Segoe UI", 8)).pack(side="left")
            for stem in ALL_STEMS:
                v = tk.BooleanVar(value=False); exclude_vars[stem] = v
                cb = ttk.Checkbutton(sub, text=STEM_LABELS[stem], variable=v)
                cb.pack(side="left", padx=1)
                if stem not in available:
                    cb.state(["disabled"])

        self.bt_widgets[pname] = {
            "enabled": enabled, "sliders": sliders, "fade": fade,
            "exclude_vars": exclude_vars, "is_custom": not exclude,
            "exclude": exclude,
        }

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
        folder = self.export_var.get()
        if folder and os.path.isdir(folder):
            os.startfile(folder)

    def _collect_backing_options(self):
        backing_options = {}
        available = self._available_stems()
        for pname, w in self.bt_widgets.items():
            enabled = w["enabled"].get()
            if w["is_custom"]:
                exclude = [s for s, v in w["exclude_vars"].items() if v.get()]
            else:
                exclude = w["exclude"]
            include = [s for s in ALL_STEMS if s not in exclude and s in available]
            volumes = {stem: sl.get_volume() for stem, sl in w["sliders"].items()}
            fade_start, fade_dur = w["fade"].get()
            backing_options[pname] = {
                "enabled": enabled, "include": include, "volumes": volumes,
                "fade_start": fade_start, "fade_dur": fade_dur,
            }
        return backing_options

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
        backing_options = self._collect_backing_options()

        use_uvr6 = bool(self.use_uvr6_var.get())
        uvr_models = [m for m, v in self.uvr_model_vars.items() if v.get()] if use_uvr6 else []
        if use_uvr6 and not uvr_models:
            messagebox.showwarning("UVR6", "Cochez au moins un modèle UVR6, ou décochez UVR6 (Demucs).")
            return

        self.launch_btn.configure(state="disabled", text="⏳  Traitement en cours...")

        def run_all():
            for path in input_paths:
                log_path = os.path.join(
                    export_dir,
                    f"log_{datetime.datetime.now():%Y%m%d_%H%M%S}_{normalize_filename(os.path.basename(path))}.txt"
                )
                process(path, semitones, export_dir, separate,
                        rename_auto, rename_underscores,
                        backing_options, self.tempo_vars, log_path, self,
                        use_uvr6=use_uvr6, uvr_python=self.uvr_python, uvr_models=uvr_models)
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
