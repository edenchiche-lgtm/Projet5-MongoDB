import os, csv, unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from pymongo.errors import OperationFailure
from Scripts import migration as m

ROW = "Alice,30,Female,A+,Asthma,2024-01-03,Smith,Central,Bupa,15.25,8,Urgent,2024-01-04,Aspirin,Normal".split(
    ","
)


class Qualite(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def lire(self, *rows, **kw):
        f = self.root / "test.csv"
        with f.open("w", newline="") as stream:
            csv.writer(stream).writerows([m.COLS, *rows])
        return m.preparer_donnees(f, audit=self.root, **kw).to_dict("records")

    def test_schema(self):
        for header in (m.COLS[:-1], m.COLS + ["x"], m.COLS[:-1] + ["age"]):
            f = self.root / "colonnes.csv"
            f.write_text(",".join(header))
            with self.assertRaises(ValueError):
                m.preparer_donnees(f, audit=self.root)

    def test_priorite_doublons(self):
        row = ROW.copy()
        row[9] = "-1"
        self.assertFalse(self.lire(row, row, doublons="exclure", negatifs="exclure"))
        with next(self.root.glob("rejets*")).open() as f:
            self.assertEqual([r["motif"] for r in csv.DictReader(f)], ["negatif", "doublon"])

    def test_zero_sans_collision(self):
        rows = [ROW[:9] + [v] + ROW[10:] for v in ("-1", "0", "-2")]
        self.assertEqual(len(self.lire(*rows, doublons="exclure", negatifs="zero")), 1)

    def test_dix_copies(self):
        docs = [{"age": 31}, {"age": 40}]
        p = m.sauvegarder(docs, self.root)
        for _ in range(9):
            self.assertEqual(p, m.sauvegarder(docs[::-1], self.root))
        self.assertEqual(len(list(self.root.glob("*.bson"))), 1)

    def test_retention(self):
        old = m.sauvegarder([], self.root)
        recent = m.sauvegarder([{"age": 1}], self.root)
        for p in (old, recent):
            os.utime(p, (1, 1))
        m.retention(self.root, recent, 30)
        self.assertTrue(old.exists())
        m.retention(self.root, recent, 30, True)
        self.assertFalse(old.exists())
        self.assertFalse(old.with_suffix(".sha256").exists())
        self.assertEqual(m.charger(recent), [{"age": 1}])

    def test_age_et_trace(self):
        self.assertEqual(self.lire(["Alice", "texte", *ROW[2:]]), [])
        self.assertIn("invalide:age", next(self.root.glob("rejets*")).read_text())

    def test_types(self):
        for i, k in enumerate(m.COLS):
            with self.subTest(k=k):
                row = ROW.copy()
                row[i] = "erreur" if i in (1, 5, 9, 10, 12) else "123"
                self.assertFalse(self.lire(row))

    def test_anomalies(self):
        for i, v in [(1, "130"), (9, "inf"), (12, "2023-01-01"), (10, "-1")]:
            row = ROW.copy()
            row[i] = v
            self.assertFalse(self.lire(row))

    def test_manquants(self):
        row = ROW.copy()
        row[1] = ""
        self.assertIsNone(self.lire(ROW, row)[1]["age"])
        self.assertEqual(len(self.lire(ROW, row, manquants="exclure")), 1)

    def test_negatifs(self):
        row = ROW.copy()
        row[9] = "-2"
        self.assertEqual(self.lire(row)[0]["billing_amount"], -2)
        self.assertEqual(self.lire(row, negatifs="zero")[0]["billing_amount"], 0)
        self.assertFalse(self.lire(row, negatifs="exclure"))

    def test_occurrences(self):
        self.assertEqual(len(self.lire(ROW, ROW)), 2)
        self.assertEqual(len(self.lire(ROW, ROW, doublons="exclure")), 1)

    def test_sauvegarde_alteree(self):
        p = m.sauvegarder([], self.root)
        p.write_bytes(b"x")
        with self.assertRaises(ValueError):
            m.charger(p)


@unittest.skipUnless(os.getenv("INTEGRATION") == "1", "MongoDB requis")
class Mongo(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        client = m.connexion()
        self.addCleanup(client.close)
        self.c = client[m.DATABASE]["test_" + uuid4().hex]
        self.addCleanup(self.c.drop)
        self.row = {k: m.convertir(k, v) for k, v in zip(m.COLS, ROW)}

    def run_batch(self, docs, mode="ajouter", ident=None):
        return m.migrer_donnees(self.c, docs, mode, ident, self.root)

    def test_crud_rejeu_restauration(self):
        self.run_batch([self.row] * 2)
        self.run_batch([self.row] * 2)
        self.assertEqual(self.c.count_documents({}), 2)
        backup = self.run_batch([self.row], "remplacer")
        self.assertEqual(self.c.count_documents({}), 1)
        ident = self.c.find_one()["_id"]
        self.run_batch([dict(self.row, age=41)], "modifier", ident)
        self.assertEqual(self.c.find_one()["age"], 41)
        self.run_batch([], "supprimer", ident)
        self.assertEqual(self.c.count_documents({}), 0)
        self.run_batch(m.charger(backup), "restaurer")
        self.assertEqual(self.c.count_documents({}), 2)

    def test_rollback(self):
        self.run_batch([self.row])
        before = list(self.c.find())
        with patch.object(m, "controler", side_effect=[ValueError(), None]):
            with self.assertRaises(ValueError):
                self.run_batch([dict(self.row, age=32)], "remplacer")
        self.assertEqual(list(self.c.find()), before)

    def test_writer_non_admin(self):
        with self.assertRaises(OperationFailure) as err:
            self.c.database.command("usersInfo", 1)
        self.assertEqual(err.exception.code, 13)

    def test_export_complet(self):
        self.run_batch([self.row] * 2)
        with m.exporter(self.c, self.root).open() as stream:
            docs = [m.loads(line) for line in stream]
        self.assertEqual(len(docs), 2)
        self.assertEqual(docs, list(self.c.find()))

    def test_indexes(self):
        self.run_batch([self.row] * 2)
        self.assertEqual(
            self.c.index_information()["sejours_hopital"]["key"],
            [("hospital", 1), ("date_of_admission", -1)],
        )
        self.assertEqual(len(list(self.c.find().hint("admissions_date"))), 2)

    def test_quatre_combinaisons(self):
        f = self.root / "source.csv"
        with f.open("w", newline="") as stream:
            csv.writer(stream).writerows([m.COLS, ROW, ROW, ROW])
        for mode, option, attendu in [
            ("ajouter", "garder", 3), ("ajouter", "exclure", 2),
            ("remplacer", "garder", 3), ("remplacer", "exclure", 1)
        ]:
            with self.subTest(mode=mode, doublons=option):
                self.run_batch([self.row] * 2, "remplacer")
                docs = m.preparer_donnees(f, doublons=option, audit=self.root)
                for _ in range(2):
                    self.run_batch(docs.to_dict("records"), mode)
                    self.assertEqual(self.c.count_documents({}), attendu)

    def test_nouveau_lot(self):
        self.run_batch([self.row])
        self.run_batch([self.row, dict(self.row, age=42)])
        self.assertEqual(self.c.count_documents({}), 2)
        self.assertEqual(self.c.count_documents({"age": 42}), 1)
