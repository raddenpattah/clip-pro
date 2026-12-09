"""Tes mode "Potong Saja": grouping, cutter (ffmpeg asli, video uji
kecil), dan upgrade editor transkrip banyak bahan.

Jalankan: venv/bin/python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import cutter
import grouping
import transkrip_editor as te

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _seg(id_, mulai, durasi, skor=5.0, produk_ke=None, alasan=None,
         file="bahan-a.mp4"):
    return {"id": id_, "file": file, "mulai": mulai,
            "selesai": mulai + durasi, "durasi": durasi, "skor": skor,
            "produk_ke": produk_ke, "alasan": alasan or [],
            "cuplikan": ""}


ATURAN_RINGKAS = {"durasi_detik": {"min": 15, "maks": 180},
                  "produk_wajib_dibahas": True,
                  "produk": {"nama": "Protabumin Careos",
                             "wajib_disebut": True},
                  "produk_masuk_maks_detik": 30,
                  "hashtags": ["#ProtaBuminCareos"],
                  "tags": ["@protabumincareos_"],
                  "larangan": [], "peringatan": []}


class TestGrouping(unittest.TestCase):
    def _terpilih(self):
        return [
            _seg("S01", 0, 20, skor=10,
                 alasan=["Hook: ada kata tanya di awal (+3)"]),
            _seg("S02", 40, 30, skor=12, produk_ke=5.0,
                 alasan=["Produk disebut di detik ke-5 (+10)"]),
            _seg("S03", 90, 20, skor=8,
                 alasan=["Hard selling: ['cek'] (+3)"]),
            _seg("S04", 5, 100, skor=5),
        ]

    def test_peran(self):
        t = {k["id"]: k for k in self._terpilih()}
        self.assertEqual(grouping.peran_segmen(t["S01"]), "hook")
        self.assertEqual(grouping.peran_segmen(t["S02"]), "produk")
        self.assertEqual(grouping.peran_segmen(t["S03"]), "penutup")
        self.assertEqual(grouping.peran_segmen(t["S04"]), "isi")

    def test_satu_kelompok_urut_peran(self):
        kelompok = grouping.usulkan(self._terpilih(), ATURAN_RINGKAS)
        self.assertEqual(len(kelompok), 1)
        ids = kelompok[0]["segmen"]
        self.assertEqual(sorted(ids), ["S01", "S02", "S03", "S04"])
        self.assertEqual(ids[0], "S01")    # hook selalu di depan
        self.assertEqual(ids[-1], "S03")   # penutup selalu di akhir

    def test_batas_durasi_memecah_kelompok(self):
        aturan = dict(ATURAN_RINGKAS)
        aturan["durasi_detik"] = {"min": 15, "maks": 60}
        kelompok = grouping.usulkan(self._terpilih(), aturan)
        semua = [s for g in kelompok for s in g["segmen"]]
        self.assertEqual(sorted(semua), ["S01", "S02", "S03", "S04"])
        self.assertGreater(len(kelompok), 1)
        durasi = {k["id"]: k["durasi"] for k in self._terpilih()}
        for g in kelompok:
            total = sum(durasi[s] for s in g["segmen"])
            # kelompok multi-segmen tidak boleh melewati maks brief
            if len(g["segmen"]) > 1:
                self.assertLessEqual(total, 60)

    def test_teks_bolak_balik(self):
        kelompok = [{"video": 1, "segmen": ["S01", "S02"]},
                    {"video": 2, "segmen": ["S03"]}]
        teks = grouping.ke_teks(kelompok)
        self.assertIn("video 1: S01, S02", teks)
        balik = grouping.dari_teks(teks, {"S01", "S02", "S03"})
        self.assertEqual(balik, kelompok)

    def test_teks_id_asing_ditolak(self):
        with self.assertRaises(ValueError):
            grouping.dari_teks("video 1: S01, S99", {"S01", "S02"})
        with self.assertRaises(ValueError):
            grouping.dari_teks("video 1: S01\nvideo 2: S01", {"S01"})


class ProyekFixture(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="clippro-cut-"))
        (self.dir / "bahan").mkdir()
        (self.dir / "transkrip").mkdir()
        aturan = (REPO / "contoh" / "protabumin" / "aturan.json")
        shutil.copy(aturan, self.dir / "aturan.json")
        (self.dir / "project.yaml").write_text(
            'nama: "Project Tes"\nplatform: [tiktok]\nbahasa: id\n',
            encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def _tulis_transkrip(folder, stem, spesifikasi):
    segs = []
    for mulai, selesai, teks in spesifikasi:
        kata = teks.split()
        langkah = (selesai - mulai) / len(kata)
        segs.append({
            "start": mulai, "end": selesai, "text": teks,
            "words": [{"word": w,
                       "start": round(mulai + i * langkah, 3),
                       "end": round(mulai + (i + 1) * langkah, 3)}
                      for i, w in enumerate(kata)]})
    (Path(folder) / "transkrip" / f"{stem}.json").write_text(
        json.dumps(segs), encoding="utf-8")
    return segs


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg/ffprobe tidak ada")
class TestCutter(ProyekFixture):
    def setUp(self):
        super().setUp()
        # Video uji asli: 8 detik, 320x240 (rasio 4:3, BUKAN 9:16 —
        # cutter tidak boleh mengubahnya), ada audio.
        video = self.dir / "bahan" / "bahan-a.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error",
             "-f", "lavfi", "-i", "testsrc2=duration=8:size=320x240:rate=10",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=8",
             "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac",
             "-shortest", str(video)], check=True)
        _tulis_transkrip(self.dir, "bahan-a", [
            (0.0, 4.0, "kenapa luka lama keringnya"),
            (4.0, 8.0, "protabumin careos kapsul ikan gabus"),
        ])
        terpilih = [
            _seg("S01", 0.0, 3.0, skor=10,
                 alasan=["Hook: ada kata tanya di awal (+3)"]),
            _seg("S02", 4.0, 3.0, skor=12, produk_ke=1.0,
                 alasan=["Produk disebut di detik ke-1 (+10)"]),
        ]
        (self.dir / "segmen-terpilih.json").write_text(
            json.dumps({"terpilih": terpilih}), encoding="utf-8")

    def _probe(self, p):
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height:format=duration",
             "-of", "json", str(p)], capture_output=True, text=True)
        return json.loads(r.stdout)

    def test_rentang_potong_clamp(self):
        self.assertEqual(cutter.rentang_potong(0.5, 3.0, 8.0, 1.0),
                         (0.0, 4.0))
        self.assertEqual(cutter.rentang_potong(5.0, 7.5, 8.0, 1.0),
                         (4.0, 8.0))
        self.assertEqual(cutter.rentang_potong(2.0, 5.0, 8.0, 1.0),
                         (1.0, 6.0))

    def test_folder_per_video(self):
        info, gagal = cutter.jalankan(self.dir, handle=1.0)
        self.assertEqual(gagal, [])
        self.assertEqual(len(info), 1)
        vdir = self.dir / "hasil" / "video-01"
        berkas = sorted(p.name for p in vdir.iterdir())
        self.assertEqual(berkas, ["01-hook.mp4", "02-produk.mp4",
                                  "panduan.txt"])
        # S01: 0-3 + handle -> 0-4 (4 dtk); resolusi tetap 320x240.
        probe = self._probe(vdir / "01-hook.mp4")
        self.assertEqual(probe["streams"][0]["width"], 320)
        self.assertEqual(probe["streams"][0]["height"], 240)
        self.assertAlmostEqual(
            float(probe["format"]["duration"]), 4.0, delta=0.4)
        # S02: 4-7 + handle -> 3-8 (5 dtk, ter-clamp akhir sumber).
        probe2 = self._probe(vdir / "02-produk.mp4")
        self.assertAlmostEqual(
            float(probe2["format"]["duration"]), 5.0, delta=0.4)

        panduan = (vdir / "panduan.txt").read_text(encoding="utf-8")
        self.assertIn("01-hook.mp4", panduan)
        self.assertIn("bahan-a.mp4", panduan)
        self.assertIn("kenapa luka lama keringnya", panduan)
        self.assertIn("#KapsulIkanGabus", panduan)
        self.assertIn("@protabumincareos_", panduan)
        self.assertIn("detik ke-30", panduan)
        self.assertTrue((self.dir / "hasil"
                         / "manifest-potongan.json").exists())
        self.assertTrue((self.dir / "kelompok-video.json").exists())


class TestEditorBanyakBahan(ProyekFixture):
    def setUp(self):
        super().setUp()
        _tulis_transkrip(self.dir, "bahan-a", [
            (0.0, 5.0, "minum portabumin tiap pagi hari"),
            (5.0, 10.0, "portabumin bikin badan segar"),
        ])
        _tulis_transkrip(self.dir, "bahan-b", [
            (0.0, 5.0, "dia juga minum portabumin kemarin"),
        ])

    def test_status_awal_belum_diedit(self):
        status = {s["stem"]: s["sudah_diedit"]
                  for s in te.status_stem(self.dir)}
        self.assertEqual(status, {"bahan-a": False, "bahan-b": False})

    def test_cari_ganti_serentak(self):
        hasil = te.cari_ganti_semua(self.dir, "portabumin", "protabumin")
        self.assertEqual(hasil["_total"], 3)
        self.assertEqual(hasil["bahan-a"], 2)
        self.assertEqual(hasil["bahan-b"], 1)
        for stem in ("bahan-a", "bahan-b"):
            segs = json.loads((self.dir / "transkrip" / f"{stem}.json")
                              .read_text(encoding="utf-8"))
            teks = " ".join(s["text"] for s in segs)
            self.assertNotIn("portabumin", teks)
            self.assertIn("protabumin", teks)
            # cap waktu kata dibangun ulang menutupi rentang segmen
            for s in segs:
                self.assertEqual(s["words"][0]["start"], s["start"])
                self.assertEqual(s["words"][-1]["end"], s["end"])
        status = {s["stem"]: s["sudah_diedit"]
                  for s in te.status_stem(self.dir)}
        self.assertTrue(all(status.values()))

    def test_cari_ganti_peka_kapital(self):
        hasil = te.cari_ganti_semua(self.dir, "PORTABUMIN", "X",
                                    beda_kapital=True)
        self.assertEqual(hasil["_total"], 0)

    def test_kamus_dan_saran(self):
        kamus = te.kamus_brief(self.dir)
        self.assertIn("Protabumin", kamus)
        saran = te.saran_perbaikan(self.dir, "bahan-a")
        cocok = [s for s in saran if s["kata"] == "portabumin"]
        self.assertTrue(cocok)
        self.assertEqual(cocok[0]["saran"].lower(), "protabumin")
        self.assertEqual(cocok[0]["jumlah"], 2)
        # saran tidak mengubah file apa pun
        segs = json.loads((self.dir / "transkrip" / "bahan-a.json")
                          .read_text(encoding="utf-8"))
        self.assertIn("portabumin", segs[0]["text"])

    def test_kandidat_cek_teks(self):
        kandidat = [
            {"id": f"S{i:02d}", "file": "bahan-a.mp4", "skor": 20 - i,
             "mulai": 0.0, "selesai": 10.0}
            for i in range(1, 8)]
        kandidat.append({"id": "S08", "file": "bahan-b.mp4",
                         "skor": 1.0, "mulai": 0.0, "selesai": 5.0})
        (self.dir / "kandidat-segmen.json").write_text(
            json.dumps(kandidat), encoding="utf-8")
        cek_a = te.kandidat_cek_teks(self.dir, "bahan-a")
        self.assertEqual([k["id"] for k in cek_a],
                         ["S01", "S02", "S03", "S04", "S05"])
        self.assertEqual(te.kandidat_cek_teks(self.dir, "bahan-b"), [])


if __name__ == "__main__":
    unittest.main()
