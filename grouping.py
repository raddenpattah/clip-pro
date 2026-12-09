"""Pengelompokan segmen terpilih menjadi usulan video (mode potong).

Konsep baru (keputusan Bos Alto, 2026-12-09): aplikasi hanya alat
analisa + gunting. Segmen yang disetujui operator diusulkan menjadi
kelompok-kelompok video (satu kelompok = satu video jadi yang nanti
dirakit operator sendiri di editor video). Modul ini:

  - menentukan peran tiap segmen dari hasil penilaian brief
    (hook / produk / isi / penutup)
  - mengusulkan kelompok secara deterministik: hook di depan,
    segmen produk ikut, penutup (hard selling) di akhir, total durasi
    kelompok di dalam rentang durasi brief bila diketahui
  - menyimpan usulan ke kelompok-video.json — file ini BOLEH diedit
    operator (lewat UI atau manual); cutter memakai file ini, bukan
    menghitung ulang, supaya susunan operator tidak tertimpa.

Format kelompok-video.json:
    {"kelompok": [{"video": 1, "segmen": ["S01", "S04"]}, ...]}
"""

from __future__ import annotations

import json
from pathlib import Path

import segment_selector as sel

FILE_KELOMPOK = "kelompok-video.json"


# ------------------------------------------------------------------ peran
def peran_segmen(k: dict) -> str:
    """Tentukan peran segmen dari data penilaian kandidat.

    Prioritas: penutup (ajakan jual/CTA) > produk (menyebut produk)
    > hook (indikator hook di alasan) > isi.
    """
    alasan = " ".join(k.get("alasan") or []).lower()
    if "hard selling" in alasan:
        return "penutup"
    if k.get("produk_ke") is not None:
        return "produk"
    if "hook:" in alasan:
        return "hook"
    return "isi"


# --------------------------------------------------------------- pengusul
def usulkan(terpilih: list[dict], aturan: dict) -> list[dict]:
    """Usulkan kelompok video dari segmen terpilih.

    Deterministik: segmen diurutkan per peran lalu skor tertinggi.
    Tiap kelompok dibangun: hook (bila ada) -> produk -> isi ->
    penutup, selama total durasi tidak melewati batas maks brief.
    Tiap segmen dipakai tepat satu kali.
    """
    min_d, maks_d = sel.rentang_durasi(aturan)
    produk_wajib = bool(aturan.get("produk_wajib_dibahas")
                        or (aturan.get("produk") or {}).get("wajib_disebut"))

    per_peran: dict[str, list[dict]] = {
        "hook": [], "produk": [], "isi": [], "penutup": []}
    for k in terpilih:
        per_peran[peran_segmen(k)].append(k)
    for daftar in per_peran.values():
        daftar.sort(key=lambda k: (-float(k.get("skor") or 0),
                                   str(k.get("id"))))

    sisa = {p: list(d) for p, d in per_peran.items()}
    kelompok: list[list[dict]] = []

    def ambil(peran: str, total: float, wajib: bool = False):
        """Ambil segmen peran tertentu bila muat di batas durasi."""
        if not sisa[peran]:
            return None
        k = sisa[peran][0]
        if not wajib and total + float(k["durasi"]) > maks_d and total > 0:
            return None
        sisa[peran].pop(0)
        return k

    while any(sisa.values()):
        grup: list[dict] = []
        total = 0.0

        k = ambil("hook", total)
        if k:
            grup.append(k)
            total += float(k["durasi"])
        # Produk: wajib ikut (bila brief mewajibkan & masih ada) —
        # kelompok pertama diprioritaskan; sisanya ikut selama muat.
        if produk_wajib or grup:
            k = ambil("produk", total, wajib=produk_wajib and not kelompok)
            if k:
                grup.append(k)
                total += float(k["durasi"])
        # Isi: tambahkan sampai mendekati batas maks / mencapai min.
        while sisa["isi"]:
            k = sisa["isi"][0]
            if total + float(k["durasi"]) > maks_d and total >= min_d:
                break
            if total + float(k["durasi"]) > maks_d and grup:
                break
            grup.append(sisa["isi"].pop(0))
            total += float(k["durasi"])
            if total >= min_d:
                break
        k = ambil("penutup", total)
        if k:
            grup.append(k)
            total += float(k["durasi"])
        if not grup:  # pengaman: jangan loop tak berujung
            for peran in ("hook", "produk", "isi", "penutup"):
                if sisa[peran]:
                    grup.append(sisa[peran].pop(0))
                    break
        kelompok.append(grup)

    # Urutkan isi tiap kelompok: hook -> (produk/isi menurut waktu
    # sumber) -> penutup.
    urutan_peran = {"hook": 0, "produk": 1, "isi": 1, "penutup": 2}
    hasil: list[dict] = []
    for i, grup in enumerate(kelompok, 1):
        grup_urut = sorted(
            grup, key=lambda k: (urutan_peran[peran_segmen(k)],
                                 float(k.get("mulai") or 0),
                                 str(k.get("id"))))
        hasil.append({"video": i,
                      "segmen": [k["id"] for k in grup_urut]})
    return hasil


