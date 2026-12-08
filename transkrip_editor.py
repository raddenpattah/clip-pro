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

import json
import re
from pathlib import Path

_TAG = re.compile(r"^«[^»]*»\s*")


def daftar_stem(folder) -> list[str]:
    """Nama file transkrip (tanpa .json) yang tersedia di project."""
    d = Path(folder) / "transkrip"
    if not d.exists():
        return []
    return sorted(p.stem for p in d.glob("*.json"))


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
    return diubah, len(segs)
