import os
import sys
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
import urllib.request
import threading
import ctypes

# ═══════════════════════════════════════════════════════════
#  CONFIGURATION
# ═══════════════════════════════════════════════════════════

APP_DIR = os.path.dirname(sys.executable if getattr(sys, 'frozen', False) else __file__)
DEPS_DIR = os.path.join(APP_DIR, "deps")
CONFIG_FILE = os.path.join(APP_DIR, "config.json")

# URLs officielles (ne changent pas)
PYTHON_VERSION = "3.11.9"
PYTHON_EMBED_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip"
GET_PIP_URL = "https://bootstrap.pypa.io/get-pip.py"
FFMPEG_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
YTDLP_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"

# PyTorch — index officiels
TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"
TORCH_CUDA_INDEX = "https://download.pytorch.org/whl/cu121"  # CUDA 12.1


# ═══════════════════════════════════════════════════════════
#  DÉTECTION GPU
# ═══════════════════════════════════════════════════════════

def has_nvidia_gpu():
    """Détecte la présence d'un GPU NVIDIA via nvidia-smi."""
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0 and result.stdout.strip():
            return True, result.stdout.strip().split("\n")[0]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return False, None


def has_enough_vram(min_mb=4096):
    """Vérifie que le GPU a assez de VRAM pour Demucs."""
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            vram_mb = int(result.stdout.strip().split("\n")[0])
            return vram_mb >= min_mb, vram_mb
    except (FileNotFoundError, subprocess.TimeoutExpired, ValueError):
        pass
    return False, 0


# ═══════════════════════════════════════════════════════════
#  BOOTSTRAP : installation complète
# ═══════════════════════════════════════════════════════════

def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"installed": False}


def save_config(cfg):
    with open(CONFIG_FILE, "w") as f:
        json.dump(cfg, f)


def download_file(url, dest, progress_callback=None):
    """Téléchargement avec progression."""
    def report(block_num, block_size, total_size):
        if progress_callback and total_size > 0:
            pct = min(100, int(block_num * block_size * 100 / total_size))
            progress_callback(pct)

    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req) as response:
        total = int(response.headers.get("Content-Length", 0))
        downloaded = 0
        with open(dest, "wb") as f:
            while True:
                chunk = response.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if progress_callback and total > 0:
                    progress_callback(min(100, int(downloaded * 100 / total)))


def extract_zip(zip_path, dest):
    with zipfile.ZipFile(zip_path, 'r') as z:
        z.extractall(dest)


def get_python_embed_dir():
    return os.path.join(DEPS_DIR, "python")


def get_python_exe():
    return os.path.join(get_python_embed_dir(), "python.exe")


def get_pip_exe():
    """Retourne le chemin du module pip dans le python embarqué."""
    py = get_python_exe()
    return [py, "-m", "pip"]


def setup_python_embed(progress_callback):
    """Télécharge et configure Python embeddable + pip."""
    py_dir = get_python_embed_dir()
    py_exe = get_python_exe()

    if os.path.exists(py_exe):
        return

    progress_callback("Téléchargement de Python embeddable...")

    # 1. Télécharger Python embeddable
    tmp_zip = os.path.join(DEPS_DIR, "python_embed.zip")
    download_file(PYTHON_EMBED_URL, tmp_zip,
                  lambda p: progress_callback(f"Python : {p}%"))

    os.makedirs(py_dir, exist_ok=True)
    extract_zip(tmp_zip, py_dir)
    os.remove(tmp_zip)

    # 2. Activer le support site-packages
    #    Le fichier python311._pth doit contenir "import site" (non commenté)
    pth_file = None
    for f in os.listdir(py_dir):
        if f.endswith("._pth"):
            pth_file = os.path.join(py_dir, f)
            break

    if pth_file:
        with open(pth_file, "r") as f:
            content = f.read()
        # Décommenter "import site" et ajouter Lib\site-packages
        content = content.replace("#import site", "import site")
        if "Lib\\site-packages" not in content:
            content = "Lib\\site-packages\n" + content
        with open(pth_file, "w") as f:
            f.write(content)

    # 3. Installer pip
    progress_callback("Installation de pip...")
    get_pip_path = os.path.join(py_dir, "get-pip.py")
    download_file(GET_PIP_URL, get_pip_path)

    subprocess.run(
        [py_exe, get_pip_path, "--no-warn-script-location"],
        check=True, capture_output=True, text=True
    )
    os.remove(get_pip_path)


