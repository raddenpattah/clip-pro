"""Pengunduh multi-sumber untuk mode project.

Tiap campaign Clippo sumbernya beda-beda. Modul ini menerima semua
jenis sumber yang terlihat di campaign nyata dan menurunkannya jadi
file lokal di folder project:

    youtube   -> yt-dlp
    tiktok    -> yt-dlp
    drive     -> file Google Drive (gdown bila ada, fallback unduh langsung)
    sheet     -> Google Sheet diekspor jadi teks (untuk brief)
    doc       -> Google Docs diekspor jadi teks (untuk brief)
    file      -> link file langsung (http/https)
    lokal     -> file yang sudah ada di disk
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

POLA = [
    ("youtube", re.compile(r"(youtube\.com/(watch|shorts|live)|youtu\.be/)")),
    ("tiktok", re.compile(r"tiktok\.com/")),
    ("sheet", re.compile(r"docs\.google\.com/spreadsheets/d/([\w-]+)")),
    ("doc", re.compile(r"docs\.google\.com/document/d/([\w-]+)")),
    ("drive_folder", re.compile(r"drive\.google\.com/drive/folders/([\w-]+)")),
    ("drive", re.compile(r"drive\.google\.com/file/d/([\w-]+)")),
    ("drive", re.compile(r"drive\.google\.com/open\?id=([\w-]+)")),
    ("nextcloud", re.compile(r"/index\.php/s/([\w]+)")),
]


def klasifikasi(url: str) -> tuple[str, str]:
    """Kembalikan (jenis, id_atau_url). Jenis: youtube/tiktok/sheet/doc/
    drive/drive_folder/file/lokal."""
    if not url:
        return ("kosong", "")
    if not url.startswith(("http://", "https://")):
        return ("lokal", url)
    for jenis, pola in POLA:
        m = pola.search(url)
        if m:
            return (jenis, m.group(1) if m.groups() else url)
    return ("file", url)


def _unduh_http(url: str, target: Path) -> Path:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req) as resp, open(target, "wb") as f:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    return target


def _unduh_ytdlp(url: str, dir_tujuan: Path, nama: str) -> Path:
    dir_tujuan.mkdir(parents=True, exist_ok=True)
    pola_nama = str(dir_tujuan / f"{nama}.%(ext)s")
    cmd = [sys.executable, "-m", "yt_dlp", "-f", "bv*+ba/b",
           "--merge-output-format", "mp4", "-o", pola_nama, url]
    hasil = subprocess.run(cmd, capture_output=True, text=True)
    if hasil.returncode != 0:
        raise RuntimeError(f"yt-dlp gagal untuk {url}:\n{hasil.stderr[-500:]}")
    kandidat = sorted(dir_tujuan.glob(f"{nama}.*"))
    if not kandidat:
        raise RuntimeError(f"yt-dlp selesai tapi file tidak ditemukan: {nama}")
    return kandidat[0]


def _unduh_drive(file_id: str, dir_tujuan: Path, nama: str) -> Path:
    dir_tujuan.mkdir(parents=True, exist_ok=True)
    try:
        import gdown  # type: ignore

        keluar = gdown.download(id=file_id, output=str(dir_tujuan) + "/",
                                quiet=False)
        if keluar:
            return Path(keluar)
    except Exception as e:  # gdown tidak ada/gagal -> coba jalur langsung
        print(f"  (gdown tidak dipakai: {e})")
    # Fallback: unduh langsung (file publik berukuran kecil-menengah)
    target = dir_tujuan / nama
    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    return _unduh_http(url, target)


def _unduh_drive_folder(folder_id: str, dir_tujuan: Path, nama: str) -> Path:
    """Unduh isi folder Google Drive via gdown, lalu ratakan semua file
    di dalamnya ke dir_tujuan (pemilih segmen hanya memindai satu
    tingkat folder bahan). Kembalikan file pertama yang terunduh."""
    try:
        import gdown  # type: ignore
    except ImportError:
        raise RuntimeError("gdown belum terpasang; folder Drive tidak "
                           "bisa diunduh.")
    dir_tujuan.mkdir(parents=True, exist_ok=True)
    sementara = dir_tujuan / f".unduh-{nama}"
    if sementara.exists():
        shutil.rmtree(sementara)
    sementara.mkdir(parents=True)
    try:
        gdown.download_folder(id=folder_id, output=str(sementara),
                              quiet=False, use_cookies=False)
    except Exception as e:  # sebagian file mungkin sudah turun; lanjut
        print(f"  (peringatan gdown: {e})")
    terunduh = sorted(p for p in sementara.rglob("*") if p.is_file())
    if not terunduh:
        shutil.rmtree(sementara, ignore_errors=True)
        raise RuntimeError(
            "Folder Drive tidak bisa diunduh (tidak ada file yang "
            "turun). Pastikan link foldernya bisa diakses publik.")
    pertama = None
    for p in terunduh:
        target = dir_tujuan / f"{nama}__{p.name}"
        if target.exists():
            target = dir_tujuan / f"{nama}__{p.parent.name}-{p.name}"
        shutil.move(str(p), str(target))
        if pertama is None:
            pertama = target
    shutil.rmtree(sementara, ignore_errors=True)
    print(f"  {len(terunduh)} file dari folder Drive dipindah ke "
          f"{dir_tujuan}")
    return pertama


def _ekspor_teks_google(jenis: str, doc_id: str, target: Path) -> Path:
    if jenis == "sheet":
        url = (f"https://docs.google.com/spreadsheets/d/{doc_id}"
               "/export?format=csv")
    else:
        url = f"https://docs.google.com/document/d/{doc_id}/export?format=txt"
    return _unduh_http(url, target)


def unduh_sumber(url: str, dir_tujuan: Path, nama: str) -> dict:
    """Unduh satu sumber. Kembalikan dict hasil {nama, jenis, file}.
    Sumber yang file-nya sudah ada di dir_tujuan dilewati (fetch aman
    diulang setelah gagal di tengah — tidak mengunduh ulang/duplikat)."""
    jenis, ident = klasifikasi(url)
    aman = re.sub(r"[^\w\- ]+", "", nama).strip().replace(" ", "-") or "sumber"
    if jenis not in ("lokal", "kosong") and Path(dir_tujuan).exists():
        sudah = sorted(p for p in Path(dir_tujuan).glob(f"{aman}*")
                       if p.is_file())
        if sudah:
            print(f"  Sudah ada: {sudah[0].name} — dilewati.")
            return {"nama": nama, "jenis": jenis, "file": str(sudah[0])}
    if jenis == "lokal":
        asal = Path(ident)
        if not asal.exists():
            raise FileNotFoundError(f"File lokal tidak ada: {ident}")
        return {"nama": nama, "jenis": jenis, "file": str(asal)}
    if jenis in ("youtube", "tiktok"):
        berkas = _unduh_ytdlp(url, dir_tujuan, aman)
    elif jenis == "drive":
        berkas = _unduh_drive(ident, dir_tujuan, aman)
    elif jenis == "drive_folder":
        berkas = _unduh_drive_folder(ident, dir_tujuan, aman)
    elif jenis in ("sheet", "doc"):
        berkas = _ekspor_teks_google(jenis, ident, dir_tujuan / f"{aman}.txt")
    elif jenis == "nextcloud":
        # Link share Nextcloud: unduh lewat endpoint /download (streaming,
        # aman untuk file besar karena ditulis per-chunk ke disk)
        basis = url.rstrip("/")
        ekst = ".mp4"
        berkas = _unduh_http(f"{basis}/download", dir_tujuan / f"{aman}{ekst}")
    elif jenis == "file":
        ekst = Path(url.split("?")[0]).suffix or ".bin"
        berkas = _unduh_http(url, dir_tujuan / f"{aman}{ekst}")
    else:
        raise ValueError(f"Sumber kosong/tidak dikenal: {url!r}")
    return {"nama": nama, "jenis": jenis, "file": str(berkas)}


def unduh_semua(manifest) -> list[dict]:
    """Unduh semua sumber + aset + brief dari manifest."""
    manifest.siapkan_folder()
    hasil = []
    for s in manifest.sumber:
        url = s.url or s.path
        print(f"Mengunduh sumber: {s.nama} ...")
        hasil.append(unduh_sumber(url, manifest.dir_bahan, s.nama))
    for a in manifest.aset:
        url = a.get("url") or a.get("path", "")
        if not url:
            continue
        print(f"Mengunduh aset: {a['nama']} ...")
        hasil.append(unduh_sumber(url, manifest.dir_aset, a["nama"]))
    if manifest.brief_url:
        lokal = manifest.folder / (manifest.brief_file or "brief.txt")
        if lokal.exists() and lokal.stat().st_size > 0:
            print("Brief lokal sudah ada — unduhan brief dilewati.")
        else:
            print("Mengunduh brief ...")
            hasil.append(unduh_sumber(manifest.brief_url, manifest.folder,
                                       "brief"))
    return hasil
