#!/usr/bin/env python3
"""Tampilan web lokal untuk mode project Clippo (clip-pro).

Jalankan:  python project_app.py   lalu buka http://127.0.0.1:7860
Semua tombol memanggil perintah yang sama dengan CLI project.py.
Proses lama (unduh bahan, cari segmen, render) menampilkan output
berjalan + penanda waktu, jadi kelihatan hidup selama menunggu.
"""
import os
import queue
import subprocess
import sys
import threading
import time

# Lingkungan VM ini punya entri proxy aneh ("[::1]") yang membuat httpx
# (dipakai gradio) gagal parse; bersihkan sebelum gradio diimpor.
for _k in ("no_proxy", "NO_PROXY"):
    if _k in os.environ:
        os.environ[_k] = ",".join(
            e for e in os.environ[_k].split(",") if "[" not in e)

from pathlib import Path  # noqa: E402

import gradio as gr  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import project_manifest  # noqa: E402
import transkrip_editor  # noqa: E402

APP_CSS = """
:root {
    --ink: #1d2b27;
    --muted: #687871;
    --paper: #f2f5f2;
    --surface: #ffffff;
    --line: #dce4df;
    --green: #176b58;
    --green-dark: #105544;
    --lime: #d9ef83;
    --coral: #e87558;
}

body, .gradio-container {
    color: var(--ink) !important;
    font-family: "Montserrat", "Noto Sans", sans-serif !important;
    color-scheme: light !important;
}

.gradio-container {
    max-width: 100% !important;
    background-color: var(--paper) !important;
    background-image: linear-gradient(rgba(29, 43, 39, .025) 1px, transparent 1px),
                                        linear-gradient(90deg, rgba(29, 43, 39, .025) 1px, transparent 1px) !important;
    background-size: 28px 28px !important;
}

.gradio-container .main {
    max-width: 1320px !important;
    margin: 0 auto !important;
    padding: 28px clamp(16px, 4vw, 56px) 64px !important;
}

.app-header {
    display: flex;
    align-items: center;
    gap: 18px;
    margin: 0 0 26px;
    padding: 24px 0 27px;
    border-bottom: 1px solid var(--line);
}

.brand-stamp {
    display: grid;
    width: 52px;
    height: 52px;
    flex: 0 0 52px;
    place-items: center;
    border-radius: 7px;
    background: var(--green);
    color: #fff;
    font-size: 17px;
    font-weight: 800;
    letter-spacing: 0;
}

.brand-copy { flex: 1; min-width: 0; }
.brand-eyebrow, .header-meta {
    color: var(--green);
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1px;
    text-transform: uppercase;
}
.brand-copy h1 {
    margin: 5px 0 3px;
    color: var(--ink);
    font-size: 27px;
    font-weight: 750;
    line-height: 1.2;
}
.brand-copy p { margin: 0; color: var(--muted); font-size: 14px; }
.header-meta { white-space: nowrap; }
.header-meta span {
    display: inline-block;
    width: 8px;
    height: 8px;
    margin-right: 7px;
    border-radius: 50%;
    background: #64a77b;
    vertical-align: 1px;
}

.step-heading {
    margin: 34px 0 14px !important;
    padding-top: 18px !important;
    border-top: 1px solid var(--line);
}
.step-heading h2 {
    margin: 0 !important;
    color: var(--ink) !important;
    font-size: 17px !important;
    font-weight: 750 !important;
    letter-spacing: 0 !important;
}
.step-heading h2::first-letter { color: var(--green); }

.gradio-container .block,
.gradio-container .form {
    background-color: transparent !important;
}

.gradio-container button {
    min-height: 42px;
    border-radius: 6px !important;
    font-weight: 650 !important;
    transition: background-color .16s ease, border-color .16s ease, transform .16s ease;
}
.gradio-container button:not(.primary) {
    border: 1px solid var(--line) !important;
    background: var(--surface) !important;
    color: var(--ink) !important;
}
.gradio-container button:hover { transform: translateY(-1px); }
.gradio-container button.primary,
.gradio-container .primary-action button {
    border-color: var(--green) !important;
    background: var(--green) !important;
    color: #fff !important;
}
.gradio-container button.primary:hover,
.gradio-container .primary-action button:hover { background: var(--green-dark) !important; }

.gradio-container input:not([type="checkbox"]):not([type="radio"]),
.gradio-container textarea,
.gradio-container select,
.gradio-container [role="listbox"] {
    border-color: var(--line) !important;
    border-radius: 5px !important;
    background: var(--surface) !important;
    color: var(--ink) !important;
}
.gradio-container input[type="checkbox"],
.gradio-container input[type="radio"] { accent-color: var(--green) !important; }
.gradio-container input:focus, .gradio-container textarea:focus {
    border-color: var(--green) !important;
    box-shadow: 0 0 0 2px rgba(23, 107, 88, .12) !important;
}
.gradio-container label, .gradio-container .wrap > label {
    color: #35453e !important;
    font-weight: 650 !important;
}
.gradio-container label span { color: #35453e !important; }
.gradio-container label.show_textbox_border {
    border-color: var(--line) !important;
}
.gradio-container fieldset.block > span {
    color: var(--muted) !important;
}
.gradio-container .transcript-selector .container > span {
    color: var(--ink) !important;
}
.gradio-container .transcript-selector .wrap {
    border-color: var(--line) !important;
    border-radius: 6px !important;
    background: var(--surface) !important;
}
.gradio-container fieldset.result-mode > span,
.gradio-container fieldset.caption-mode > span {
    color: var(--muted) !important;
}
.gradio-container fieldset.result-mode label,
.gradio-container fieldset.caption-mode label {
    border: 1px solid var(--line) !important;
    border-radius: 5px !important;
    background: var(--surface) !important;
}
.gradio-container fieldset.result-mode label.selected,
.gradio-container fieldset.caption-mode label.selected {
    border-color: var(--green) !important;
    background: #e8f2ed !important;
}
.gradio-container fieldset.result-mode label span,
.gradio-container fieldset.caption-mode label span {
    color: var(--ink) !important;
}
.gradio-container .status-output textarea {
    min-height: 96px;
    background: #eaf1ec !important;
    font-family: "DejaVu Sans Mono", monospace !important;
    font-size: 12px !important;
}
.gradio-container .prose,
.gradio-container .prose p,
.gradio-container .prose li,
.gradio-container .prose span {
    color: var(--muted) !important;
}
.gradio-container .prose strong,
.gradio-container .prose b { color: var(--ink) !important; }
.gradio-container .prose code { color: var(--green-dark) !important; }

@media (max-width: 700px) {
    .gradio-container .main { padding: 16px 14px 40px !important; }
    .app-header { align-items: flex-start; gap: 12px; padding: 14px 0 20px; }
    .brand-stamp { width: 42px; height: 42px; flex-basis: 42px; }
    .brand-copy h1 { font-size: 21px; }
    .brand-copy p { font-size: 12px; }
    .header-meta { display: none; }
    .step-heading { margin-top: 26px !important; }
}
"""