# ------------------------------------------------------------ simpan/muat
def simpan(folder, kelompok: list[dict]) -> Path:
    p = Path(folder) / FILE_KELOMPOK
    p.write_text(json.dumps({"kelompok": kelompok}, indent=2,
                            ensure_ascii=False), encoding="utf-8")
    return p


def muat(folder) -> list[dict] | None:
    p = Path(folder) / FILE_KELOMPOK
    if not p.exists():
        return None
    data = json.loads(p.read_text(encoding="utf-8"))
    return data.get("kelompok") or []


def muat_atau_usulkan(folder) -> list[dict]:
    """Pakai kelompok-video.json bila ada; bila tidak, buat usulan
    dari segmen-terpilih.json + aturan.json dan simpan."""
    folder = Path(folder)
    ada = muat(folder)
    if ada:
        return ada
    terpilih_p = folder / "segmen-terpilih.json"
    if not terpilih_p.exists():
        raise FileNotFoundError(
            f"{terpilih_p} tidak ada — jalankan dulu approve.")
    terpilih = json.loads(terpilih_p.read_text(encoding="utf-8"))["terpilih"]
    aturan = sel.muat_aturan(folder)
    kelompok = usulkan(terpilih, aturan)
    simpan(folder, kelompok)
    return kelompok


# ------------------------------------------------- format teks untuk UI
def ke_teks(kelompok: list[dict]) -> str:
    """Satu baris per video: 'video 1: S01, S04, S07'."""
    return "\n".join(
        f"video {g['video']}: " + ", ".join(g["segmen"])
        for g in kelompok)


def dari_teks(teks: str, ids_valid: set[str]) -> list[dict]:
    """Ubah teks kelompok (format ke_teks) kembali jadi struktur.

    Baris kosong diabaikan; nomor video diambil dari awalan
    'video N:' bila ada, selain itu baris dinomori berurutan.
    Id yang tidak dikenal -> ValueError.
    """
    kelompok: list[dict] = []
    terlihat: set[str] = set()
    for baris in (teks or "").splitlines():
        baris = baris.strip()
        if not baris:
            continue
        isi = baris
        if ":" in baris and baris.lower().startswith("video"):
            isi = baris.split(":", 1)[1]
        ids = [t.strip() for t in isi.replace(";", ",").split(",")
               if t.strip()]
        if not ids:
            continue
        for i in ids:
            if i not in ids_valid:
                raise ValueError(f"Id segmen tidak dikenal: {i}")
            if i in terlihat:
                raise ValueError(f"Id segmen muncul dua kali: {i}")
            terlihat.add(i)
        kelompok.append({"video": len(kelompok) + 1, "segmen": ids})
    if not kelompok:
        raise ValueError("Tidak ada kelompok yang terbaca dari teks.")
    return kelompok
