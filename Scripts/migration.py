"""DataSoluTech — migration d'hospitalisations, un seul opérateur à la fois."""

import logging
import time
import argparse, csv, os, math, hashlib
from collections import Counter
from datetime import datetime
from pathlib import Path
from uuid import uuid4
import pandas as pd
from bson.json_util import dumps, loads, CANONICAL_JSON_OPTIONS
from bson import BSON, ObjectId, decode_all
from pymongo import MongoClient

LOG = logging.getLogger("migration")
DATABASE = "healthcare_db"
COLLECTION = "hospitalisations"
CHEMIN_CSV = Path("data/healthcare_dataset.csv")
COLS = "name age gender blood_type medical_condition date_of_admission doctor hospital insurance_provider billing_amount room_number admission_type discharge_date medication test_results".split()
DATES = ("date_of_admission", "discharge_date")
AUDIT = Path("audit")


def connexion(user="writer"):
    """Authentifier le rôle nécessaire sans intégrer le secret au code."""
    folder = Path("/run/secrets" if os.getenv("MONGO_HOST") else "secrets")
    return MongoClient(
        os.getenv("MONGO_HOST", "localhost"),
        username=user,
        password=(folder / user).read_text().strip(),
        authSource=DATABASE,
        serverSelectionTimeoutMS=5000,
    )


def convertir(k, v):
    """Contrôler le type et les bornes avant de construire le document BSON."""
    if k in DATES:
        return datetime.strptime(v, "%Y-%m-%d")
    if k in ("age", "room_number"):
        n = int(v)
        if not (0 <= n <= 120 if k == "age" else 1 <= n <= 2147483647):
            raise ValueError
        return n
    if k == "billing_amount":
        n = float(v)
        if not math.isfinite(n):
            raise ValueError
        return n
    if not any(c.isalpha() for c in v):
        raise ValueError
    return v.title() if k == "name" else v


def preparer_donnees(
    path=CHEMIN_CSV,
    doublons="garder",
    manquants="garder",
    negatifs="garder",
    audit=AUDIT,
):
    """Valider le schéma, filtrer et tracer chaque rejet une seule fois."""
    # Conserver les cellules brutes pour justifier chaque exclusion.
    audit.mkdir(exist_ok=True)
    rejet = audit / f"rejets-{uuid4().hex}.csv"
    docs = []
    vus = set()
    finaux = set()
    corriges = set()
    stats = Counter()
    with open(path, encoding="utf-8-sig", newline="") as src, rejet.open(
        "x", newline="", encoding="utf8"
    ) as out:
        rows = csv.reader(src, strict=True)
        header = next(rows, [])
        keys = [s.strip().lower().replace(" ", "_") for s in header]
        if sorted(keys) != sorted(COLS):
            raise ValueError("En-tête CSV incompatible")
        w = csv.writer(out)
        w.writerow(["ligne", "motif", *header])
        for i, row in enumerate(rows, 2):
            stats["source"] += 1
            if len(row) != len(keys):
                raise ValueError(f"Largeur incorrecte ligne {i}")
            # Comparer les 15 cellules avant tout filtrage, y compris les absences.
            raw_key = tuple(v.strip() for v in row)
            if raw_key in vus:
                stats["doublons"] += 1
                if doublons == "exclure":
                    w.writerow([i, "doublon", *row])
                    stats["rejets"] += 1
                    continue
            vus.add(raw_key)
            doc = {}
            motifs = []
            for k, raw in zip(keys, row):
                v = raw.strip()
                if not v or v.lower() in ("na", "null", "nan", "n/a"):
                    stats["champs_absents"] += 1
                    doc[k] = None
                    if manquants == "exclure":
                        motifs.append("absent:" + k)
                    continue
                try:
                    doc[k] = convertir(k, v)
                except (ValueError, OverflowError):
                    motifs.append("invalide:" + k)
                    stats["invalides"] += 1
            if all(doc.get(k) for k in DATES) and doc[DATES[0]] > doc[DATES[1]]:
                motifs.append("chronologie")
                stats["chronologie"] += 1
            if not any(x is not None for x in doc.values()):
                motifs.append("vide")
            # Deux écritures distinctes (nom, nombre) peuvent devenir identiques.
            if not motifs:
                key = tuple(doc[k] for k in COLS)
                if key in finaux and doublons == "exclure":
                    stats["doublons"] += 1
                    motifs.append("doublon")
                finaux.add(key)
            if not motifs and (doc.get("billing_amount") or 0) < 0:
                stats["negatifs"] += 1
                if negatifs == "exclure":
                    motifs.append("negatif")
                if negatifs == "zero":
                    doc["billing_amount"] = 0.0
            # Après remise à zéro, deux montants distincts peuvent coïncider.
            if not motifs and doublons == "exclure" and negatifs == "zero":
                final = tuple(doc[k] for k in COLS)
                if final in corriges:
                    stats["doublons"] += 1
                    motifs.append("doublon")
                corriges.add(final)
            if motifs:
                w.writerow([i, "|".join(motifs), *row])
                stats["rejets"] += 1
            else:
                docs.append(doc)
    LOG.log(logging.WARNING if stats["rejets"] else logging.INFO,
            "audit %s attendus=%d fichier=%s", dict(stats), len(docs), rejet.name)
    print(dict(stats), "attendus", len(docs), rejet)
    return pd.DataFrame(docs, columns=COLS, dtype=object)


