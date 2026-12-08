"""CLI mode project Clippo untuk clip-pro.

Pemakaian:
    python3 project.py init <folder> --nama "Nama Campaign"
    python3 project.py fetch <folder-project>
    python3 project.py analyze <folder-project>

Alur: init -> isi project.yaml + brief.txt -> fetch (unduh semua
sumber multi-jenis) -> analyze (brief jadi aturan.json +
ringkasan-brief.md untuk diperiksa operator sebelum produksi).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import brief_analyzer
import fetch_sources
import project_manifest


def cmd_init(args) -> int:
    target = project_manifest.buat_template(args.folder, args.nama)
    m = project_manifest.muat_manifest(target)
    m.siapkan_folder()
    print(f"Project dibuat: {target}")
    print("Isi project.yaml (sumber, hashtag, produk) dan brief.txt, "
          "lalu jalankan: fetch, analyze")
    return 0


def cmd_fetch(args) -> int:
    m = project_manifest.muat_manifest(Path(args.folder) / "project.yaml")
    hasil = fetch_sources.unduh_semua(m)
    log = m.folder / "sumber.json"
    log.write_text(json.dumps(hasil, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    print(f"\nSelesai: {len(hasil)} sumber terunduh. Log: {log}")
    for h in hasil:
        print(f"  [{h['jenis']}] {h['nama']} -> {h['file']}")
    return 0


def cmd_analyze(args) -> int:
    m = project_manifest.muat_manifest(Path(args.folder) / "project.yaml")
    teks = ""
    if m.brief_file:
        p = m.folder / m.brief_file
        if p.exists():
            teks = p.read_text(encoding="utf-8")
    if not teks and (m.folder / "brief.txt").exists():
        teks = (m.folder / "brief.txt").read_text(encoding="utf-8")
    if not teks.strip():
        print("Brief kosong: isi brief.txt (atau brief.url di manifest "
              "lalu jalankan fetch dulu).", file=sys.stderr)
        return 1
    aturan = brief_analyzer.analisa_brief(teks, pakai_gemini=not args.tanpa_gemini)
    # Hashtag/tag/produk dari manifest melengkapi yang ada di brief
    aturan["hashtags"] = sorted(set(aturan.get("hashtags", []) + m.hashtags))
    aturan["tags"] = sorted(set(aturan.get("tags", []) + m.tags))
    if m.produk.nama:
        aturan["produk"] = {"nama": m.produk.nama, "link": m.produk.link,
                            "wajib_disebut": m.produk.wajib_disebut}
    p_json, p_md = brief_analyzer.tulis_hasil(aturan, m.folder, m.nama)
    print(f"Aturan: {p_json}")
    print(f"Ringkasan untuk diperiksa: {p_md}")
    for w in aturan.get("peringatan", []):
        print(f"PERINGATAN [{w['level']}]: {w['pesan']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Mode project Clippo — clip-pro")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="Buat project baru dari template")
    p.add_argument("folder")
    p.add_argument("--nama", required=True)
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("fetch", help="Unduh semua sumber project")
    p.add_argument("folder")
    p.set_defaults(fn=cmd_fetch)

    p = sub.add_parser("analyze", help="Analisa brief jadi aturan terstruktur")
    p.add_argument("folder")
    p.add_argument("--tanpa-gemini", action="store_true")
    p.set_defaults(fn=cmd_analyze)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