# ---------------------------------------------------------------- util
def _baca(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def _stream_cmd(args):
    """Jalankan CLI project.py sebagai subprocess; yield teks output
    yang terus bertambah (dengan penanda 'masih jalan' + detik berjalan)
    supaya tombol lama tidak terasa menggantung."""
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONUTF8="1")
    proc = subprocess.Popen(
        [sys.executable, str(HERE / "project.py"), *[str(a) for a in args]],
        cwd=str(HERE), env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1)
    q = queue.Queue()

    def reader():
        try:
            while True:
                chunk = proc.stdout.read(1)
                if not chunk:
                    break
                q.put(chunk)
        finally:
            q.put(None)

    threading.Thread(target=reader, daemon=True).start()
    buf = ""
    mulai = time.time()
    terakhir = 0.0
    selesai = False
    while not selesai:
        try:
            chunk = q.get(timeout=1.0)
            if chunk is None:
                selesai = True
            else:
                buf += chunk
        except queue.Empty:
            pass
        kini = time.time()
        if selesai or kini - terakhir >= 1.0:
            terakhir = kini
            teks = buf.replace("\r", "\n")
            if not selesai:
                teks += f"\n... masih jalan ({int(kini - mulai)} dtk) ..."
            yield teks[-6000:]
    proc.wait()


