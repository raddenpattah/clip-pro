"""Tes unit mode project Clippo: selector, compliance, submission, assembler.

Semua tes memakai fixture transkrip sintetis (cache JSON) — tidak ada
whisper, tidak ada render video. Jalankan:
    venv/bin/python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import assembler
import compliance
import guide
import segment_selector as sel
import submission


def buat_segs(spesifikasi):
    """[(mulai, selesai, teks)] -> segmen ala clipforge.transcribe()."""
    segs = []
    for mulai, selesai, teks in spesifikasi:
        kata_teks = teks.split()
        langkah = (selesai - mulai) / len(kata_teks)
        words = [{"word": w,
                  "start": round(mulai + i * langkah, 3),
                  "end": round(mulai + (i + 1) * langkah, 3)}
                 for i, w in enumerate(kata_teks)]
        segs.append({"start": mulai, "end": selesai, "text": teks,
                     "words": words})
    return segs


SEGS_A = buat_segs([
    (0.0, 20.0, "kenapa luka caesar lama keringnya banyak ibu bertanya "
                "seperti ini setiap hari"),
    (20.0, 50.0, "nah protabumin careos ini kapsul ikan gabus untuk "
                 "pemulihan ibu setelah melahirkan"),
    (50.0, 80.0, "dapatkan diskon lima puluh persen hanya hari ini "
                 "buruan cek keranjang sekarang juga ya"),
])
SEGS_B = buat_segs([
    (0.0, 40.0, "aktivitas ibu setiap hari menggendong bayi berjalan "
                "santai di rumah saja kok tenang"),
    (40.0, 70.0, "protabumin careos kapsul ikan gabus untuk pemulihan "
                 "ibu pasca melahirkan yang nyaman"),
])


class ProjectFixture(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="clippro-test-"))
        (self.dir / "bahan").mkdir()
        (self.dir / "transkrip").mkdir()
        (self.dir / "output").mkdir()
        aturan = (REPO / "contoh" / "protabumin" / "aturan.json")
        shutil.copy(aturan, self.dir / "aturan.json")
        self.aturan = json.loads(aturan.read_text(encoding="utf-8"))
        (self.dir / "project.yaml").write_text(
            'nama: "Project Tes"\nplatform: [tiktok]\nbahasa: id\n',
            encoding="utf-8")
        for nama, segs in (("bahan-a", SEGS_A), ("bahan-b", SEGS_B)):
            (self.dir / "bahan" / f"{nama}.mp4").write_bytes(b"")
            (self.dir / "transkrip" / f"{nama}.json").write_text(
                json.dumps(segs), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class TestSelector(ProjectFixture):
    def test_produk_terlambat_ditolak(self):
        kata = sel.ratakan_kata(SEGS_B)
        frasa = sel.kata_kunci_produk(self.aturan)
        angle = sel.kata_angle(self.aturan)
        nilai = sel.nilai_kandidat(kata, 0.0, 70.0, self.aturan, frasa, angle)
        self.assertTrue(nilai["ditolak"])

    def test_produk_tepat_waktu_diterima(self):
        kata = sel.ratakan_kata(SEGS_B)
        frasa = sel.kata_kunci_produk(self.aturan)
        angle = sel.kata_angle(self.aturan)
        nilai = sel.nilai_kandidat(kata, 40.0, 70.0, self.aturan, frasa, angle)
        self.assertFalse(nilai["ditolak"])
        self.assertLessEqual(nilai["produk_ke"], 30)

    def test_angka_kena_penalti(self):
        kata = sel.ratakan_kata(SEGS_A)
        frasa = sel.kata_kunci_produk(self.aturan)
        angle = sel.kata_angle(self.aturan)
        bersih = sel.nilai_kandidat(kata, 0.0, 50.0, self.aturan, frasa, angle)
        kotor = sel.nilai_kandidat(kata, 0.0, 80.0, self.aturan, frasa, angle)
        self.assertGreater(bersih["skor"], kotor["skor"])
        self.assertTrue(any("Angka terucap" in a for a in kotor["alasan"]))

    def test_pilih_kandidat_lintas_file(self):
        kandidat = sel.pilih_kandidat(self.dir)
        self.assertTrue(kandidat)
        self.assertTrue(any(k["file"] == "bahan-b.mp4" and k["mulai"] == 40.0
                            for k in kandidat))
        for k in kandidat:
            self.assertGreaterEqual(k["durasi"], 15)
            self.assertLessEqual(k["durasi"], 180)
            self.assertLessEqual(k["produk_ke"], 30)
        self.assertTrue((self.dir / "kandidat-segmen.md").exists())

    def test_setujui(self):
        kandidat = sel.pilih_kandidat(self.dir)
        terpilih = sel.setujui(self.dir, [kandidat[0]["id"]])
        self.assertEqual(len(terpilih), 1)
        self.assertTrue((self.dir / "segmen-terpilih.json").exists())
        with self.assertRaises(ValueError):
            sel.setujui(self.dir, ["S99"])


class TestCompliance(ProjectFixture):
    def _cek(self, entry):
        frasa = sel.kata_kunci_produk(self.aturan)
        angle = sel.kata_angle(self.aturan)
        return compliance.cek_klip(self.dir, entry, self.aturan, frasa, angle)

    def test_klip_bersih_lolos(self):
        hasil = self._cek({"id": "S01", "sumber": "bahan-a.mp4",
                           "mulai": 0.0, "selesai": 50.0, "durasi": 50.0,
                           "file": "klip-S01.mp4"})
        self.assertEqual(hasil["status"], "LOLOS")

    def test_klip_ada_angka_gagal(self):
        hasil = self._cek({"id": "S02", "sumber": "bahan-a.mp4",
                           "mulai": 50.0, "selesai": 80.0, "durasi": 30.0,
                           "file": "klip-S02.mp4"})
        self.assertEqual(hasil["status"], "GAGAL")
        self.assertTrue(any(c["aturan"] == "sebut_angka"
                            and c["status"] == "GAGAL" for c in hasil["cek"]))

    def test_klip_produk_terlambat_gagal(self):
        hasil = self._cek({"id": "S03", "sumber": "bahan-b.mp4",
                           "mulai": 0.0, "selesai": 70.0, "durasi": 70.0,
                           "file": "klip-S03.mp4"})
        self.assertEqual(hasil["status"], "GAGAL")
        self.assertTrue(any(c["aturan"] == "produk"
                            and c["status"] == "GAGAL" for c in hasil["cek"]))

    def test_peringatan_kuning_bukan_gagal(self):
        # cek_project butuh entries; buat dari segmen terpilih
        sel.pilih_kandidat(self.dir)
        sel.setujui(self.dir, ["S01"])
        laporan = compliance.cek_project(self.dir)
        self.assertTrue(laporan["catatan_operator"])
        self.assertEqual(laporan["catatan_operator"][0]["kode"], "larangan_ai")
        self.assertTrue((self.dir / "laporan-kepatuhan.md").exists())


class TestSubmission(ProjectFixture):
    def test_batch_maks_10(self):
        entries = [{"id": f"S{i:02d}", "sumber": "bahan-a.mp4",
                    "file": f"klip-S{i:02d}.mp4", "durasi": 30.0,
                    "mulai": 0.0, "selesai": 30.0, "caption": True}
                   for i in range(1, 26)]
        (self.dir / "output" / "manifest-klip.json").write_text(
            json.dumps(entries), encoding="utf-8")
        info = submission.buat_paket(self.dir)
        self.assertEqual(info["jumlah_batch"], 3)
        daftar = (self.dir / "output" / "paket-pengajuan"
                  / "daftar-url.txt").read_text(encoding="utf-8")
        self.assertEqual(daftar.count("klip-S"), 25)
        self.assertIn("## Batch 3", daftar)
        caption = (self.dir / "output" / "paket-pengajuan"
                   / "caption-S01.txt").read_text(encoding="utf-8")
        self.assertIn("#KapsulIkanGabus", caption)
        self.assertIn("@protabumincareos_", caption)


class TestGuide(ProjectFixture):
    def test_panduan_dari_segmen_terpilih(self):
        kandidat = sel.pilih_kandidat(self.dir)
        target = next(k for k in kandidat if k["file"] == "bahan-b.mp4")
        sel.setujui(self.dir, [target["id"]])
        out = guide.buat_panduan(self.dir)
        teks = out.read_text(encoding="utf-8")
        self.assertIn("bahan-b.mp4", teks)
        self.assertIn("00:40.00", teks)          # mulai 40 detik
        self.assertIn("detik 40.0 sampai 70.0", teks)
        self.assertIn("#KapsulIkanGabus", teks)
        self.assertIn("CapCut", teks)

    def test_panduan_caption_mati(self):
        (self.dir / "project.yaml").write_text(
            'nama: "Project Tes"\nrender:\n  caption: false\n',
            encoding="utf-8")
        kandidat = sel.pilih_kandidat(self.dir)
        sel.setujui(self.dir, [kandidat[0]["id"]])
        teks = guide.buat_panduan(self.dir).read_text(encoding="utf-8")
        self.assertIn("JANGAN tambah caption", teks)


class TestPengaturanCaption(ProjectFixture):
    def test_default_nyala(self):
        self.assertTrue(assembler.pengaturan_caption(self.dir))

    def test_yaml_mati(self):
        (self.dir / "project.yaml").write_text(
            'nama: "Project Tes"\nrender:\n  caption: false\n',
            encoding="utf-8")
        self.assertFalse(assembler.pengaturan_caption(self.dir))

    def test_override_menang(self):
        (self.dir / "project.yaml").write_text(
            'nama: "Project Tes"\nrender:\n  caption: false\n',
            encoding="utf-8")
        self.assertTrue(assembler.pengaturan_caption(self.dir, override=True))
        self.assertFalse(assembler.pengaturan_caption(self.dir, override=False))


if __name__ == "__main__":
    unittest.main()
