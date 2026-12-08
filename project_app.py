"""Tampilan web lokal untuk mode project Clippo (clip-pro).

Jalankan:  python project_app.py
Lalu browser membuka http://127.0.0.1:7860 — semua tombol di sini
menjalankan perintah yang sama seperti CLI project.py (init, fetch,
analyze, select, approve, build, check, pack, guide), jadi operator
tidak perlu menyentuh terminal.
"""

from __future__ import annotations

import io
import json
import os

# httpx (dipakai gradio) bisa gagal membaca no_proxy yang berisi entri
# IPv6 berkurung seperti [::1] — bersihkan entri semacam itu lebih dulu.
for _k in ("no_proxy", "NO_PROXY"):
    if os.environ.get(_k):
        os.environ[_k] = ",".join(
            e for e in os.environ[_k].split(",") if "[" not in e)
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import gradio as gr

import project as cli


def _jalan(fn, **kwargs) -> str:
    """Jalankan fungsi cmd_* milik CLI dan tangkap keluarannya sebagai teks."""
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            fn(SimpleNamespace(**kwargs))
    except Exception as e:
        return f"GAGAL: {e}"
    return buf.getvalue().strip() or "Selesai."


def _baca(path: Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except Exception:
        return ""


# ---------------- handler per tombol ----------------

def buat_baru(folder: str, nama: str):
    if not folder.strip() or not nama.strip():
        return "Isi dulu folder project dan nama campaign-nya.", "", ""
    out = _jalan(cli.cmd_init, folder=folder.strip(), nama=nama.strip())
    return out, _baca(Path(folder) / "project.yaml"), _baca(Path(folder) / "brief.txt")


def muat(folder: str):
    folder = folder.strip()
    if not folder:
        return "Isi dulu folder project-nya.", "", ""
    if not (Path(folder) / "project.yaml").exists():
        return f"project.yaml tidak ada di {folder} — buat baru dulu.", "", ""
    return (f"Project dimuat: {folder}",
            _baca(Path(folder) / "project.yaml"),
            _baca(Path(folder) / "brief.txt"))


def simpan_yaml(folder: str, teks: str):
    p = Path(folder.strip()) / "project.yaml"
    p.write_text(teks, encoding="utf-8")
    try:
        import project_manifest
        project_manifest.muat_manifest(p)
        return "project.yaml tersimpan dan valid."
    except Exception as e:
        return f"project.yaml tersimpan TAPI tidak valid: {e}"


def simpan_brief(folder: str, teks: str):
    p = Path(folder.strip()) / "brief.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(teks, encoding="utf-8")
    return "brief.txt tersimpan."


def unduh(folder: str):
    return _jalan(cli.cmd_fetch, folder=folder.strip())


def analisa(folder: str, pakai_gemini: bool):
    out = _jalan(cli.cmd_analyze, folder=folder.strip(),
                 tanpa_gemini=not pakai_gemini)
    ringkasan = _baca(Path(folder.strip()) / "ringkasan-brief.md")
    return out, ringkasan


def pilih_segmen(folder: str):
    folder = folder.strip()
    out = _jalan(cli.cmd_select, folder=folder)
    p = Path(folder) / "kandidat-segmen.json"
    pilihan = []
    if p.exists():
        for k in json.loads(p.read_text(encoding="utf-8")):
            label = (f"{k['id']} — {k['file']} {k['mulai']}–{k['selesai']} "
                     f"({k['durasi']} dtk, skor {k['skor']}) — "
                     f"{k['cuplikan'][:70]}")
            pilihan.append((label, k["id"]))
    return out, gr.update(choices=pilihan, value=[]), \
        _baca(Path(folder) / "kandidat-segmen.md")


def setujui(folder: str, ids):
    if not ids:
        return "Belum ada segmen yang dicentang."
    return _jalan(cli.cmd_approve, folder=folder.strip(), ids=[",".join(ids)])


def render(folder: str, mode_caption: str):
    return _jalan(cli.cmd_build, folder=folder.strip(),
                  caption=(mode_caption == "Nyala"),
                  tanpa_caption=(mode_caption == "Mati"))


def cek(folder: str):
    folder = folder.strip()
    out = _jalan(cli.cmd_check, folder=folder)
    return out, _baca(Path(folder) / "laporan-kepatuhan.md")


def paket(folder: str):
    return _jalan(cli.cmd_pack, folder=folder.strip())


def panduan(folder: str):
    folder = folder.strip()
    out = _jalan(cli.cmd_guide, folder=folder)
    return out, _baca(Path(folder) / "output" / "panduan-edit.md")


# ---------------- tata letak ----------------

with gr.Blocks(title="Clip-Pro — Mode Project Clippo") as app:
    gr.Markdown("# Clip-Pro — Mode Project Clippo\n"
                "Satu project campaign = banyak bahan + satu brief. "
                "Kerjakan dari atas ke bawah.")
    with gr.Row():
        folder_in = gr.Textbox(label="Folder project",
                               placeholder=r"contoh: E:\project-meyden",
                               scale=3)
        nama_in = gr.Textbox(label="Nama campaign (untuk project baru)",
                             scale=2)
    with gr.Row():
        btn_baru = gr.Button("Buat Project Baru")
        btn_muat = gr.Button("Muat Project")
    log = gr.Textbox(label="Hasil / pesan", lines=4, interactive=False)

    with gr.Accordion("1. Isi project.yaml dan brief.txt", open=False):
        yaml_in = gr.Textbox(label="project.yaml — sumber bahan, hashtag, "
                                   "produk, render.caption", lines=12)
        btn_yaml = gr.Button("Simpan project.yaml")
        brief_in = gr.Textbox(label="brief.txt — teks brief dari halaman "
                                    "campaign Clippo", lines=10)
        btn_brief = gr.Button("Simpan brief.txt")

    gr.Markdown("## 2. Bahan dan brief")
    with gr.Row():
        btn_unduh = gr.Button("Unduh Bahan (fetch)")
        chk_gemini = gr.Checkbox(label="Perkaya analisa pakai Gemini "
                                       "(bila API key diatur)", value=True)
        btn_analisa = gr.Button("Analisa Brief (analyze)")
    ringkasan_out = gr.Textbox(label="Ringkasan brief", lines=8,
                               interactive=False)

    gr.Markdown("## 3. Pilih segmen")
    btn_select = gr.Button("Cari Kandidat Segmen (select)")
    kandidat_md = gr.Textbox(label="Daftar kandidat + alasan skor", lines=8,
                             interactive=False)
    kandidat_chk = gr.CheckboxGroup(label="Centang segmen yang disetujui",
                                    choices=[])
    btn_approve = gr.Button("Setujui Pilihan (approve)")

    gr.Markdown("## 4. Produksi")
    with gr.Row():
        mode_caption = gr.Radio(
            label="Caption klip", value="Ikuti pengaturan project",
            choices=["Ikuti pengaturan project", "Nyala", "Mati"])
        btn_build = gr.Button("Render Klip (build)")
    with gr.Row():
        btn_check = gr.Button("Cek Kepatuhan (check)")
        btn_pack = gr.Button("Buat Paket Pengajuan (pack)")
        btn_guide = gr.Button("Buat Panduan CapCut (guide)")
    laporan_out = gr.Textbox(label="Laporan kepatuhan / panduan edit",
                             lines=10, interactive=False)

    btn_baru.click(buat_baru, [folder_in, nama_in], [log, yaml_in, brief_in])
    btn_muat.click(muat, folder_in, [log, yaml_in, brief_in])
    btn_yaml.click(simpan_yaml, [folder_in, yaml_in], log)
    btn_brief.click(simpan_brief, [folder_in, brief_in], log)
    btn_unduh.click(unduh, folder_in, log)
    btn_analisa.click(analisa, [folder_in, chk_gemini], [log, ringkasan_out])
    btn_select.click(pilih_segmen, folder_in, [log, kandidat_chk, kandidat_md])
    btn_approve.click(setujui, [folder_in, kandidat_chk], log)
    btn_build.click(render, [folder_in, mode_caption], log)
    btn_check.click(cek, folder_in, [log, laporan_out])
    btn_pack.click(paket, folder_in, log)
    btn_guide.click(panduan, folder_in, [log, laporan_out])


if __name__ == "__main__":
    app.launch(inbrowser=True)