def signature(d):
    """Stabiliser l’ordre des clés tout en distinguant les types BSON."""
    return BSON.encode(dict(sorted(d.items())))


def verifier_integrite(df_mongo, collection):
    """Comparer le lot source aux données métier sans les identifiants MongoDB."""
    if len(df_mongo) != collection.count_documents({}):
        raise ValueError("Volume incorrect")
    if Counter(map(signature, df_mongo.to_dict("records"))) != Counter(
        map(signature, collection.find({}, {"_id": 0}))
    ):
        raise ValueError("Contenu incorrect")


def sauvegarder(docs, audit):
    """Conserver une seule copie par état, identifiants compris."""
    audit.mkdir(exist_ok=True)
    path = audit / f"{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex}.bson"
    # Un ordre de lecture différent ne doit pas créer une nouvelle version.
    data = b"".join(sorted(signature(d) for d in docs))
    digest = hashlib.sha256(data).hexdigest()
    for fp in audit.glob("*.sha256"):
        previous = fp.with_suffix(".bson")
        if fp.read_text() == digest and previous.is_file() and previous.read_bytes() == data:
            path = previous
            path.touch()
            LOG.info("version réutilisée %s", path.name)
            break
    else:
        path.write_bytes(data)
        path.with_suffix(".sha256").write_text(digest)
        LOG.info("version créée %s", path.name)
    print("Sauvegarde", path, flush=True)
    return path


def retention(audit, protection, jours, confirmer=False):
    """Lister les versions expirées. La suppression nécessite une confirmation."""
    if jours < 1:
        raise ValueError("Durée positive requise")
    charger(protection)
    for path in audit.glob("*.bson"):
        if path != protection and time.time() - path.stat().st_mtime > jours * 86400:
            print("Version expirée", path.name)
            if confirmer:
                path.unlink()
                path.with_suffix(".sha256").unlink(missing_ok=True)
                LOG.info("expiration %s", path.name)


def charger(path):
    """Refuser une sauvegarde altérée avant toute suppression."""
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != path.with_suffix(".sha256").read_text():
        raise ValueError("Sauvegarde altérée")
    return decode_all(data)


def controler(c, docs):
    """Vérifier volume, contenu et multiplicité, y compris les identifiants."""
    if c.count_documents({}) != len(docs) or Counter(map(signature, docs)) != Counter(
        map(signature, c.find())
    ):
        raise ValueError("Échec du contrôle BSON")


def remplacer(c, docs):
    """Recharger la même collection pour préserver ses index, puis la relire."""
    c.delete_many({})
    if docs:
        c.insert_many(docs)
    controler(c, docs)


def migrer_donnees(c, docs, mode="ajouter", ident=None, audit=AUDIT):
    """Prévoir le résultat, sauvegarder puis exécuter une seule opération CRUD."""
    avant = list(c.find())
    if mode in ("modifier", "supprimer"):
        if not any(d["_id"] == ident for d in avant):
            raise ValueError("Identifiant inconnu")
        if mode == "modifier" and len(docs) != 1:
            raise ValueError("Une ligne attendue")
        apres = [d for d in avant if d["_id"] != ident]
        if mode == "modifier":
            apres.append(dict(docs[0], _id=ident))
    elif mode == "ajouter":
        # Consommer chaque occurrence existante une seule fois.
        restants = Counter(
            signature({k: v for k, v in d.items() if k != "_id"}) for d in avant
        )
        apres = avant.copy()
        for d in docs:
            key = signature(d)
            if restants[key]:
                restants[key] -= 1
            else:
                apres.append(dict(d, _id=ObjectId()))
    elif mode in ("remplacer", "restaurer"):
        apres = [dict(d, _id=d.get("_id", ObjectId())) for d in docs]
    else:
        raise ValueError("Mode inconnu")
    if not docs and mode not in ("supprimer", "restaurer"):
        raise ValueError("Lot vide")
    backup = sauvegarder(avant, audit)
    indexer(c)
    try:
        inserted = 0
        if mode == "ajouter":
            delta = apres[len(avant) :]
            if delta:
                inserted = len(c.insert_many(delta).inserted_ids)
        elif mode == "modifier":
            c.replace_one({"_id": ident}, apres[-1])
        elif mode == "supprimer":
            c.delete_one({"_id": ident})
        else:
            remplacer(c, apres)
            inserted = len(apres)
        controler(c, apres)
        LOG.info("contrôle BSON réussi insérés=%d total=%d", inserted, len(apres))
        print("Insérés", inserted, "total vérifié", len(apres))
    except Exception as erreur:
        LOG.error("échec %s, rollback depuis %s", type(erreur).__name__, backup.name)
        try:
            remplacer(c, charger(backup))
        except Exception:
            LOG.critical("rollback échoué, intervention requise")
            raise
        LOG.info("rollback vérifié")
        print("Retour arrière vérifié")
        raise
    return backup


