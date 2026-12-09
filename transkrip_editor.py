"""Editor transkrip Whisper untuk mode project Clippo.

Transkrip cache (<project>/transkrip/<stem>.json) adalah sumber teks
bagi caption (assembler) dan cek kepatuhan (compliance). Modul ini
memungkinkan operator melihat & memperbaiki teksnya sebelum produksi:

- Satu baris editor = satu segmen. Baris diawali penanda waktu
  «mulai–selesai» yang hanya hiasan (boleh dihapus, angkanya diabaikan).
- Jumlah baris TIDAK boleh berubah (segmen tidak bisa digabung/dipecah
  dari editor) — cap waktu segmen tetap milik Whisper.
- Bila teks segmen berubah, cap waktu per kata dibangun ulang dengan
  membagi rentang segmen sebanding panjang kata, supaya caption
  karaoke tetap sinkron. Segmen yang tidak diubah mempertahankan
  kata + cap waktu aslinya persis.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import time
from pathlib import Path

_TAG = re.compile(r"^«[^»]*»\s*")

FILE_PENANDA = ".sudah-diedit.json"


def daftar_stem(folder) -> list[str]:
    """Nama file transkrip (tanpa .json) yang tersedia di project."""
    d = Path(folder) / "transkrip"
    if not d.exists():
        return []
    return sorted(p.stem for p in d.glob("*.json")
                  if not p.name.startswith("."))


def _muat(folder, stem: str) -> tuple[Path, list[dict]]:
    p = Path(folder) / "transkrip" / (stem + ".json")
    if not p.exists():
        raise FileNotFoundError(
            f"Transkrip {stem} belum ada — jalankan Cari Kandidat "
            "Segmen (select) dulu supaya bahan ditranskrip.")
    return p, json.loads(p.read_text(encoding="utf-8"))


def ke_teks_editor(segs: list[dict]) -> str:
    """Ubah daftar segmen jadi teks editor: satu baris per segmen."""
    return "\n".join(
        f"«{s['start']:.1f}–{s['end']:.1f}» {s.get('text', '')}"
        for s in segs)


def dari_teks_editor(teks: str) -> list[str]:
    """Bersihkan teks editor jadi daftar teks segmen (penanda dibuang)."""
    return [_TAG.sub("", baris).strip()
            for baris in teks.splitlines()]


def muat_teks(folder, stem: str) -> str:
    _, segs = _muat(folder, stem)
    return ke_teks_editor(segs)


def _bangun_kata(tokens: list[str], mulai: float, selesai: float
                 ) -> list[dict]:
    """Bagi rentang [mulai, selesai] ke token sebanding panjang kata."""
    if not tokens:
        return []
    span = max(0.0, selesai - mulai)
    bobot = [max(1, len(t)) for t in tokens]
    total = sum(bobot)
    kata, t = [], float(mulai)
    for tok, b in zip(tokens, bobot):
        dur = span * b / total if total else 0.0
        kata.append({"word": tok, "start": round(t, 3),
                     "end": round(t + dur, 3)})
        t += dur
    if kata:
        kata[-1]["end"] = round(float(selesai), 3)
    return kata


def terapkan(folder, stem: str, teks_editor: str) -> tuple[int, int]:
    """Simpan hasil edit ke cache transkrip.

    Return (jumlah segmen diubah, jumlah segmen total).
    """
    p, segs = _muat(folder, stem)
    baru = dari_teks_editor(teks_editor)
    if len(baru) != len(segs):
        raise ValueError(
            f"Jumlah baris berubah: sekarang {len(baru)}, seharusnya "
            f"{len(segs)}. Satu baris = satu segmen — jangan menambah "
            "atau menghapus baris (Enter hanya di akhir teks).")
    diubah = 0
    for seg, teks_baru in zip(segs, baru):
        if teks_baru != (seg.get("text") or "").strip():
            seg["text"] = teks_baru
            seg["words"] = _bangun_kata(teks_baru.split(),
                                        seg["start"], seg["end"])
            diubah += 1
    if diubah:
        p.write_text(json.dumps(segs, indent=1, ensure_ascii=False),
                     encoding="utf-8")
        tandai_diedit(folder, stem)
    return diubah, len(segs)


# ------------------------------------------------- penanda sudah diedit
def _path_penanda(folder) -> Path:
    return Path(folder) / "transkrip" / FILE_PENANDA


def _hash_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _muat_penanda(folder) -> dict:
    p = _path_penanda(folder)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}


def tandai_diedit(folder, stem: str) -> None:
    """Catat bahwa transkrip stem sudah diedit operator (hash isi
    saat ini; bila isi berubah di luar editor, penanda gugur)."""
    p = Path(folder) / "transkrip" / (stem + ".json")
    if not p.exists():
        return
    penanda = _muat_penanda(folder)
    penanda[stem] = {"hash": _hash_file(p), "waktu": int(time.time())}
    _path_penanda(folder).write_text(
        json.dumps(penanda, indent=1, ensure_ascii=False),
        encoding="utf-8")


def status_stem(folder) -> list[dict]:
    """Daftar semua transkrip + status sudah/belum diedit operator."""
    penanda = _muat_penanda(folder)
    hasil = []
    for stem in daftar_stem(folder):
        p = Path(folder) / "transkrip" / (stem + ".json")
        catat = penanda.get(stem) or {}
        hasil.append({
            "stem": stem,
            "sudah_diedit": bool(catat.get("hash")
                                 and catat["hash"] == _hash_file(p)),
        })
    return hasil


# ------------------------------------------------ cari & ganti serentak
def cari_ganti_semua(folder, cari: str, ganti: str,
                     beda_kapital: bool = False) -> dict:
    """Ganti semua kemunculan `cari` -> `ganti` di SEMUA transkrip.

    Kata yang berubah dibangun ulang cap waktunya sebanding panjang
    (sama seperti editor per file). Return ringkasan per stem:
    {stem: jumlah segmen berubah} + kunci "_total".
    """
    if not cari:
        raise ValueError("Kata yang dicari tidak boleh kosong.")
    pola = re.compile(re.escape(cari),
                      0 if beda_kapital else re.IGNORECASE)
    ringkasan: dict = {}
    total = 0
    for stem in daftar_stem(folder):
        p, segs = _muat(folder, stem)
        diubah = 0
        for seg in segs:
            teks = seg.get("text") or ""
            if not pola.search(teks):
                continue
            baru = pola.sub(lambda _m: ganti, teks)
            if baru != teks:
                seg["text"] = baru
                seg["words"] = _bangun_kata(baru.split(),
                                            seg["start"], seg["end"])
                diubah += 1
        if diubah:
            p.write_text(json.dumps(segs, indent=1, ensure_ascii=False),
                         encoding="utf-8")
            tandai_diedit(folder, stem)
            ringkasan[stem] = diubah
            total += diubah
    ringkasan["_total"] = total
    return ringkasan


# ------------------------------------------------------- kamus brief
def kamus_brief(folder) -> list[str]:
    """Nama penting dari analisa brief: nama produk, hashtag (dipecah
    camelCase), tag, dan nama campaign. Untuk saran perbaikan ejaan."""
    folder = Path(folder)
    nama: list[str] = []

    def tambah(kata: str) -> None:
        kata = (kata or "").strip()
        if kata and kata.lower() not in {n.lower() for n in nama}:
            nama.append(kata)

    p_aturan = folder / "aturan.json"
    if p_aturan.exists():
        aturan = json.loads(p_aturan.read_text(encoding="utf-8"))
        produk = (aturan.get("produk") or {}).get("nama") or ""
        tambah(produk)
        for t in produk.split():
            tambah(t)
        for tag in aturan.get("hashtags") or []:
            bersih = tag.lstrip("#")
            tambah(bersih)
            for bagian in re.findall(
                    r"[A-Z]+(?![a-z])|[A-Z][a-z]+|[a-z]+|\d+", bersih):
                tambah(bagian)
        for tag in aturan.get("tags") or []:
            tambah(tag.lstrip("@"))
    try:
        import project_manifest
        m = project_manifest.muat_manifest(folder / "project.yaml")
        tambah(m.nama)
    except Exception:  # noqa: BLE001 — kamus tetap jalan tanpa manifest
        pass
    return nama


def saran_perbaikan(folder, stem: str, batas: int = 20) -> list[dict]:
    """Saran ejaan untuk kata transkrip yang MIRIP kata kamus brief
    tapi tidak sama persis (difflib). HANYA saran — tidak mengubah
    apa pun; operator menerapkan lewat editor / cari & ganti."""
    _, segs = _muat(folder, stem)
    kamus = kamus_brief(folder)
    peta = {k.lower(): k for k in kamus}
    hitung: dict[str, int] = {}
    for seg in segs:
        for token in re.findall(r"[A-Za-z]{4,}", seg.get("text") or ""):
            hitung[token] = hitung.get(token, 0) + 1
    saran: list[dict] = []
    for token, jumlah in sorted(hitung.items(), key=lambda x: -x[1]):
        if token.lower() in peta:
            continue
        mirip = difflib.get_close_matches(
            token.lower(), list(peta), n=1, cutoff=0.78)
        if mirip:
            saran.append({"kata": token,
                          "saran": peta[mirip[0]],
                          "jumlah": jumlah})
        if len(saran) >= batas:
            break
    return saran


# -------------------------------------------------- tanda "cek teksnya"
def kandidat_cek_teks(folder, stem: str, maks_prioritas: int = 5
                      ) -> list[dict]:
    """Kandidat segmen dari file `stem` yang termasuk skor tertinggi
    keseluruhan (prioritas) — teksnya paling layak dicek operator."""
    p = Path(folder) / "kandidat-segmen.json"
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    items = data.get("kandidat", []) if isinstance(data, dict) else data
    prioritas = {k["id"] for k in sorted(
        items, key=lambda k: -float(k.get("skor") or 0))[:maks_prioritas]}
    return [k for k in items
            if Path(k.get("file", "")).stem == stem
            and k["id"] in prioritas]
