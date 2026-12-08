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

import os
from unittest import mock

import assembler
import brief_analyzer
import compliance
import gemini_client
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


class TestTimelineSmartCrop(ProjectFixture):
    """Regresi: _timeline mode project harus meneruskan config.yaml
    ke prepare_smart_crop. Sebelumnya cfg={} dikirim, sehingga
    reframe.enabled selalu False dan semua klip jatuh ke crop
    tengah statis — wajah pembicara tidak pernah diikuti."""

    def test_meneruskan_config_reframe_bukan_kosong(self):
        import clipforge
        diterima = {}

        def palsu(**kw):
            diterima.update(kw)
            return [(0.0, 100)], True

        asli = clipforge.prepare_smart_crop
        clipforge.prepare_smart_crop = palsu
        try:
            hasil = assembler._timeline(
                Path("video.mp4"), 0.0, 10.0, self.dir / "temp", "klip-S01")
        finally:
            clipforge.prepare_smart_crop = asli
        self.assertEqual(hasil, [(0.0, 100)])
        cfg = diterima.get("cfg") or {}
        self.assertTrue(cfg.get("reframe", {}).get("enabled"),
                        "cfg yang diteruskan harus punya reframe.enabled=True")


class TestGeminiClient(unittest.TestCase):
    def _tulis_config(self, isi: str) -> Path:
        d = Path(tempfile.mkdtemp(prefix="clippro-gemini-"))
        p = d / "config.yaml"
        p.write_text(isi, encoding="utf-8")
        self.addCleanup(shutil.rmtree, d, True)
        return p

    def test_baca_dari_config(self):
        p = self._tulis_config(
            "gemini:\n  enabled: false\n  api_key: 'kunci-file'\n"
            "  model: model-file\n")
        with mock.patch.dict(os.environ,
                             {"GEMINI_API_KEY": "", "GEMINI_MODEL": ""}):
            cfg = gemini_client.muat_pengaturan(p)
        self.assertEqual(cfg, {"enabled": False, "api_key": "kunci-file",
                               "model": "model-file"})

    def test_env_menimpa_config(self):
        p = self._tulis_config(
            "gemini:\n  api_key: 'kunci-file'\n  model: model-file\n")
        with mock.patch.dict(os.environ,
                             {"GEMINI_API_KEY": "kunci-env",
                              "GEMINI_MODEL": "model-env"}):
            cfg = gemini_client.muat_pengaturan(p)
        self.assertEqual(cfg["api_key"], "kunci-env")
        self.assertEqual(cfg["model"], "model-env")
        self.assertTrue(cfg["enabled"])

    def test_default_tanpa_file(self):
        with mock.patch.dict(os.environ,
                             {"GEMINI_API_KEY": "", "GEMINI_MODEL": ""}):
            cfg = gemini_client.muat_pengaturan(Path("/tidak/ada/config.yaml"))
        self.assertEqual(cfg["api_key"], "")
        self.assertEqual(cfg["model"], gemini_client.MODEL_DEFAULT)
        self.assertTrue(cfg["enabled"])

    def test_tanpa_kunci_analisa_tetap_jalan(self):
        with mock.patch.object(gemini_client, "muat_pengaturan",
                               return_value={"enabled": True, "api_key": "",
                                             "model": "x"}):
            aturan = brief_analyzer.perkaya_gemini("brief apa pun", {"do": []})
        self.assertNotIn("gemini", aturan)


class TestGeminiDiSelector(ProjectFixture):
    def test_angle_dan_persona_gemini_ikut_menilai(self):
        aturan = json.loads(json.dumps(self.aturan))
        aturan["gemini"] = {
            "angle_wajib": ["testimoni ibu menyusui"],
            "keyword_persona": ["ibu muda galau"],
        }
        angle, persona = sel.himpunan_skor(aturan)
        self.assertIn("menyusui", angle)
        self.assertIn("galau", persona)

        segs = buat_segs([
            (0.0, 30.0, "protabumin careos kapsul ikan gabus testimoni "
                        "ibu menyusui yang galau soal pemulihan"),
        ])
        kata = sel.ratakan_kata(segs)
        frasa = sel.kata_kunci_produk(aturan)
        dengan = sel.nilai_kandidat(kata, 0.0, 30.0, aturan, frasa,
                                    angle, persona)
        tanpa = sel.nilai_kandidat(kata, 0.0, 30.0, aturan, frasa,
                                   sel.kata_angle(aturan), None)
        self.assertGreater(dengan["skor"], tanpa["skor"])
        self.assertTrue(any("Persona cocok" in a for a in dengan["alasan"]))


class TestDaftarKandidatUI(unittest.TestCase):
    """_daftar_kandidat harus cocok format asli kandidat-segmen.json
    (list langsung dari segment_selector, bukan dict)."""

    def test_format_list_asli(self):
        import project_app
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "kandidat-segmen.json"
            p.write_text(json.dumps([{
                "id": "S01", "file": "a.mp4", "mulai": 0.0,
                "selesai": 30.0, "skor": 12.5,
                "alasan": ["Produk disebut di awal"],
            }]), encoding="utf-8")
            daftar, pilihan = project_app._daftar_kandidat(d)
            self.assertIn("S01", daftar)
            self.assertEqual(len(pilihan), 1)

    def test_belum_ada_file(self):
        import project_app
        with tempfile.TemporaryDirectory() as d:
            daftar, pilihan = project_app._daftar_kandidat(d)
            self.assertEqual(daftar, "")
            self.assertEqual(pilihan, [])

    def test_setujui_lewat_ui_jalan(self):
        # Jalur persis tombol Setujui Pilihan: label checkbox ->
        # project_app.setujui -> subprocess project.py approve.
        import project_app
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "kandidat-segmen.json").write_text(json.dumps([{
                "id": "S01", "file": "a.mp4", "mulai": 0.0,
                "selesai": 30.0, "skor": 9.0, "alasan": [],
            }]), encoding="utf-8")
            hasil = project_app.setujui(d, ["S01 — a.mp4 0.0–30.0s (skor 9.0)"])
            self.assertIn("1 segmen disetujui", hasil)
            self.assertTrue((Path(d) / "segmen-terpilih.json").exists())