def install_torch(progress_callback, use_cuda=False):
    """Installe PyTorch depuis les serveurs officiels."""
    py = get_python_exe()

    if use_cuda:
        progress_callback("Installation de PyTorch (GPU/CUDA)...")
        index = TORCH_CUDA_INDEX
        packages = ["torch", "torchaudio"]
    else:
        progress_callback("Installation de PyTorch (CPU)...")
        index = TORCH_CPU_INDEX
        packages = ["torch", "torchaudio"]

    cmd = [py, "-m", "pip", "install", "--no-cache-dir",
           "--index-url", index,
           "--extra-index-url", "https://pypi.org/simple/"] + packages

    process = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    # Lire la sortie en temps réel pour estimer la progression
    for line in process.stdout:
        if "Downloading" in line and "%" in line:
            # Extrait le pourcentage si pip l'affiche
            pass
    process.wait()

    if process.returncode != 0:
        raise RuntimeError(f"Échec de l'installation PyTorch (code {process.returncode})")


def install_demucs(progress_callback):
    """Installe demucs avec le support quantized (pour mdx_extra_q)."""
    py = get_python_exe()

    progress_callback("Installation de Demucs...")

    cmd = [py, "-m", "pip", "install", "--no-cache-dir",
           "demucs[quantized]", "soundfile"]

    process = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    process.wait()

    if process.returncode != 0:
        raise RuntimeError(f"Échec de l'installation Demucs (code {process.returncode})")


def install_ffmpeg(progress_callback):
    """Télécharge ffmpeg depuis gyan.dev (build officiel Windows)."""
    ffmpeg_dir = os.path.join(DEPS_DIR, "ffmpeg")
    ffmpeg_exe = os.path.join(ffmpeg_dir, "bin", "ffmpeg.exe")

    if os.path.exists(ffmpeg_exe):
        return

    progress_callback("Téléchargement de FFmpeg...")
    tmp = os.path.join(DEPS_DIR, "ffmpeg.zip")
    download_file(FFMPEG_URL, tmp, lambda p: progress_callback(f"FFmpeg : {p}%"))
    extract_zip(tmp, ffmpeg_dir)
    os.remove(tmp)

    # Supprime le dossier intermédiaire (ffmpeg-7.x-essentials_build)
    for item in os.listdir(ffmpeg_dir):
        item_path = os.path.join(ffmpeg_dir, item)
        if os.path.isdir(item_path) and "ffmpeg" in item.lower():
            # Déplace le contenu vers ffmpeg_dir directement
            for sub in os.listdir(item_path):
                shutil.move(os.path.join(item_path, sub), os.path.join(ffmpeg_dir, sub))
            os.rmdir(item_path)
            break


def install_ytdlp(progress_callback):
    """Télécharge yt-dlp depuis GitHub (release officielle)."""
    ytdlp_dir = os.path.join(DEPS_DIR, "yt-dlp")
    ytdlp_exe = os.path.join(ytdlp_dir, "yt-dlp.exe")

    if os.path.exists(ytdlp_exe):
        return

    progress_callback("Téléchargement de yt-dlp...")
    os.makedirs(ytdlp_dir, exist_ok=True)
    download_file(YTDLP_URL, ytdlp_exe, lambda p: progress_callback(f"yt-dlp : {p}%"))


