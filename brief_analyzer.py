"""Penganalisa brief campaign Clippo.

Membaca teks brief (dari halaman campaign, Google Sheet, atau dokumen)
dan menerjemahkannya jadi aturan terstruktur (aturan.json) yang bisa
dieksekusi mesin produksi + dicek manusia sebelum produksi jalan:

    - durasi klip (min/maks detik)
    - produk wajib dibahas + batas detik produk harus masuk
    - hook wajib dalam N detik pertama
    - larangan keras (angka, overclaim, brand lain, footage luar, ...)
    - peringatan kuning (mis. larangan software AI/Opus Clip -> keputusan
      operator, BUKAN blokir otomatis)
    - daftar Do & Don't, angle wajib, keyword persona, hashtag, tag

Ekstraksi utama berbasis pola teks (deterministik, offline). Bila
GEMINI_API_KEY tersedia di environment, hasil diperkaya analisa Gemini;
kegagalan Gemini tidak menggagalkan analisa pola.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path


def _cari_pola(teks: str, pola: str):
    return re.search(pola, teks, re.IGNORECASE)


def _daftar_baris(teks: str, penanda_awal: str) -> list[str]:
    """Ambil baris-baris bullet setelah baris penanda (mis. 'Do' / "Don't")."""
    baris = teks.splitlines()
    hasil, aktif = [], False
    for b in baris:
        bersih = b.strip().strip(":").lower()
        if bersih == penanda_awal.lower():
            aktif = True
            continue
        if aktif:
            if not bersih:
                if hasil:
                    break
                continue
            if re.match(r"^[#A-Z][^a-z]{3,}$", b.strip()) and len(hasil) > 2:
                break  # judul section baru
            item = re.sub(r"^[•\-\*\d\.\)\s]+", "", b).strip()
            if item:
                hasil.append(item)
    return hasil


def analisa_pola(teks: str) -> dict:
    t = teks
    aturan: dict = {"larangan": [], "peringatan": [], "do": [], "dont": []}

    # --- Durasi: "14-180 detik" / "14–180 detik" ---
    m = _cari_pola(t, r"(\d+)\s*[-–]\s*(\d+)\s*detik")
    if m:
        aturan["durasi_detik"] = {"min": int(m.group(1)), "maks": int(m.group(2))}
    m = _cari_pola(t, r"minimal(?:\s+video)?\s+berdurasi\s+(\d+)\s*detik")
    if m:
        aturan.setdefault("durasi_detik", {})["min_eksplisit"] = int(m.group(1))

    # --- Produk harus masuk maksimal detik ke-N ---
    for pola in (r"maks(?:imal)?\s*(?:video\s*)?prod\w*\s*masuk\s*di\s*detik\s*(\d+)",
                 r"maks\s*detik\s*(\d+)\s*sudah\s*bahas",
                 r"maksimal\s*detik\s*(\d+)"):
        m = _cari_pola(t, pola)
        if m:
            aturan["produk_masuk_maks_detik"] = int(m.group(1))
            break
    if _cari_pola(t, r"wajib\s*:?\s*ada\s*pembahasan\s*produk|isi\s*clip\s*wajib\s*fokus.*produk"):
        aturan["produk_wajib_dibahas"] = True

    # --- Hook dalam N detik pertama ---
    m = _cari_pola(t, r"hook\s*(?:yang\s*menarik\s*)?(?:dalam\s*)?(\d+)\s*detik\s*pertama")
    if m:
        aturan["hook_maks_detik"] = int(m.group(1))

    # --- Larangan keras yang bisa dicek mesin ---
    cek_larangan = [
        ("sebut_angka", r"menyebutkan\s+angka|menyebut\s+angka",
         "Dilarang menyebutkan angka di dalam video"),
        ("overclaim", r"overclaim",
         "Dilarang overclaim"),
        ("brand_lain", r"(?:membahas|menyebutkan)\s+brand\s+lain|brand\s+lain",
         "Dilarang membahas/menyerang brand lain"),
        ("footage_luar", r"footage\s+dari\s+influencer\s+lain|di\s*luar\s*materi",
         "Dilarang memakai footage di luar materi yang disediakan"),
        ("reupload_tanpa_edit", r"reupload.*tanpa\s+editing|re-upload.*tanpa",
         "Dilarang reupload tanpa editing tambahan"),
        ("hapus_keranjang", r"menghilangkan\s+keranjang",
         "Dilarang menghilangkan keranjang selama campaign berjalan"),
        ("bahas_di_luar_materi", r"dilarang\s+clip\s+membahas\s+di\s+luar\s+materi",
         "Dilarang membahas di luar materi"),
    ]
    for kode, pola, pesan in cek_larangan:
        if _cari_pola(t, pola):
            aturan["larangan"].append({"kode": kode, "pesan": pesan})

    # --- Peringatan kuning: larangan AI/Opus Clip = keputusan operator ---
    if _cari_pola(t, r"opus\s*clip|software\s+editing\s+ai|menggunakan\s+ai/"):
        aturan["peringatan"].append({
            "level": "kuning",
            "kode": "larangan_ai",
            "pesan": ("Brief menyebut larangan AI/Opus Clip editing software. "
                      "Apps ini operator-driven (operator memilih & menyetujui "
                      "segmen); keputusan lanjut/tidak per campaign ada di "
                      "operator."),
        })

    # --- Gabung antar sumber ---
    if _cari_pola(t, r"jangan\s+digabung"):
        aturan["gabung_antar_sumber"] = False

    # --- Do & Don't ---
    aturan["do"] = _daftar_baris(t, "Do")
    aturan["dont"] = _daftar_baris(t, "Don't") or _daftar_baris(t, "Dont")

    # --- Angle wajib & keyword persona (blok teks bebas) ---
    m = _cari_pola(t, r"angle\s+konten\s+yang\s+disarankan\s*:?\n((?:\s*[-•].*\n?)+)")
    if m:
        aturan["angle_disarankan"] = [
            re.sub(r"^\s*[-•]\s*", "", b).strip()
            for b in m.group(1).splitlines() if b.strip()]

    # --- Hashtag & tag yang tercantum di brief ---
    aturan["hashtags"] = sorted(set(re.findall(r"#\w+", t)))
    aturan["tags"] = sorted(set(re.findall(r"@[\w.]+", t)))

    return aturan


def perkaya_gemini(teks: str, aturan: dict) -> dict:
    """Opsional: minta Gemini mengekstrak angle, keyword persona, dan
    ringkasan tujuan. Hanya jalan bila GEMINI_API_KEY ada."""
    kunci = os.environ.get("GEMINI_API_KEY")
    if not kunci:
        return aturan
    prompt = (
        "Ekstrak dari brief campaign clipper berikut, jawab HANYA JSON: "
        '{"angle_wajib": [..], "keyword_persona": [..], "tujuan": "..", '
        '"cta": ".."}\n\n' + teks[:12000])
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }).encode()
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           f"gemini-flash-latest:generateContent?key={kunci}")
    try:
        req = urllib.request.Request(url, data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read())
        teks_json = data["candidates"][0]["content"]["parts"][0]["text"]
        aturan["gemini"] = json.loads(teks_json)
    except Exception as e:  # Gemini gagal tidak boleh menggagalkan analisa
        aturan["gemini_error"] = str(e)[:200]
    return aturan


def analisa_brief(teks: str, pakai_gemini: bool = True) -> dict:
    aturan = analisa_pola(teks)
    if pakai_gemini:
        aturan = perkaya_gemini(teks, aturan)
    return aturan


def tulis_hasil(aturan: dict, folder: Path, nama_campaign: str = "") -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    p_json = folder / "aturan.json"
    p_json.write_text(json.dumps(aturan, indent=2, ensure_ascii=False),
                      encoding="utf-8")

    baris = [f"# Ringkasan Brief — {nama_campaign}", "",
             "Periksa ringkasan ini sebelum produksi jalan.", ""]
    d = aturan.get("durasi_detik")
    if d:
        baris.append(f"- Durasi klip: {d.get('min', '?')}–{d.get('maks', '?')} detik")
    if aturan.get("produk_wajib_dibahas"):
        baris.append("- Produk WAJIB dibahas di klip")
    if aturan.get("produk_masuk_maks_detik"):
        baris.append(f"- Produk harus masuk maks detik ke-{aturan['produk_masuk_maks_detik']}")
    if aturan.get("hook_maks_detik"):
        baris.append(f"- Hook menarik wajib dalam {aturan['hook_maks_detik']} detik pertama")
    if aturan.get("gabung_antar_sumber") is False:
        baris.append("- Sumber TIDAK boleh digabung antar video")
    if aturan["larangan"]:
        baris += ["", "## Larangan keras"] + \
                 [f"- {x['pesan']}" for x in aturan["larangan"]]
    if aturan["peringatan"]:
        baris += ["", "## Peringatan (keputusan operator)"] + \
                 [f"- [{x['level']}] {x['pesan']}" for x in aturan["peringatan"]]
    if aturan.get("angle_disarankan"):
        baris += ["", "## Angle yang disarankan"] + \
                 [f"- {a}" for a in aturan["angle_disarankan"]]
    p_md = folder / "ringkasan-brief.md"
    p_md.write_text("\n".join(baris) + "\n", encoding="utf-8")
    return p_json, p_md