class TestTranskripEditor(unittest.TestCase):
    def _proyek(self, d):
        segs = [
            {"start": 0.0, "end": 4.0, "text": "halo semua",
             "words": [{"word": "halo", "start": 0.0, "end": 2.0},
                       {"word": "semua", "start": 2.0, "end": 4.0}]},
            {"start": 4.0, "end": 10.0, "text": "nama saya daraa",
             "words": [{"word": "nama", "start": 4.0, "end": 6.0},
                       {"word": "saya", "start": 6.0, "end": 8.0},
                       {"word": "daraa", "start": 8.0, "end": 10.0}]},
        ]
        tdir = Path(d) / "transkrip"
        tdir.mkdir(parents=True)
        (tdir / "film.json").write_text(json.dumps(segs),
                                        encoding="utf-8")
        return segs

    def test_edit_satu_semen_kata_dibangun_ulang(self):
        import transkrip_editor as te
        with tempfile.TemporaryDirectory() as d:
            asli = self._proyek(d)
            teks = te.muat_teks(d, "film")
            self.assertIn("«0.0–4.0» halo semua", teks)
            teks = teks.replace("nama saya daraa", "namaku Dara asli")
            diubah, total = te.terapkan(d, "film", teks)
            self.assertEqual((diubah, total), (1, 2))
            segs = json.loads((Path(d) / "transkrip" / "film.json")
                              .read_text(encoding="utf-8"))
            # Segmen tak berubah: kata + waktu persis aslinya.
            self.assertEqual(segs[0]["words"], asli[0]["words"])
            # Segmen berubah: teks baru, kata menutupi rentang yang sama.
            self.assertEqual(segs[1]["text"], "namaku Dara asli")
            kata = segs[1]["words"]
            self.assertEqual([k["word"] for k in kata],
                             ["namaku", "Dara", "asli"])
            self.assertEqual(kata[0]["start"], 4.0)
            self.assertEqual(kata[-1]["end"], 10.0)

    def test_jumlah_baris_berubah_ditolak(self):
        import transkrip_editor as te
        with tempfile.TemporaryDirectory() as d:
            self._proyek(d)
            with self.assertRaises(ValueError):
                te.terapkan(d, "film", "cuma satu baris")

    def test_tanpa_penanda_waktu_tetap_jalan(self):
        import transkrip_editor as te
        with tempfile.TemporaryDirectory() as d:
            self._proyek(d)
            diubah, _ = te.terapkan(
                d, "film", "halo semua\nnama saya daraa")
            self.assertEqual(diubah, 0)


class TestUnduhFolderDrive(unittest.TestCase):
    def test_folder_diratakan_ke_bahan(self):
        import types
        import fetch_sources

        def unduh_palsu(id=None, output=None, **kw):
            out = Path(output)
            (out / "TRAILER.mp4").write_bytes(b"video")
            sub = out / "SUB"
            sub.mkdir()
            (sub / "COVER.jpg").write_bytes(b"gambar")
            return [str(out / "TRAILER.mp4"), str(sub / "COVER.jpg")]

        palsu = types.ModuleType("gdown")
        palsu.download_folder = unduh_palsu
        tujuan = Path(tempfile.mkdtemp(prefix="clippro-drive-"))
        with mock.patch.dict(sys.modules, {"gdown": palsu}):
            hasil = fetch_sources.unduh_sumber(
                "https://drive.google.com/drive/folders/ABC123",
                tujuan, "TRAILER SOSMED")
        nama = sorted(p.name for p in tujuan.iterdir() if p.is_file())
        self.assertEqual(nama, ["TRAILER-SOSMED__COVER.jpg",
                                "TRAILER-SOSMED__TRAILER.mp4"])
        self.assertEqual(hasil["jenis"], "drive_folder")
        self.assertFalse((tujuan / ".unduh-TRAILER-SOSMED").exists())

    def test_file_drive_tanpa_argumen_usang(self):
        import types
        import fetch_sources

        def unduh_file(id=None, output=None, quiet=False):
            p = Path(output) / "del1466.MP4"
            p.write_bytes(b"video")
            return str(p)

        palsu = types.ModuleType("gdown")
        palsu.download = unduh_file
        tujuan = Path(tempfile.mkdtemp(prefix="clippro-drivefile-"))
        with mock.patch.dict(sys.modules, {"gdown": palsu}):
            hasil = fetch_sources.unduh_sumber(
                "https://drive.google.com/file/d/XYZ789/view",
                tujuan, "KONTEN 3 JARI")
        self.assertEqual(hasil["jenis"], "drive")
        self.assertTrue(hasil["file"].endswith("del1466.MP4"))

    def test_sumber_sudah_ada_dilewati(self):
        import fetch_sources

        tujuan = Path(tempfile.mkdtemp(prefix="clippro-skip-"))
        (tujuan / "TRAILER-SOSMED__TRAILER.mp4").write_bytes(b"video")
        hasil = fetch_sources.unduh_sumber(
            "https://drive.google.com/drive/folders/ABC123",
            tujuan, "TRAILER SOSMED")
        self.assertEqual(hasil["file"],
                         str(tujuan / "TRAILER-SOSMED__TRAILER.mp4"))


if __name__ == "__main__":
    unittest.main()