def _run_cmd(args):
    """Jalankan perintah singkat sampai selesai, kembalikan outputnya."""
    hasil = ""
    for teks in _stream_cmd(args):
        hasil = teks
    return hasil


# ---------------------------------------------------------------- handler
def buat_baru(folder, nama):
    folder = (folder or "").strip()
    nama = (nama or "").strip()
    if not folder or not nama:
        return "Isi dulu Folder project dan Nama campaign."
    try:
        p = project_manifest.buat_template(folder, nama)
    except Exception as e:
        return f"Gagal: {e}"
    return (f"Project dibuat: {p}\nIsi project.yaml (sumber, hashtag, produk) "
            "dan brief.txt, lalu jalankan: fetch, analyze")


def muat(folder):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project.", "", "", ""
    d = Path(folder)
    if not (d / "project.yaml").exists():
        return f"project.yaml tidak ditemukan di {folder}", "", "", ""
    ringkasan = _baca(d / "ringkasan-brief.md")
    return (f"Project dimuat: {folder}",
            _baca(d / "project.yaml"),
            _baca(d / "brief.txt"), ringkasan)


def simpan_yaml(folder, isi):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project."
    p = Path(folder) / "project.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(isi or "", encoding="utf-8")
    return f"project.yaml disimpan: {p}"


def simpan_brief(folder, isi):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project."
    p = Path(folder) / "brief.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(isi or "", encoding="utf-8")
    return f"brief.txt disimpan: {p}"


