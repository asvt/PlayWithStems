import os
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

def force_delete_folder(path):
    """
    Supprime un dossier même s'il est en lecture seule,
    surveillé par OneDrive, ou contient des fichiers cachés.
    """
    if not os.path.exists(path):
        return

    def remove_readonly(func, p, exc):
        try:
            os.chmod(p, stat.S_IWRITE)
        except:
            pass
        func(p)

    shutil.rmtree(path, onerror=remove_readonly)


FFMPEG = "ffmpeg"
YTDLP = "yt-dlp"
DEMUCS_MODEL = "mdx_extra_q"


def write_log(log_path, content):
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(content + "\n")


def run(cmd, log_path):
    write_log(log_path, f"[CMD] {' '.join(cmd)}")
    try:
        result = subprocess.run(
            cmd,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        if result.stdout:
            write_log(log_path, "[STDOUT] " + result.stdout)
        if result.stderr:
            write_log(log_path, "[STDERR] " + result.stderr)
    except subprocess.CalledProcessError as e:
        write_log(log_path, "[ERROR] " + e.stderr)
        raise


def get_youtube_title(url, log_path):
    try:
        result = subprocess.run(
            [YTDLP, "--dump-json", "--skip-download", url],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        if result.stderr:
            write_log(log_path, "[yt-dlp ERROR] " + result.stderr)

        data = json.loads(result.stdout)
        title = data.get("title", "video")
        write_log(log_path, f"[INFO] YouTube title: {title}")
        return title
    except Exception as e:
        write_log(log_path, f"[WARN] Impossible de récupérer le titre YouTube: {e}")
        return "video"


def normalize_filename(name, underscores=False):
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = "".join(c if c.isalnum() or c in "-_ " else "_" for c in name)
    if underscores:
        name = name.replace(" ", "_")
    return name.strip("_")


def extract_audio(input_path, output_path, log):
    run([FFMPEG, "-y", "-i", input_path, "-vn", "-ac", "2", "-ar", "44100", output_path], log)


def pitch_shift(input_wav, output_wav, semitones, log):
    factor = 2 ** (semitones / 12)
    run([FFMPEG, "-y", "-i", input_wav, "-af", f"rubberband=pitch={factor}", output_wav], log)


def change_tempo(input_wav, output_mp3, factor, log):
    run([FFMPEG, "-y", "-i", input_wav, "-af", f"atempo={factor}", output_mp3], log)


def separate_stems(input_wav, output_dir, log):
    run([
        "python",
        "-m", "demucs",
        "-n", DEMUCS_MODEL,
        "-o", output_dir,
        input_wav
    ], log)


def mix_tracks(inputs, output, log):
    filter_complex = f"amix=inputs={len(inputs)}:normalize=0"
    run([FFMPEG, "-y", *sum([["-i", x] for x in inputs], []), "-filter_complex", filter_complex, output], log)


def convert_wav_to_mp3(wav_path, log):
    if not os.path.exists(wav_path):
        return None
    mp3_path = wav_path.replace(".wav", ".mp3")
    run([FFMPEG, "-y", "-i", wav_path, "-codec:a", "libmp3lame", "-b:a", "320k", mp3_path], log)
    try:
        os.remove(wav_path)
    except:
        pass
    return mp3_path


def convert_to_mp3_and_delete(wav_path, log):
    mp3_path = wav_path.replace(".wav", ".mp3")
    run([FFMPEG, "-y", "-i", wav_path, "-codec:a", "libmp3lame", "-b:a", "320k", mp3_path], log)
    try:
        os.remove(wav_path)
    except:
        pass
    return mp3_path


def create_backing_tracks(stems_dir, base, export_dir, semitones, log, options):
    v = convert_wav_to_mp3(os.path.join(stems_dir, "vocals.wav"), log)
    b = convert_wav_to_mp3(os.path.join(stems_dir, "bass.wav"), log)
    d = convert_wav_to_mp3(os.path.join(stems_dir, "drums.wav"), log)
    o = convert_wav_to_mp3(os.path.join(stems_dir, "other.wav"), log)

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
        stems = [s for s in stems if s]
        if enabled and stems:
            out_wav = os.path.join(backings_dir, f"{base}_{name}_{semitones:+d}.wav")
            mix_tracks(stems, out_wav, log)
            convert_to_mp3_and_delete(out_wav, log)


def process(input_path, semitones, export_dir, separate,
            rename_auto, rename_underscores,
            backing_options, tempo_options,
            log_path, gui):

    try:
        write_log(log_path, "=== START PROCESS ===")

        is_youtube = input_path.startswith("http")

        if is_youtube:
            title = get_youtube_title(input_path, log_path)
            clean_title = normalize_filename(title, rename_underscores)

            temp_video = os.path.join(tempfile.gettempdir(), clean_title + ".mp4").replace("\\", "/")

            run([
                YTDLP,
                "--js-runtime", "node",
                "--remux-video", "mp4",
                "-o", temp_video,
                "--no-mtime",
                "--restrict-filenames",
                "--no-overwrites",
                input_path
            ], log_path)

            if not os.path.exists(temp_video):
                write_log(log_path, "[FATAL] yt-dlp n'a pas téléchargé la vidéo.")
                show_log_window(log_path)
                return

            video_path = os.path.join(export_dir, clean_title + ".mp4").replace("\\", "/")
            os.replace(temp_video, video_path)

            input_path = video_path
            base_name = clean_title if rename_auto else os.path.splitext(os.path.basename(video_path))[0]
        else:
            base_name = os.path.splitext(os.path.basename(input_path))[0]

        temp = tempfile.mkdtemp()
        wav_orig = os.path.join(temp, f"{base_name}_orig.wav")
        wav_shift = os.path.join(temp, f"{base_name}_shift.wav")

        extract_audio(input_path, wav_orig, log_path)

        do_shift = (semitones != 0)
        if do_shift:
            pitch_shift(wav_orig, wav_shift, semitones, log_path)

        mp3_orig = os.path.join(export_dir, f"{base_name}_original.mp3")
        run([FFMPEG, "-y", "-i", wav_orig, mp3_orig], log_path)

        if do_shift:
            mp3_shift = os.path.join(export_dir, f"{base_name}_shift_{semitones:+d}.mp3")
            run([FFMPEG, "-y", "-i", wav_shift, mp3_shift], log_path)

        for factor, enabled in tempo_options.items():
            if enabled:
                pct = int(factor * 100)
                out_tempo = os.path.join(export_dir, f"{base_name}_tempo_{pct}pct.mp3")
                change_tempo(wav_orig, out_tempo, factor, log_path)

                if do_shift:
                    out_tempo_shift = os.path.join(export_dir, f"{base_name}_shift_{semitones:+d}_tempo_{pct}pct.mp3")
                    change_tempo(wav_shift, out_tempo_shift, factor, log_path)

        if separate:
            stems_root = os.path.join(export_dir, "PistesSeparees")
            os.makedirs(stems_root, exist_ok=True)

            separate_stems(wav_orig, stems_root, log_path)
            demucs_out = os.path.join(stems_root, DEMUCS_MODEL, base_name + "_orig")
            stems_orig = os.path.join(stems_root, base_name + "_orig")
            if os.path.exists(demucs_out):
                os.rename(demucs_out, stems_orig)

            if do_shift:
                separate_stems(wav_shift, stems_root, log_path)
                demucs_out_shift = os.path.join(stems_root, DEMUCS_MODEL, base_name + "_shift")
                stems_shift = os.path.join(stems_root, base_name + "_shift")
                if os.path.exists(demucs_out_shift):
                    os.rename(demucs_out_shift, stems_shift)
                create_backing_tracks(stems_shift, base_name, export_dir, semitones, log_path, backing_options)

            create_backing_tracks(stems_orig, base_name, export_dir, 0, log_path, backing_options)

            mdx_dir = os.path.join(stems_root, DEMUCS_MODEL)
            try:
                force_delete_folder(mdx_dir)
                write_log(log_path, "[INFO] Dossier mdx_extra_q supprimé (force).")
            except Exception as e:
                write_log(log_path, f"[WARN] Suppression forcée impossible : {e}")


        write_log(log_path, "=== END PROCESS ===")
        messagebox.showinfo("Terminé", "Traitement terminé.")

    except Exception as e:
        write_log(log_path, f"[FATAL] {str(e)}")
        show_log_window(log_path)


def show_log_window(log_path):
    win = tk.Toplevel()
    win.title("Logs")

    txt = scrolledtext.ScrolledText(win, width=100, height=40)
    txt.pack()

    with open(log_path, "r", encoding="utf-8") as f:
        txt.insert("1.0", f.read())


class App:
    def __init__(self):
        self.root = TkinterDnD.Tk()
        self.root.title("PlayStems = Isolation & Transposition 🎵 Backing Tracks & Tempo")
        self.root.geometry("900x520")
        self.root.minsize(820, 460)

        main = ttk.Frame(self.root)
        main.pack(fill="both", expand=True)

        left = ttk.Frame(main, padding=10)
        right = ttk.Frame(main, padding=10)
        left.pack(side="left", fill="both", expand=True)
        right.pack(side="right", fill="both", expand=True)

        self.apply_theme()

        box = ttk.LabelFrame(left, text="🎵 Source audio / YouTube")
        box.pack(fill="x", pady=6)

        self.input_box = tk.Text(box, height=4, width=70)
        self.input_box.pack(pady=4)

        ttk.Button(box, text="Coller", command=self.paste_clipboard).pack()

        self.root.drop_target_register(DND_FILES)
        self.root.dnd_bind("<<Drop>>", self.drop)

        box = ttk.LabelFrame(left, text="🎚️ Transposition (demi-tons)")
        box.pack(fill="x", pady=6)

        self.semi_var = tk.IntVar(value=0)
        ttk.Spinbox(box, from_=-12, to=12, textvariable=self.semi_var, width=6).pack(pady=4)

        box = ttk.LabelFrame(left, text="📁 Dossier d'export")
        box.pack(fill="x", pady=6)

        self.export_var = tk.StringVar()
        ttk.Entry(box, textvariable=self.export_var).pack(fill="x", pady=4)

        row = ttk.Frame(box)
        row.pack()
        ttk.Button(row, text="Choisir", command=self.choose_export).pack(side="left", padx=5)
        ttk.Button(row, text="Ouvrir", command=self.open_export).pack(side="left", padx=5)

        box = ttk.LabelFrame(right, text="⚙️ Options")
        box.pack(fill="x", pady=6)

        self.rename_auto_var = tk.BooleanVar()
        self.rename_underscores_var = tk.BooleanVar()
        self.stems_var = tk.BooleanVar()

        ttk.Checkbutton(box, text="Renommer automatiquement", variable=self.rename_auto_var).pack(anchor="w")
        ttk.Checkbutton(box, text="Espaces → _", variable=self.rename_underscores_var).pack(anchor="w")
        ttk.Checkbutton(box, text="Séparer les pistes (Demucs)", variable=self.stems_var).pack(anchor="w")

        box = ttk.LabelFrame(right, text="⏱️ Versions ralenties")
        box.pack(fill="x", pady=6)

        self.tempo_80 = tk.BooleanVar()
        self.tempo_85 = tk.BooleanVar()
        self.tempo_90 = tk.BooleanVar()
        self.tempo_95 = tk.BooleanVar()

        ttk.Checkbutton(box, text="80 %", variable=self.tempo_80).pack(anchor="w")
        ttk.Checkbutton(box, text="85 %", variable=self.tempo_85).pack(anchor="w")
        ttk.Checkbutton(box, text="90 %", variable=self.tempo_90).pack(anchor="w")
        ttk.Checkbutton(box, text="95 %", variable=self.tempo_95).pack(anchor="w")

        box = ttk.LabelFrame(right, text="🥁 Backing Tracks")
        box.pack(fill="x", pady=6)

        self.bt_Sans_Guitare = tk.BooleanVar()
        self.bt_Sans_Voix = tk.BooleanVar()
        self.bt_Sans_Batterie = tk.BooleanVar()
        self.bt_Sans_Basse = tk.BooleanVar()
        self.bt_Sans_Voix_Et_Sans_Guitare = tk.BooleanVar()

        ttk.Checkbutton(box, text="Sans guitare", variable=self.bt_Sans_Guitare).pack(anchor="w")
        ttk.Checkbutton(box, text="Sans voix", variable=self.bt_Sans_Voix).pack(anchor="w")
        ttk.Checkbutton(box, text="Sans batterie", variable=self.bt_Sans_Batterie).pack(anchor="w")
        ttk.Checkbutton(box, text="Sans basse", variable=self.bt_Sans_Basse).pack(anchor="w")
        ttk.Checkbutton(box, text="Sans voix + guitare", variable=self.bt_Sans_Voix_Et_Sans_Guitare).pack(anchor="w")

        bottom = ttk.Frame(self.root)
        bottom.pack(fill="x")
        ttk.Button(bottom, text="🚀 Lancer le traitement", command=self.start).pack(pady=10)

        self.root.mainloop()

    def apply_theme(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#f7f7f7")
        style.configure("TLabelframe", background="#f7f7f7", foreground="#333")
        style.configure("TLabelframe.Label", background="#e6e6e6", foreground="#333")
        style.configure("TLabel", background="#f7f7f7", foreground="#333")
        style.configure("TButton", background="#e6e6e6", foreground="#333", padding=6)

    def paste_clipboard(self):
        try:
            text = self.root.clipboard_get()
            if not isinstance(text, str) or text.strip() == "":
                messagebox.showwarning("Presse‑papier vide", "Le presse‑papier ne contient aucun texte.")
                return
            self.input_box.insert("end", text.strip() + "\n")
        except tk.TclError:
            messagebox.showwarning(
                "Presse‑papier incompatible",
                "Le presse‑papier ne contient pas de texte (image, fichier ou contenu non‑texte)."
            )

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
        input_paths = [p.strip() for p in raw.splitlines() if p.strip()]

        semitones = self.semi_var.get()
        export_dir = self.export_var.get()
        separate = self.stems_var.get()

        rename_auto = self.rename_auto_var.get()
        rename_underscores = self.rename_underscores_var.get()

        backing_options = {
            "Sans_Guitare": self.bt_Sans_Guitare.get(),
            "Sans_Voix": self.bt_Sans_Voix.get(),
            "Sans_Batterie": self.bt_Sans_Batterie.get(),
            "Sans_Basse": self.bt_Sans_Basse.get(),
            "Sans_Voix_Et_Sans_Guitare": self.bt_Sans_Voix_Et_Sans_Guitare.get(),
        }

        tempo_options = {
            0.80: self.tempo_80.get(),
            0.85: self.tempo_85.get(),
            0.90: self.tempo_90.get(),
            0.95: self.tempo_95.get(),
        }

        if not input_paths or not export_dir:
            messagebox.showerror("Erreur", "Veuillez remplir tous les champs.")
            return

        for path in input_paths:
            log_path = os.path.join(
                export_dir,
                f"log_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}_{normalize_filename(os.path.basename(path))}.txt"
            )

            process(
                path,
                semitones,
                export_dir,
                separate,
                rename_auto,
                rename_underscores,
                backing_options,
                tempo_options,
                log_path,
                self
            )


if __name__ == "__main__":
    App()