def full_install(progress_callback, use_cuda=False):
    """Installation complète séquentielle."""
    os.makedirs(DEPS_DIR, exist_ok=True)

    progress_callback("Étape 1/5 : Python embeddable")
    setup_python_embed(progress_callback)

    progress_callback("Étape 2/5 : FFmpeg")
    install_ffmpeg(progress_callback)

    progress_callback("Étape 3/5 : yt-dlp")
    install_ytdlp(progress_callback)

    progress_callback("Étape 4/5 : PyTorch")
    install_torch(progress_callback, use_cuda=use_cuda)

    progress_callback("Étape 5/5 : Demucs")
    install_demucs(progress_callback)

    save_config({
        "installed": True,
        "version": "1.0",
        "cuda": use_cuda,
        "python_version": PYTHON_VERSION
    })


# ═══════════════════════════════════════════════════════════
#  CHEMINS DES EXÉCUTABLES
# ═══════════════════════════════════════════════════════════

def get_paths():
    return {
        "ffmpeg": os.path.join(DEPS_DIR, "ffmpeg", "bin", "ffmpeg.exe"),
        "yt-dlp": os.path.join(DEPS_DIR, "yt-dlp", "yt-dlp.exe"),
        "python_demucs": get_python_exe(),
    }


# ═══════════════════════════════════════════════════════════
#  UTILITAIRES (inchangés)
# ═══════════════════════════════════════════════════════════

DEMUCS_MODEL = "mdx_extra_q"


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
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        if result.stdout:
            write_log(log_path, "[STDOUT] " + result.stdout[-3000:])
        if result.stderr:
            write_log(log_path, "[STDERR] " + result.stderr[-3000:])
    except subprocess.CalledProcessError as e:
        write_log(log_path, f"[ERROR] {e.stderr}")
        raise