def pilih_folder():
    """Buka dialog pemilih folder bawaan Windows (server jalan lokal,
    jadi dialog muncul di desktop pengguna). Kembalikan (folder, pesan)."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askdirectory(title="Pilih folder project")
        root.destroy()
    except Exception as e:  # tkinter tidak tersedia di mesin ini
        return gr.skip(), (f"Pemilih folder tidak bisa dibuka ({e}). "
                           "Ketik path foldernya manual aja.")
    if not path:
        return gr.skip(), gr.skip()
    return path.replace("/", "\\"), f"Folder dipilih: {path}"


def _isi_upload(berkas):
    if not berkas:
        return None
    if isinstance(berkas, (list, tuple)):
        berkas = berkas[0] if berkas else None
    path = getattr(berkas, "name", berkas)
    if not path:
        return None
    return Path(str(path)).read_text(encoding="utf-8", errors="replace")


def pakai_upload_yaml(folder, berkas):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project.", gr.skip()
    try:
        isi = _isi_upload(berkas)
    except OSError as e:
        return f"Gagal membaca file upload: {e}", gr.skip()
    if isi is None:
        return "Pilih dulu file project.yaml-nya.", gr.skip()
    return simpan_yaml(folder, isi), isi


def pakai_upload_brief(folder, berkas):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project.", gr.skip()
    try:
        isi = _isi_upload(berkas)
    except OSError as e:
        return f"Gagal membaca file upload: {e}", gr.skip()
    if isi is None:
        return "Pilih dulu file brief-nya.", gr.skip()
    return simpan_brief(folder, isi), isi


CONFIG_PATH = HERE / "config.yaml"


def _gemini_dari_file():
    import yaml
    try:
        data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
        return data.get("gemini") or {}
    except Exception:
        return {}


def _status_key():
    if os.environ.get("GEMINI_API_KEY"):
        return "API key: terisi dari environment (GEMINI_API_KEY)"
    key = str(_gemini_dari_file().get("api_key") or "")
    return ("API key: sudah terisi" if key else
            "API key: belum diisi — analisa tetap jalan mode offline")


def simpan_gemini_ui(aktif, key_baru, model):
    """Simpan blok gemini: di config.yaml (blok lain tidak diubah).
    Key kosong = key lama dipertahankan."""
    import re
    import yaml
    key_baru = (key_baru or "").strip()
    model = (model or "").strip()
    lama = _gemini_dari_file()
    key = key_baru if key_baru else str(lama.get("api_key") or "")
    model_final = model or str(lama.get("model") or "gemini-flash-latest")
    blok = yaml.safe_dump(
        {"gemini": {"enabled": bool(aktif), "api_key": key,
                    "model": model_final}},
        allow_unicode=True, sort_keys=False)
    try:
        teks = (CONFIG_PATH.read_text(encoding="utf-8")
                if CONFIG_PATH.exists() else "")
        pola = re.compile(r"(?m)^gemini:\n(?:[ \t]+.*\n?)*")
        if pola.search(teks):
            teks = pola.sub(blok, teks, count=1)
        else:
            teks = teks.rstrip() + "\n\n" + blok
        CONFIG_PATH.write_text(teks, encoding="utf-8")
    except OSError as e:
        return f"Gagal menyimpan pengaturan Gemini: {e}", gr.skip(), gr.skip()
    pesan = (f"Pengaturan Gemini disimpan. Model: {model_final}. "
             f"API key: {'sudah terisi' if key else 'belum diisi'}. "
             "Langsung berlaku, tidak perlu restart UI.")
    return pesan, _status_key(), ""


def unduh_bahan(folder):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project."
        return
    yield from _stream_cmd(["fetch", folder])


def analisa(folder, pakai_gemini):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project.", ""
        return
    args = ["analyze", folder] + ([] if pakai_gemini else ["--tanpa-gemini"])
    terakhir = ""
    for teks in _stream_cmd(args):
        terakhir = teks
        yield teks, ""
    yield terakhir, _baca(Path(folder) / "ringkasan-brief.md")


def _daftar_kandidat(folder):
    import json
    p = Path(folder) / "kandidat-segmen.json"
    if not p.exists():
        return "", []
    data = json.loads(p.read_text(encoding="utf-8"))
    # Format resmi dari segment_selector: list langsung. Dict
    # {"kandidat": [...]} diterima juga untuk jaga-jaga.
    items = data.get("kandidat", []) if isinstance(data, dict) else data
    baris, pilihan = [], []
    for k in items:
        label = (f"{k['id']} — {k['file']} {k['mulai']}–{k['selesai']}s "
                 f"(skor {k['skor']})")
        baris.append(label + "\n    " + "; ".join(k.get("alasan", [])))
        pilihan.append(label)
    return "\n".join(baris), pilihan


def cari_kandidat(folder):
    folder = (folder or "").strip()
    kosong = gr.CheckboxGroup(choices=[], value=[])
    if not folder:
        yield "Isi dulu Folder project.", "", kosong
        return
    terakhir = ""
    for teks in _stream_cmd(["select", folder]):
        terakhir = teks
        yield teks, "", kosong
    daftar, pilihan = _daftar_kandidat(folder)
    yield terakhir, daftar, gr.CheckboxGroup(choices=pilihan, value=[])


def setujui(folder, terpilih):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project."
    ids = [str(t).split(" ")[0] for t in (terpilih or [])]
    if not ids:
        return "Centang dulu segmen yang disetujui."
    return _run_cmd(["approve", folder, ",".join(ids)])


def segarkan_transkrip(folder):
    folder = (folder or "").strip()
    if not folder:
        return gr.update(choices=[], value=None)
    status = transkrip_editor.status_stem(folder)
    pilihan = [(f"{s['stem']} — "
                + ("sudah diedit ✓" if s["sudah_diedit"]
                   else "belum diedit"), s["stem"])
               for s in status]
    return gr.update(choices=pilihan,
                     value=pilihan[0][1] if pilihan else None)


def muat_isi_transkrip(folder, stem):
    folder = (folder or "").strip()
    if not folder or not stem:
        return "Pilih dulu file transkripnya (klik Muat Daftar File).", ""
    try:
        teks = transkrip_editor.muat_teks(folder, stem)
    except Exception as e:  # noqa: BLE001
        return f"Gagal memuat transkrip: {e}", ""
    pesan = (f"Transkrip {stem} dimuat — perbaiki kata yang salah, "
             "lalu klik Simpan Transkrip.")
    cek = transkrip_editor.kandidat_cek_teks(folder, stem)
    if cek:
        daftar = ", ".join(
            f"{k['id']} (skor {k['skor']}, detik "
            f"{k['mulai']}–{k['selesai']})" for k in cek)
        pesan += (f"\n⚠ CEK TEKSNYA: file ini berisi kandidat skor "
                  f"tertinggi — pastikan teksnya benar: {daftar}")
    return pesan, teks


def cari_ganti_ui(folder, cari, ganti):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project.", gr.skip()
    if not (cari or "").strip():
        return "Isi dulu kata yang dicari.", gr.skip()
    try:
        hasil = transkrip_editor.cari_ganti_semua(
            folder, cari.strip(), ganti or "")
    except Exception as e:  # noqa: BLE001
        return f"Gagal cari & ganti: {e}", gr.skip()
    total = hasil.pop("_total", 0)
    if not total:
        return (f"Tidak ada kemunculan '{cari}' di semua transkrip.",
                gr.skip())
    rincian = ", ".join(f"{s}: {n} segmen" for s, n in hasil.items())
    return (f"Cari & ganti selesai: '{cari}' -> '{ganti or ''}' di "
            f"{total} segmen ({rincian}).", segarkan_transkrip(folder))


def saran_ui(folder, stem):
    folder = (folder or "").strip()
    if not folder or not stem:
        return "Pilih dulu file transkripnya."
    try:
        saran = transkrip_editor.saran_perbaikan(folder, stem)
    except Exception as e:  # noqa: BLE001
        return f"Gagal membuat saran: {e}"
    if not saran:
        return ("Tidak ada saran: tidak ditemukan kata yang mirip "
                "kamus brief di transkrip ini.")
    baris = ["Saran perbaikan ejaan (dari kamus brief) — saran saja, "
             "tidak ada yang diubah otomatis:",
             "Terapkan lewat kotak Cari & Ganti di atas bila setuju.", ""]
    for s in saran:
        baris.append(f"- '{s['kata']}' -> '{s['saran']}' "
                     f"({s['jumlah']}x muncul)")
    return "\n".join(baris)


def simpan_isi_transkrip(folder, stem, teks):
    folder = (folder or "").strip()
    if not folder or not stem:
        return "Pilih dulu file transkripnya."
    try:
        diubah, total = transkrip_editor.terapkan(folder, stem, teks or "")
    except Exception as e:  # noqa: BLE001
        return f"Gagal menyimpan transkrip: {e}"
    if not diubah:
        return f"Transkrip {stem}: tidak ada perubahan teks."
    return (f"Transkrip {stem} tersimpan: {diubah} dari {total} segmen "
            "diperbaiki. Caption render berikutnya memakai teks baru ini.")


def render_klip(folder, mode_caption):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project."
        return
    args = ["build", folder]
    if mode_caption == "Nyala":
        args.append("--caption")
    elif mode_caption == "Mati":
        args.append("--tanpa-caption")
    yield from _stream_cmd(args)


def tampil_kelompok(folder, ulang=False):
    """Muat kelompok-video.json (atau usulkan) ke kotak teks kelompok."""
    import grouping
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project.", ""
    try:
        if ulang:
            (Path(folder) / grouping.FILE_KELOMPOK).unlink(missing_ok=True)
        kelompok = grouping.muat_atau_usulkan(folder)
    except Exception as e:  # noqa: BLE001
        return f"Gagal membuat kelompok: {e}", ""
    return (f"{len(kelompok)} kelompok video. Atur susunannya di "
            "kotak di bawah (satu baris per video: 'video 1: S01, S03'), "
            "lalu klik Simpan Kelompok.",
            grouping.ke_teks(kelompok))


def simpan_kelompok_ui(folder, teks):
    import grouping
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project."
    p = Path(folder) / "segmen-terpilih.json"
    if not p.exists():
        return "Belum ada segmen terpilih — jalankan approve dulu."
    import json
    ids = {k["id"] for k in
           json.loads(p.read_text(encoding="utf-8"))["terpilih"]}
    try:
        kelompok = grouping.dari_teks(teks or "", ids)
    except ValueError as e:
        return f"Kelompok tidak valid: {e}"
    grouping.simpan(folder, kelompok)
    return (f"Kelompok tersimpan: {len(kelompok)} video, "
            f"{sum(len(g['segmen']) for g in kelompok)} segmen.")


def jalankan_hasil(folder, mode_hasil, mode_caption):
    """Jalankan mode terpilih: Potong Saja (cutter) atau Reframe
    vertikal (build lama)."""
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project."
        return
    if mode_hasil and mode_hasil.startswith("Potong"):
        yield from _stream_cmd(["cut", folder])
        return
    yield from render_klip(folder, mode_caption)


def cek_kepatuhan(folder):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project.", ""
        return
    terakhir = ""
    for teks in _stream_cmd(["check", folder]):
        terakhir = teks
        yield teks, ""
    yield terakhir, _baca(Path(folder) / "laporan-kepatuhan.md")


def buat_paket(folder):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project."
        return
    yield from _stream_cmd(["pack", folder])


def buat_panduan(folder):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project.", ""
        return
    terakhir = ""
    for teks in _stream_cmd(["guide", folder]):
        terakhir = teks
        yield teks, ""
    yield terakhir, _baca(Path(folder) / "output" / "panduan-edit.md")


# ---------------------------------------------------------------- UI
def build_ui():
    with gr.Blocks(title="Clip-Pro — Project Studio",
                   elem_id="clippro-app") as demo:
        gr.HTML(
            '<header class="app-header">'
            '<div class="brand-stamp">CP</div>'
            '<div class="brand-copy">'
            '<div class="brand-eyebrow">CLIP-PRO / LOCAL STUDIO</div>'
            '<h1>Project workspace</h1>'
            '<p>Kelola bahan, pilih segmen, lalu siapkan hasil produksi.</p>'
            '</div>'
            '<div class="header-meta"><span></span>Local pipeline</div>'
            '</header>'
        )
        gr.Markdown("## 01 / Project", elem_classes=["step-heading"])
        with gr.Row(elem_classes=["project-fields"]):
            folder = gr.Textbox(label="Folder project",
                                placeholder="mis. projects/protabumin")
            btn_pilih = gr.Button("Pilih Folder…")
            nama = gr.Textbox(label="Nama campaign (untuk project baru)")
        with gr.Row():
            btn_baru = gr.Button("Buat Project Baru")
            btn_muat = gr.Button("Muat Project", variant="primary")
        status = gr.Textbox(label="Aktivitas", lines=4,
                            elem_classes=["status-output"])

        with gr.Accordion("📄 Lihat / edit project.yaml & brief.txt",
                          open=False):
            yaml_box = gr.Textbox(label="project.yaml", lines=14)
            btn_yaml = gr.Button("Simpan project.yaml")
            up_yaml = gr.File(label="Upload file project.yaml",
                              file_count="single", type="filepath",
                              file_types=[".yaml", ".yml", ".txt"])
            btn_up_yaml = gr.Button("Pakai file upload untuk project.yaml")
            brief_box = gr.Textbox(label="brief.txt", lines=14)
            btn_brief = gr.Button("Simpan brief.txt")
            up_brief = gr.File(label="Upload file brief (.txt)",
                               file_count="single", type="filepath",
                               file_types=[".txt", ".md"])
            btn_up_brief = gr.Button("Pakai file upload untuk brief.txt")

        _g0 = _gemini_dari_file()
        with gr.Accordion("⚙ Pengaturan Gemini", open=False):
            g_aktif = gr.Checkbox(label="Gemini aktif",
                                  value=bool(_g0.get("enabled", True)))
            g_key = gr.Textbox(
                label="API key Gemini (kosongkan bila tidak diubah)",
                type="password",
                placeholder="paste API key Gemini di sini")
            g_key_status = gr.Textbox(label="Status API key",
                                      interactive=False, value=_status_key())
            g_model = gr.Textbox(
                label="Model Gemini",
                value=str(_g0.get("model") or "gemini-flash-latest"))
            btn_gemini = gr.Button("Simpan Pengaturan Gemini")

        gr.Markdown("## 02 / Bahan dan brief", elem_classes=["step-heading"])
        with gr.Row():
            btn_fetch = gr.Button("Unduh Bahan (fetch)")
            cb_gemini = gr.Checkbox(
                label="Perkaya analisa pakai Gemini (bila API key diatur)",
                value=True)
            btn_analyze = gr.Button("Analisa Brief (analyze)")
        ringkasan = gr.Textbox(label="Ringkasan brief", lines=10)

        gr.Markdown("## 03 / Pilih segmen", elem_classes=["step-heading"])
        btn_select = gr.Button("Cari Kandidat Segmen (select)")
        daftar = gr.Textbox(label="Daftar kandidat + alasan skor", lines=10)
        centang = gr.CheckboxGroup(label="Centang segmen yang disetujui",
                                   choices=[])
        btn_approve = gr.Button("Setujui Pilihan (approve)")

        with gr.Accordion("Edit Transkrip (opsional — perbaiki teks "
                          "Whisper sebelum produksi)", open=False):
            gr.Markdown(
                "Satu baris = satu segmen; penanda «waktu» di awal baris "
                "hanya penunjuk, jangan tambah/hapus baris. Setelah "
                "menyimpan, klik **Cari Kandidat Segmen** lagi bila skor "
                "kandidat mau dihitung ulang dari teks bersih (cepat, "
                "tanpa transkrip ulang). Daftar file menandai mana "
                "yang **sudah diedit**; kandidat skor tertinggi ditandai "
                "**CEK TEKSNYA** saat file-nya dimuat.")
            with gr.Row():
                dd_transkrip = gr.Dropdown(
                    label="File transkrip", choices=[], scale=2,
                    elem_classes=["transcript-selector"])
                btn_trans_list = gr.Button("Muat Daftar File")
                btn_trans_load = gr.Button("Muat Isi")
            txt_transkrip = gr.Textbox(
                label="Isi transkrip", lines=12, max_lines=30)
            btn_trans_save = gr.Button("Simpan Transkrip")
            gr.Markdown("**Cari & ganti di SEMUA transkrip sekaligus** "
                        "(mis. perbaiki satu kata yang salah eja "
                        "berulang di banyak bahan):")
            with gr.Row():
                cg_cari = gr.Textbox(label="Cari", scale=2)
                cg_ganti = gr.Textbox(label="Ganti jadi", scale=2)
                btn_cg = gr.Button("Cari & Ganti Semua")
            btn_saran = gr.Button("Lihat Saran Ejaan dari Kamus Brief")
            txt_saran = gr.Textbox(label="Saran perbaikan ejaan",
                                   lines=6)

        gr.Markdown("## 04 / Hasilkan", elem_classes=["step-heading"])
        mode_hasil = gr.Radio(
            ["Potong saja — folder per video (baru)",
             "Reframe vertikal (lama)"],
            value="Potong saja — folder per video (baru)",
            label="Mode hasil — Potong Saja: aplikasi hanya memotong "
                  "segmen mentah (resolusi & audio asli, tanpa "
                  "reframe/caption), disusun per folder video di "
                  "hasil/ untuk dirakit sendiri di editor video. "
                "Reframe: render klip 9:16 jadi seperti dulu.",
            elem_classes=["result-mode"])
        with gr.Accordion("Kelompok Video (untuk mode Potong Saja)",
                          open=False):
            gr.Markdown(
                "Satu baris = satu video: `video 1: S01, S03`. "
                "Pindahkan id segmen antar baris untuk mengatur "
                "susunan, lalu **Simpan Kelompok**. Tombol potong "
                "memakai susunan tersimpan ini.")
            txt_kelompok = gr.Textbox(label="Susunan kelompok video",
                                      lines=6)
            with gr.Row():
                btn_kelompok = gr.Button("Muat / Usulkan Kelompok")
                btn_kelompok_ulang = gr.Button("Usulkan Ulang dari Nol")
                btn_kelompok_simpan = gr.Button("Simpan Kelompok")
        mode_caption = gr.Radio(
            ["Ikuti pengaturan project", "Nyala", "Mati"],
            value="Ikuti pengaturan project",
            label="Caption klip (khusus mode Reframe; matikan bila "
                "bahan sudah ada caption bakar)",
            elem_classes=["caption-mode"])
        with gr.Row():
            btn_build = gr.Button("Jalankan Mode Terpilih",
                                  variant="primary",
                                  elem_classes=["primary-action"])
            btn_guide = gr.Button("Buat Panduan CapCut (guide)")

        gr.Markdown("## 05 / Cek dan kemas", elem_classes=["step-heading"])
        with gr.Row():
            btn_check = gr.Button("Cek Kepatuhan (check)")
            btn_pack = gr.Button("Buat Paket Pengajuan (pack)")
        laporan = gr.Textbox(label="Laporan kepatuhan / panduan edit",
                             lines=12)

        btn_pilih.click(pilih_folder, [], [folder, status])
        btn_up_yaml.click(pakai_upload_yaml, [folder, up_yaml],
                          [status, yaml_box])
        btn_up_brief.click(pakai_upload_brief, [folder, up_brief],
                           [status, brief_box])
        btn_baru.click(buat_baru, [folder, nama], [status])
        btn_muat.click(muat, [folder],
                       [status, yaml_box, brief_box, ringkasan])
        btn_yaml.click(simpan_yaml, [folder, yaml_box], [status])
        btn_brief.click(simpan_brief, [folder, brief_box], [status])
        btn_gemini.click(simpan_gemini_ui, [g_aktif, g_key, g_model],
                         [status, g_key_status, g_key])
        btn_fetch.click(unduh_bahan, [folder], [status])
        btn_analyze.click(analisa, [folder, cb_gemini], [status, ringkasan])
        btn_select.click(cari_kandidat, [folder], [status, daftar, centang])
        btn_approve.click(setujui, [folder, centang], [status])
        btn_trans_list.click(segarkan_transkrip, [folder], [dd_transkrip])
        btn_trans_load.click(muat_isi_transkrip, [folder, dd_transkrip],
                             [status, txt_transkrip])
        btn_trans_save.click(simpan_isi_transkrip,
                             [folder, dd_transkrip, txt_transkrip],
                             [status])
        btn_cg.click(cari_ganti_ui, [folder, cg_cari, cg_ganti],
                     [status, dd_transkrip])
        btn_saran.click(saran_ui, [folder, dd_transkrip], [txt_saran])
        btn_kelompok.click(lambda f: tampil_kelompok(f, ulang=False),
                           [folder], [status, txt_kelompok])
        btn_kelompok_ulang.click(lambda f: tampil_kelompok(f, ulang=True),
                                 [folder], [status, txt_kelompok])
        btn_kelompok_simpan.click(simpan_kelompok_ui,
                                  [folder, txt_kelompok], [status])
        btn_build.click(jalankan_hasil, [folder, mode_hasil, mode_caption],
                        [status])
        btn_guide.click(buat_panduan, [folder], [status, laporan])
        btn_check.click(cek_kepatuhan, [folder], [status, laporan])
        btn_pack.click(buat_paket, [folder], [status])
    return demo


if __name__ == "__main__":
    build_ui().queue().launch(server_name="127.0.0.1", server_port=7860,
                              css=APP_CSS)