def indexer(c):
    """Les index non uniques préservent les multiples occurrences d'un séjour."""
    c.create_index([("hospital", 1), ("date_of_admission", -1)], name="sejours_hopital")
    c.create_index("date_of_admission", name="admissions_date")


def exporter(c, dossier=AUDIT):
    """Écrire du JSON étendu canonique, une ligne par séjour, avec son _id."""
    dossier.mkdir(exist_ok=True)
    path = dossier / f"hospitalisations-{uuid4().hex}.jsonl"
    temp = path.with_suffix(".partial")
    with temp.open("x", encoding="utf-8") as stream:
        for doc in c.find():
            stream.write(
                dumps(doc, json_options=CANONICAL_JSON_OPTIONS, ensure_ascii=False)
                + "\n"
            )
    # Vérifier le fichier relu avant de le rendre disponible.
    with temp.open(encoding="utf-8") as stream:
        docs = [loads(line) for line in stream]
    controler(c, docs)
    temp.rename(path)
    print("Export vérifié", len(docs), path)
    return path


def main():
    """Séparer les commandes de lecture et les écritures à confirmer."""
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument(
        "action",
        nargs="?",
        default="ajouter",
        choices="audit ajouter remplacer modifier supprimer restaurer lecture exporter index purger".split(),
    )
    p.add_argument("--csv", type=Path, default=CHEMIN_CSV)
    p.add_argument("--id", type=ObjectId)
    p.add_argument("--backup", type=Path)
    p.add_argument("--confirmer", action="store_true")
    for option in ("doublons", "manquants", "negatifs"):
        p.add_argument(
            "--" + option,
            choices=["garder", "exclure"] + (["zero"] if option == "negatifs" else []),
            default="garder",
        )
    p.add_argument("--jours", type=int, default=30)
    a = p.parse_args()
    LOG.info("action=%s doublons=%s manquants=%s negatifs=%s",
             a.action, a.doublons, a.manquants, a.negatifs)
    if a.action == "purger":
        versions = list(AUDIT.glob("*.bson"))
        if versions:
            retention(AUDIT, max(versions, key=lambda x: x.stat().st_mtime_ns),
                      a.jours, a.confirmer)
        return
    if (
        a.action in ("remplacer", "supprimer", "restaurer", "modifier")
        and not a.confirmer
    ):
        p.error("--confirmer requis")
    docs = []
    if a.action == "restaurer":
        if not a.backup:
            p.error("--backup requis")
        docs = charger(a.backup)
    elif a.action not in ("lecture", "supprimer", "exporter", "index"):
        docs = preparer_donnees(a.csv, a.doublons, a.manquants, a.negatifs).to_dict(
            "records"
        )
        if a.action == "audit":
            return
    with connexion(
        "reader" if a.action in ("lecture", "exporter", "index") else "writer"
    ) as client:
        c = client[DATABASE][COLLECTION]
        if a.action == "exporter":
            exporter(c)
        elif a.action == "index":
            print("Index", sorted(c.index_information()))
            exemple = c.find_one({"hospital": {"$type": "string"}}, {"hospital": 1})
            if not exemple:
                print("Aucun établissement à interroger")
                return
            stats = (
                c.find({"hospital": exemple["hospital"]})
                .sort("date_of_admission", -1)
                .hint("sejours_hopital")
                .explain()["executionStats"]
            )
            print("Clés examinées", stats["totalKeysExamined"])
        elif a.action == "lecture":
            print(
                c.count_documents({}),
                c.find_one({"_id": a.id} if a.id else {}, {"_id": 1, "age": 1}),
            )
        else:
            migrer_donnees(c, docs, a.action, a.id)


if __name__ == "__main__":
    os.umask(0o077)
    AUDIT.mkdir(exist_ok=True)
    logging.basicConfig(filename=AUDIT / "migration.log", level=logging.INFO,
                        format=f"%(asctime)s %(levelname)s {uuid4().hex} %(message)s")
    try:
        main()
    except (Exception, SystemExit) as exc:
        # Les exceptions du pilote peuvent inclure des informations médicales.
        if not isinstance(exc, SystemExit) or exc.code:
            LOG.error("arrêt %s", type(exc).__name__)
        raise
    else:
        LOG.info("fin réussie")