def get_youtube_title(url, ytdlp, log_path):
    try:
        result = subprocess.run(
            [ytdlp, "--print", "title", "--skip-download", url],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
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
    """
    Pitch-shift sans rubberband : asetrate + aresample + atempo.
    Fonctionne avec tout ffmpeg standard.
    """
    factor = 2 ** (semitones / 12)
    # Pour les gros décalages, atempo doit être dans [0.5, 2.0]
    # Si factor est hors plage, on chaîne plusieurs atempo
    tempo_correction = 1.0 / factor

    if tempo_correction < 0.5 or tempo_correction > 2.0:
        # Chaîne deux atempo pour rester dans la plage
        half = tempo_correction ** 0.5
        filter_str = f"asetrate=44100*{factor:.6f},aresample=44100,atempo={half:.6f},atempo={half:.6f}"
    else:
        filter_str = f"asetrate=44100*{factor:.6f},aresample=44100,atempo={tempo_correction:.6f}"

    run([ffmpeg, "-y", "-i", input_wav, "-af", filter_str, output_wav], log)


def change_tempo(input_wav, output_mp3, factor, ffmpeg, log):
    run([ffmpeg, "-y", "-i", input_wav, "-af", f"atempo={factor}",
         "-codec:a", "libmp3lame", "-b:a", "320k", output_mp3], log)


def separate_stems(input_wav, output_dir, python_demucs, log):
    """Lance demucs via le Python embarqué."""
    run([
        python_demucs, "-m", "demucs",
        "-n", DEMUCS_MODEL,
        "-o", output_dir,
        "--mp3",  # Sort directement en MP3 (évite la conversion post-hoc)
        input_wav
    ], log)


def mix_tracks(inputs, output, ffmpeg, log):
    filter_complex = f"amix=inputs={len(inputs)}:normalize=0:duration=longest"
    run([ffmpeg, "-y", *sum([["-i", x] for x in inputs], []),
         "-filter_complex", filter_complex,
         "-codec:a", "libmp3lame", "-b:a", "320k", output], log)


def find_stem(stems_dir, name):
    """Trouve un stem en .wav ou .mp3 (selon l'option --mp3 de demucs)."""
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
            suffix = f"_{semitones:+d}" if semitones else ""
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
        ytdlp = paths["yt-dlp"]
        py_demucs = paths["python_demucs"]

        write_log(log_path, "=== START PROCESS ===")

        is_youtube = input_path.startswith("http")

        if is_youtube:
            title = get_youtube_title(input_path, ytdlp, log_path)
            clean_title = normalize_filename(title, rename_underscores)
            temp_video = os.path.join(tempfile.gettempdir(), clean_title + ".mp4")

            run([ytdlp, "-f", "bestaudio/best",
                 "-x", "--audio-format", "mp3", "--audio-quality", "0",
                 "-o", temp_video + ".%(ext)s",
                 "--no-mtime", "--restrict-filenames", "--no-overwrites",
                 input_path], log_path)

            # yt-dlp avec -x crée un .mp3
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
        wav_shift = os.path.join(temp, f"{base_name}_shift.wav")

        extract_audio(input_path, wav_orig, ffmpeg, log_path)

        do_shift = (semitones != 0)
        if do_shift:
            pitch_shift(wav_orig, wav_shift, semitones, ffmpeg, log_path)

        # MP3 original
        mp3_orig = os.path.join(export_dir, f"{base_name}_original.mp3")
        run([ffmpeg, "-y", "-i", wav_orig, "-codec:a", "libmp3lame", "-b:a", "320k", mp3_orig], log_path)

        # MP3 transposé
        if do_shift:
            mp3_shift = os.path.join(export_dir, f"{base_name}_shift_{semitones:+d}.mp3")
            run([ffmpeg, "-y", "-i", wav_shift, "-codec:a", "libmp3lame", "-b:a", "320k", mp3_shift], log_path)

        # Versions ralenties
        for factor, enabled in tempo_options.items():
            if not enabled:
                continue
            pct = int(factor * 100)
            out_t = os.path.join(export_dir, f"{base_name}_tempo_{pct}pct.mp3")
            change_tempo(wav_orig, out_t, factor, ffmpeg, log_path)
            if do_shift:
                out_ts = os.path.join(export_dir, f"{base_name}_shift_{semitones:+d}_tempo_{pct}pct.mp3")
                change_tempo(wav_shift, out_ts, factor, ffmpeg, log_path)

        # Séparation des pistes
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
                demucs_out_s = os.path.join(stems_root, DEMUCS_MODEL, base_name + "_shift")
                stems_shift = os.path.join(stems_root, base_name + "_shift")
                if os.path.exists(demucs_out_s):
                    os.rename(demucs_out_s, stems_shift)
                create_backing_tracks(stems_shift, base_name, export_dir, semitones, ffmpeg, log_path, backing_options)

            create_backing_tracks(stems_orig, base_name, export_dir, 0, ffmpeg, log_path, backing_options)

            # Nettoyage du dossier intermédiaire demucs
            mdx_dir = os.path.join(stems_root, DEMUCS_MODEL)
            force_delete_folder(mdx_dir)

        # Nettoyage temp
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
    txt = scrolledtext.ScrolledText(win, width=110, height=40, font=("Consolas", 9))
    txt.pack(fill="both", expand=True, padx=5, pady=5)
    with open(log_path, "r", encoding="utf-8") as f:
        txt.insert("1.0", f.read())
    txt.tag_configure("error", foreground="red")
    for line_num in range(1, int(txt.index("end-1c").split(".")[0]) + 1):
        line = txt.get(f"{line_num}.0", f"{line_num}.end")
        if "[ERROR]" in line or "[FATAL]" in line:
            txt.tag_add("error", f"{line_num}.0", f"{line_num}.end")


# ═══════════════════════════════════════════════════════════
#  FENÊTRE D'INSTALLATION
# ═══════════════════════════════════════════════════════════

class InstallWindow:
    def __init__(self, root):
        self.root = root
        self.root.title("Première configuration de PlayWithStems")
        self.root.geometry("520x320")
        self.root.resizable(False, False)

        ttk.Label(root, text="🎵 Installation des composants",
                  font=("Segoe UI", 12, "bold")).pack(pady=(20, 5))

        # Détection GPU
        self.has_gpu, self.gpu_name = has_nvidia_gpu()
        gpu_ok, vram = has_enough_vram(4096)

        gpu_text = "Aucun GPU NVIDIA détecté"
        if self.has_gpu and gpu_ok:
            gpu_text = f"GPU détecté : {self.gpu_name} ({vram} Mo VRAM)"
        elif self.has_gpu:
            gpu_text = f"GPU détecté mais VRAM insuffisante ({vram} Mo)"

        ttk.Label(root, text=f"🖥️  {gpu_text}").pack(pady=5)

        # Choix CPU/GPU
        self.cuda_var = tk.BooleanVar(value=(self.has_gpu and gpu_ok))
        ttk.Checkbutton(root, text="Utiliser l'accélération GPU (plus rapide, téléchargement ~2,5 Go)",
                        variable=self.cuda_var).pack(pady=5)

        ttk.Label(root, text="CPU : ~300 Mo de téléchargement | GPU : ~2,8 Go",
                  foreground="gray", font=("Segoe UI", 8)).pack()

        self.status_var = tk.StringVar(value="Prêt à installer")
        ttk.Label(root, textvariable=self.status_var).pack(pady=10)

        self.progress = ttk.Progressbar(root, length=420, mode="determinate")
        self.progress.pack(pady=5)

        ttk.Button(root, text="🚀 Installer PlayWithStems", command=self.start_install).pack(pady=15)

    def start_install(self):
        use_cuda = self.cuda_var.get()
        threading.Thread(target=self._install, args=(use_cuda,), daemon=True).start()

    def _install(self, use_cuda):
        def callback(msg):
            self.root.after(0, lambda: self.status_var.set(msg))
            if "%" in msg:
                try:
                    pct = int(msg.split(":")[1].replace("%", "").strip())
                    self.root.after(0, lambda: self.progress.configure(value=pct))
                except (ValueError, IndexError):
                    pass

        try:
            full_install(callback, use_cuda=use_cuda)
            self.root.after(0, lambda: self.root.destroy())
            self.root.after(0, lambda: App())
        except Exception as e:
            self.root.after(0, lambda: messagebox.showerror(
                "Erreur d'installation",
                f"Impossible d'installer les composants :\n\n{e}\n\n"
                "Vérifiez votre connexion internet.\n"
                "Si le problème persiste, supprimez le dossier 'deps' et relancez."
            ))


# ═══════════════════════════════════════════════════════════
#  INTERFACE PRINCIPALE (identique à avant, raccourcie)
# ═══════════════════════════════════════════════════════════

class App:
    def __init__(self):
        self.root = TkinterDnD.Tk()
        self.root.title("Play With Stems 🎵")
        self.root.geometry("920x560")
        self.root.minsize(840, 480)

        icon_path = os.path.join(APP_DIR, "app.ico")
        if os.path.exists(icon_path):
            self.root.iconbitmap(icon_path)

        main = ttk.Frame(self.root)
        main.pack(fill="both", expand=True)
        left = ttk.Frame(main, padding=10)
        right = ttk.Frame(main, padding=10)
        left.pack(side="left", fill="both", expand=True)
        right.pack(side="right", fill="both", expand=True)

        self.apply_theme()
        self.build_ui(left, right)
        self.root.mainloop()

    def apply_theme(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#f5f5f5")
        style.configure("TLabelframe", background="#f5f5f5", foreground="#222")
        style.configure("TLabelframe.Label", background="#e8e8e8", foreground="#222",
                        font=("Segoe UI", 9, "bold"))
        style.configure("TLabel", background="#f5f5f5")
        style.configure("TButton", background="#e0e0e0", padding=6)
        style.configure("TCheckbutton", background="#f5f5f5")

    def build_ui(self, left, right):
        # Source
        box = ttk.LabelFrame(left, text="🎵 Source audio local ou URL YouTube")
        box.pack(fill="x", pady=6)
        self.input_box = tk.Text(box, height=4, width=65, font=("Segoe UI", 10))
        self.input_box.pack(pady=4, padx=5, fill="x")
        ttk.Button(box, text="📋 Coller", command=self.paste_clipboard).pack(pady=2)

        self.root.drop_target_register(DND_FILES)
        self.root.dnd_bind("<<Drop>>", self.drop)

        # Transposition
        box = ttk.LabelFrame(left, text="🎚️ Transposition (choix par demi-tons)")
        box.pack(fill="x", pady=6)
        self.semi_var = tk.IntVar(value=0)
        row = ttk.Frame(box)
        row.pack(pady=4)
        ttk.Spinbox(row, from_=-12, to=12, textvariable=self.semi_var, width=6).pack(side="left")
        ttk.Label(row, text="  (positif = plus aigu)").pack(side="left")

        # Export
        box = ttk.LabelFrame(left, text="📁 Dossier de destination")
        box.pack(fill="x", pady=6)
        self.export_var = tk.StringVar()
        ttk.Entry(box, textvariable=self.export_var).pack(fill="x", pady=4, padx=5)
        row = ttk.Frame(box)
        row.pack(pady=2)
        ttk.Button(row, text="📂 Choisir", command=self.choose_export).pack(side="left", padx=5)
        ttk.Button(row, text="📁 Ouvrir", command=self.open_export).pack(side="left", padx=5)

        # Options
        box = ttk.LabelFrame(right, text="⚙️ Options")
        box.pack(fill="x", pady=6)
        self.rename_auto_var = tk.BooleanVar(value=True)
        self.rename_underscores_var = tk.BooleanVar()
        self.stems_var = tk.BooleanVar(value=True)

        ttk.Checkbutton(box, text="Renommer automatiquement", variable=self.rename_auto_var).pack(anchor="w")
        ttk.Checkbutton(box, text="Remplacer les espaces par des _", variable=self.rename_underscores_var).pack(anchor="w")
        ttk.Checkbutton(box, text="Séparer les pistes (Demucs)", variable=self.stems_var).pack(anchor="w")

        # Tempo
        box = ttk.LabelFrame(right, text="⏱️ Versions ralenties")
        box.pack(fill="x", pady=6)
        self.tempo_vars = {}
        for pct in [80, 85, 90, 95]:
            var = tk.BooleanVar()
            self.tempo_vars[pct / 100] = var
            ttk.Checkbutton(box, text=f"{pct} %", variable=var).pack(anchor="w")

        # Backing tracks
        box = ttk.LabelFrame(right, text="🥁 Backing Tracks")
        box.pack(fill="x", pady=6)
        self.bt_vars = {}
        for label in ["Sans guitare", "Sans voix", "Sans batterie", "Sans basse", "Sans voix + guitare"]:
            var = tk.BooleanVar(value=True)
            self.bt_vars[label] = var
            ttk.Checkbutton(box, text=label, variable=var).pack(anchor="w")

        # Bouton
        bottom = ttk.Frame(self.root)
        bottom.pack(fill="x", pady=10)
        self.launch_btn = ttk.Button(bottom, text="🚀 Lancer le traitement", command=self.start)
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
        folder = self.export_var.get()
        if folder and os.path.isdir(folder):
            os.startfile(folder)

    def start(self):
        raw = self.input_box.get("1.0", "end")
        input_paths = [p.strip().strip('"') for p in raw.splitlines() if p.strip()]
        export_dir = self.export_var.get()

        if not input_paths:
            messagebox.showerror("Erreur", "Ajoutez au moins un fichier ou un lien YouTube.")
            return
        if not export_dir:
            messagebox.showerror("Erreur", "Choisissez un dossier d'export.")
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
            "Sans_Voix_Et_Sans_Guitare": self.bt_vars["Sans voix + guitare"].get(),
        }

        self.launch_btn.configure(state="disabled", text="⏳ Traitement en cours...")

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
                state="normal", text="🚀 Lancer le traitement"))

        threading.Thread(target=run_all, daemon=True).start()


# ═══════════════════════════════════════════════════════════
#  POINT D'ENTRÉE
# ═══════════════════════════════════════════════════════════

if __name__ == "__main__":
    cfg = load_config()
    if not cfg.get("installed"):
        root = tk.Tk()
        InstallWindow(root)
        root.mainloop()
    else:
        App()
