"""Pemotong segmen mentah (mode "Potong Saja" — folder per video).

Konsep baru (keputusan Bos Alto, 2026-12-09): aplikasi hanya alat
analisa + gunting. Output utama BUKAN video jadi — tiap segmen yang
disetujui dipotong apa adanya dari bahan:

  - TANPA reframe/scale/crop, TANPA caption bakar, tanpa efek
  - resolusi, rasio, dan audio = persis bahan asal
  - tiap potongan diberi lebihan (handle) ±1 detik di awal & akhir
    (di-clamp ke batas durasi sumber) supaya operator punya ruang
    geser saat pas-pasin sendiri di editor video (CapCut dsb.)
  - potongan akurat di titik potong (re-encode ringan)

Hasil tersusun per video sesuai kelompok-video.json:

    hasil/video-01/01-hook.mp4, 02-produk.mp4, ..., panduan.txt
    hasil/video-02/...
    hasil/manifest-potongan.json
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import grouping
import segment_selector as sel

HANDLE_DEFAULT = 1.0


def durasi_sumber(video: Path) -> float:
    """Durasi file bahan (detik) via ffprobe."""
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(video)],
        capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except (ValueError, AttributeError):
        import clipforge
        return float(clipforge.get_duration(video))


def rentang_potong(mulai: float, selesai: float, durasi: float,
                   handle: float = HANDLE_DEFAULT) -> tuple[float, float]:
    """Rentang potong termasuk handle, ter-clamp ke [0, durasi]."""
    return (max(0.0, float(mulai) - handle),
            min(float(durasi), float(selesai) + handle))


def potong_segmen(video: Path, mulai: float, selesai: float,
                  out_path: Path, handle: float = HANDLE_DEFAULT) -> dict:
    """Potong satu segmen (dengan handle) ke out_path. Return info."""
    durasi = durasi_sumber(video)
    awal, akhir = rentang_potong(mulai, selesai, durasi, handle)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(
        ["ffmpeg", "-y", "-ss", f"{awal:.3f}", "-to", f"{akhir:.3f}",
         "-i", str(video),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
         "-c:a", "aac", "-b:a", "160k",
         "-movflags", "+faststart", str(out_path)],
        capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(
            f"ffmpeg gagal memotong {video.name}: {r.stderr[-300:]}")
    return {"file": out_path.name, "potong_mulai": round(awal, 2),
            "potong_selesai": round(akhir, 2),
            "durasi": round(akhir - awal, 2)}


def _transkrip_rentang(folder: Path, nama_file: str,
                       mulai: float, selesai: float) -> str:
    """Teks transkrip (cache) untuk rentang segmen; '' bila tak ada."""
    cache = Path(folder) / "transkrip" / (Path(nama_file).stem + ".json")
    if not cache.exists():
        return ""
    segs = json.loads(cache.read_text(encoding="utf-8"))
    bagian = [s.get("text", "").strip() for s in segs
              if float(s["end"]) > mulai and float(s["start"]) < selesai]
    return " ".join(b for b in bagian if b).strip()


def _fmt(d: float) -> str:
    m, s = divmod(float(d), 60)
    return f"{int(m):02d}:{s:05.2f}"


def _poster_disaratkan(folder: Path, aturan: dict) -> bool:
    """Brief mensyaratkan poster di akhir video? Cek daftar Do/Don't
    hasil analisa + teks brief mentah (kata 'poster')."""
    teks = " ".join((aturan.get("do") or []) + (aturan.get("dont") or []))
    if "poster" in teks.lower():
        return True
    brief = Path(folder) / "brief.txt"
    if brief.exists():
        return "poster" in brief.read_text(
            encoding="utf-8", errors="replace").lower()
    return False


def _panduan_video(folder: Path, nomor: int, potongan: list[dict],
                   aturan: dict) -> str:
    hashtags = " ".join(aturan.get("hashtags") or [])
    tags = " ".join(aturan.get("tags") or [])
    produk = (aturan.get("produk") or {}).get("nama") or "-"
    maks_produk = aturan.get("produk_masuk_maks_detik")
    total = sum(p["durasi"] for p in potongan)

    b: list[str] = []
    b.append(f"PANDUAN VIDEO {nomor:02d} — {folder.name}")
    b.append("=" * 60)
    b.append("Folder ini berisi potongan mentah untuk SATU video.")
    b.append("Susun di editor video (CapCut dsb.) sesuai nomor urut "
             "nama file (01, 02, ...). Tiap potongan punya lebihan "
             "±1 detik di awal & akhir untuk digeser saat pas-pasin.")
    b.append(f"Total durasi potongan: {total:.1f} detik")
    b.append("")
    b.append("ISI FOLDER (urut rakit):")
    for p in potongan:
        b.append(f"  {p['file']}")
        b.append(f"    Peran   : {p['peran']} (segmen {p['id']})")
        b.append(f"    Bahan   : {p['sumber']}")
        b.append(f"    Di bahan: detik {p['mulai']} s/d {p['selesai']} "
                 f"({_fmt(p['mulai'])} -> {_fmt(p['selesai'])}); "
                 f"file potongan mencakup {p['potong_mulai']} s/d "
                 f"{p['potong_selesai']} karena lebihan handle")
        if p.get("alasan"):
            b.append("    Alasan dipilih: " +
                     "; ".join(a for a in p["alasan"]))
        if p.get("transkrip"):
            b.append(f"    Ucapan: \"{p['transkrip']}\"")
        b.append("")
    b.append("CHECKLIST BRIEF VIDEO INI:")
    if hashtags:
        b.append(f"  [ ] Hashtag wajib: {hashtags}")
    if tags:
        b.append(f"  [ ] Tag wajib: {tags}")
    if maks_produk is not None:
        b.append(f"  [ ] Produk ({produk}) harus sudah dibahas sebelum "
                 f"detik ke-{maks_produk} di video rakitan")
    elif (aturan.get("produk") or {}).get("nama"):
        b.append(f"  [ ] Produk campaign: {produk}")
    if _poster_disaratkan(folder, aturan):
        b.append("  [ ] Brief mensyaratkan POSTER di akhir video — "
                 "tambahkan poster dari aset campaign di penutup "
                 "rakitan (durasi sesuai brief).")
    for lar in aturan.get("larangan", []):
        b.append(f"  [ ] Larangan: {lar.get('pesan')}")
    for per in aturan.get("peringatan", []):
        b.append(f"  [!] Catatan operator [{per.get('level')}]: "
                 f"{per.get('pesan')}")
    b.append("")
    return "\n".join(b)


def jalankan(folder, handle: float = HANDLE_DEFAULT) -> tuple[list, list]:
    """Potong semua kelompok jadi folder per video di <folder>/hasil.

    Return (daftar info video, daftar gagal).
    """
    folder = Path(folder)
    terpilih_p = folder / "segmen-terpilih.json"
    if not terpilih_p.exists():
        raise FileNotFoundError(
            f"{terpilih_p} tidak ada — jalankan dulu: "
            f"project.py approve {folder} <id,...>")
    terpilih = {k["id"]: k for k in
                json.loads(terpilih_p.read_text(encoding="utf-8"))["terpilih"]}
    aturan = sel.muat_aturan(folder)
    kelompok = grouping.muat_atau_usulkan(folder)
    bahan = {v.name: v for v in sel.daftar_bahan(folder)}

    hasil_dir = folder / "hasil"
    info_video: list[dict] = []
    gagal: list[str] = []
    for grup in kelompok:
        nomor = int(grup["video"])
        vdir = hasil_dir / f"video-{nomor:02d}"
        vdir.mkdir(parents=True, exist_ok=True)
        potongan: list[dict] = []
        for urut, sid in enumerate(grup["segmen"], 1):
            k = terpilih.get(sid)
            if k is None:
                gagal.append(f"video-{nomor:02d}: segmen {sid} tidak "
                             "ada di segmen-terpilih.json")
                continue
            video = bahan.get(k["file"])
            if video is None:
                gagal.append(f"video-{nomor:02d}/{sid}: file bahan "
                             f"{k['file']} tidak ditemukan")
                continue
            peran = grouping.peran_segmen(k)
            nama_out = f"{urut:02d}-{peran}.mp4"
            print(f"Potong video-{nomor:02d} {nama_out}: {k['file']} "
                  f"{k['mulai']}–{k['selesai']} (handle {handle} dtk)")
            try:
                info = potong_segmen(video, float(k["mulai"]),
                                     float(k["selesai"]),
                                     vdir / nama_out, handle=handle)
            except Exception as e:  # noqa: BLE001
                gagal.append(f"video-{nomor:02d}/{sid}: {e}")
                continue
            potongan.append({
                "id": sid, "peran": peran, "sumber": k["file"],
                "mulai": k["mulai"], "selesai": k["selesai"],
                "alasan": k.get("alasan") or [],
                "transkrip": _transkrip_rentang(
                    folder, k["file"], float(k["mulai"]),
                    float(k["selesai"])),
                **info,
            })
        (vdir / "panduan.txt").write_text(
            _panduan_video(folder, nomor, potongan, aturan),
            encoding="utf-8")
        info_video.append({"video": nomor, "folder": vdir.name,
                           "potongan": potongan})
    hasil_dir.mkdir(parents=True, exist_ok=True)
    (hasil_dir / "manifest-potongan.json").write_text(
        json.dumps(info_video, indent=2, ensure_ascii=False),
        encoding="utf-8")
    return info_video, gagal
