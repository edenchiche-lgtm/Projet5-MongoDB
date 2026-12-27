# Projet 5 – DataSoluTech

## Migration de données médicales vers MongoDB

**Eden Chiche** · [Code de la soutenance](https://github.com/edenchiche-lgtm/Projet5-MongoDB)

Pour exécuter le projet, récupérer le dépôt complet. Le fichier Compose numéroté du rendu est une copie de docker-compose.yml à la racine du dépôt.

```sh
git clone https://github.com/edenchiche-lgtm/Projet5-MongoDB.git
cd Projet5-MongoDB
```

## 1. Contexte du projet

DataSoluTech souhaite mettre en place une solution de
stockage NoSQL adaptée à ses données médicales.

L'objectif est de faciliter le stockage, l'exploitation
et l'évolution des données grâce à MongoDB.

Ce projet consiste à automatiser la migration d'un
fichier CSV vers MongoDB et à rendre son déploiement
reproductible grâce à Docker.

## 2. Présentation des données

Le jeu de données utilisé est Healthcare Dataset,
disponible sur Kaggle :

https://www.kaggle.com/datasets/prasad22/healthcare-dataset

Il contient des données médicales synthétiques :

- 55 500 lignes
- 15 colonnes
- des informations démographiques
- des informations médicales
- des informations administratives et financières.

Le fichier CSV original est conservé sans modification.

## 3. Technologies utilisées

- Python : préparation et migration des données.
- Pandas : nettoyage et transformation des données.
- MongoDB : stockage NoSQL orienté documents.
- PyMongo : communication entre Python et MongoDB.
- JupyterLab : exploration et validation des données.
- Docker : conteneurisation des services.
- Docker Compose : orchestration du déploiement.

## 4. Démarrage avec Docker Compose v2

Depuis la racine du projet, avec Python 3 et Docker démarré, exécuter les commandes suivantes. Placer le CSV Kaggle décompressé dans `data/healthcare_dataset.csv` après la première commande. Ne jamais déposer de dossiers médicaux réels dans Git.

```sh
python3 init_secrets.py
docker compose build
docker compose up -d --wait mongodb
docker compose run --rm migration python Scripts/migration.py audit
docker compose run --rm migration
docker compose run --rm lecture
```

Le script d'initialisation crée trois secrets aléatoires dans un dossier privé (0700). Ne pas les régénérer pour un volume existant. Les fichiers sont lisibles par les utilisateurs des conteneurs qui les montent. Le service migration ne reçoit que writer et lecture ne reçoit que reader. Le CSV est monté en lecture seule. Les exports persistent dans audit/. Aucun port MongoDB n'est publié. Arrêter avec `docker compose down`, qui conserve le volume. Ne pas ajouter -v pour conserver les données.

**Ancien volume**. Conserver le nom du projet Compose d'origine et faire une sauvegarde indépendante du volume avant changement. Copier le mot de passe admin existant dans secrets/admin sans saut de ligne avant de démarrer la nouvelle configuration. Le script roles.js ne s'exécute automatiquement que sur une base vierge. Sur un ancien volume, exécuter après démarrage la commande suivante qui configure les deux comptes dédiés et remplace leurs droits éventuels.

```sh
docker compose exec mongodb mongosh --quiet --eval 'db.getSiblingDB("admin").auth("admin",require("fs").readFileSync("/run/secrets/admin","utf8").trim()); load("/docker-entrypoint-initdb.d/roles.js")'
```

## 5. Schéma et contrôles

Une hospitalisation correspond à un document plat dans healthcare_db.hospitalisations. Ce choix facilite la lecture d'un séjour complet. Un nom ne suffit pas pour relier les séjours d'une même personne.

| Champs | Type BSON et contrôle |
|---|---|
| _id | ObjectId unique, index automatique |
| name, gender, blood_type, medical_condition, doctor, hospital, insurance_provider, admission_type, medication, test_results | string avec au moins une lettre, espaces externes retirés, nom normalisé |
| age, room_number | entiers, âge de 0 à 120 inclus et chambre positive sur 32 bits |
| date_of_admission, discharge_date | dates, entrée AAAA-MM-JJ, sortie au plus tôt le jour de l'entrée |
| billing_amount | double fini, politique ci-dessous |

Les 15 champs source acceptent null en mode garder. Le script refuse les en-têtes incomplets, les colonnes inattendues et les lignes de largeur incorrecte avant toute écriture MongoDB. Une ligne vide de contenu, un type invalide ou une chronologie impossible entraînent un rejet. Les catégories textuelles ne sont pas validées contre un référentiel médical.

## 6. Choisir les règles et le mode

La commande par défaut ajoute les occurrences manquantes et garde les valeurs atypiques valides. Une exclusion est une décision métier à documenter. Commencer par audit, sans écriture en base.

| Option | Effet |
|---|---|
| --csv data/autre.csv | autre CSV UTF-8, mêmes colonnes dans tout ordre |
| --manquants garder ou exclure | vide, NA, N/A, NaN et null deviennent null ou entraînent un rejet |
| --negatifs garder, exclure ou zero | conserver, rejeter ou remplacer le montant par 0.0 |
| --doublons garder ou exclure | conserver toutes les occurrences ou seulement la première occurrence |

Après vérification du schéma et de la largeur, le script repère les répétitions sur les 15 cellules sans espaces externes. En mode exclusion, une répétition est écartée avant les autres règles. Les valeurs sont ensuite typées et contrôlées. Une seconde comparaison repère les collisions dues à la normalisation, avant le traitement des montants négatifs. Le mode zero contrôle aussi les collisions après correction.

Deux copies identiques en base et trois reçues donnent les résultats suivants.

| Mode | Doublons gardés | Doublons exclus |
|---|---|---|
| ajouter | 3 au total, 1 ajout | 2 au total, 0 ajout |
| remplacer | 3 au total | 1 au total |

Un fichier audit/rejets-*.csv conserve les lignes source écartées avec numéro d'enregistrement et motifs. L'ouvrir en mode texte pour éviter l'exécution de formules. Le nombre attendu concerne le lot nettoyé. En ajout, le total final inclut également les anciens documents. Les exclusions ne purgent pas la collection existante.

```sh
docker compose run --rm migration python Scripts/migration.py audit --doublons exclure --negatifs exclure --manquants exclure
docker compose run --rm migration python Scripts/migration.py ajouter --csv data/autre.csv
docker compose run --rm migration python Scripts/migration.py remplacer --doublons exclure --confirmer
docker compose run --rm lecture
```

En ajout, si une même ligne existe deux fois en base et trois fois dans le fichier, le script ajoute une occurrence. Deux lots indépendants mais strictement identiques sont donc considérés comme un rejeu. Une valeur modifiée produit une nouvelle ligne en ajout. Les exemples CRUD sont indépendants. Une modification ne déclenche aucune suppression. Pour corriger un séjour, utiliser son _id fourni par lecture et un CSV contenant l'en-tête et une ligne corrigée. Remplacer les paramètres ID et NOM ci-dessous. Le remplacement intégral régénère les identifiants.

```sh
docker compose run --rm migration python Scripts/migration.py modifier --id ID --csv data/correction.csv --confirmer
docker compose run --rm lecture python Scripts/migration.py lecture --id ID
docker compose run --rm migration python Scripts/migration.py supprimer --id ID --confirmer
docker compose run --rm migration python Scripts/migration.py restaurer --backup audit/NOM.bson --confirmer
```

## 7. Intégrité et reprise

Avant chaque écriture, le programme sauvegarde les documents avec leurs identifiants et une empreinte SHA-256 séparée. Conserver la paire .bson et .sha256 indiquée juste avant le mauvais import. Le script compare le nombre, les types, les valeurs et la multiplicité des documents attendus et relus, identifiants compris. Une exception pendant l'écriture ou le contrôle déclenche une restauration suivie d'une nouvelle vérification. La restauration manuelle sauvegarde aussi l'état courant.

### Journal et conservation

Chaque commande Python écrit dans audit/migration.log avec heure, niveau et identifiant d’exécution. Le journal conserve les comptes, le nom de la version utilisée et les échecs sans copier les lignes ni les secrets. Le fichier demo.log ne contient que la sortie du remplacement de démonstration.

À identifiants et contenus identiques, le script réutilise la même paire après comparaison de l’empreinte et des octets BSON triés. Dix essais sur un état inchangé peuvent donc partager une sauvegarde. La date du nom indique la création, la date de modification la dernière utilisation comme sauvegarde. Pour revenir à l’état précédant une opération, repérer son identifiant dans le journal puis utiliser le nom BSON avec restaurer. La restauration vide et recharge directement la collection, sans collection temporaire.

La durée proposée est de 30 jours depuis la dernière utilisation. Lancer la simulation hors migration, vérifier la liste, puis confirmer uniquement si ces états ne sont plus nécessaires. La commande protège la version la plus récente et ne traite que les paires BSON/empreinte. Chaque dossier audit doit être réservé au projet concerné.

```sh
tail -n 15 audit/migration.log
docker compose run --rm migration python Scripts/migration.py purger --jours 30
docker compose run --rm migration python Scripts/migration.py purger --jours 30 --confirmer
```

Exécuter hors écritures concurrentes. La sauvegarde en mémoire ne couvre ni les index ni les comptes. Le remplacement par suppression puis insertion n'est pas atomique. Après une coupure ou une panne persistante, remettre la base en ligne et restaurer manuellement. Protéger les copies et rejets par chiffrement, droits restreints et durée de rétention. L'empreinte détecte une corruption accidentelle. Prévoir des sauvegardes externes, TLS et un gestionnaire de secrets avant exploitation réelle.

## 8. Vérifications et soutenance

```sh
sh demo.sh
```

La démonstration utilise un projet Compose séparé avec un nouveau volume et arrête les conteneurs en sortie. Elle conserve le volume et les audits. Les tests d'intégration utilisent une collection temporaire et la suppriment après usage. Pour les seuls tests unitaires hors Docker, installer requirements.txt puis lancer `python -m unittest discover -s Tests -v`. Huit tests sont alors ignorés. Voir demo.sh pour les activer séparément avec chaque compte.

| Référence historique sur MongoDB | Résultat vérifié |
|---|---|
| Conservation intégrale | 55 500 documents |
| Même fichier en ajout | 0 insertion supplémentaire |
| Sans doublons | 54 966 documents |
| Sans montants négatifs ni doublons | 54 860 documents et 640 rejets |
| Restauration du lot intégral | 55 500 documents, contenu et identifiants vérifiés |

Sur les 108 lignes négatives, deux étaient des occurrences en double. Avec la priorité aux doublons, le bilan strict attendu est de 534 doublons puis 106 négatifs, soit 640 rejets. La suite actuelle comprend 17 tests unitaires et 8 tests avec MongoDB. Le lecteur peut lire, mais les essais de modification et de suppression sont refusés. Le rédacteur réalise le CRUD. Les deux comptes ne peuvent pas lister les utilisateurs. Le compte admin est réservé à l'administration.

Les 25 tests ont réussi sous Docker Compose avec MongoDB. Le rejeu complet sur Mac a confirmé les volumes du tableau et la répartition des motifs de rejet.

## 9. Perspectives AWS

Une tâche [ECS Fargate](https://aws.amazon.com/fargate/) peut lire le CSV depuis [S3](https://aws.amazon.com/s3/) privé et déposer les sauvegardes dans un espace distinct à accès restreint. Pour conserver MongoDB, évaluer [Atlas sur AWS](https://www.mongodb.com/cloud/atlas/aws). [DocumentDB](https://docs.aws.amazon.com/documentdb/latest/developerguide/functional-differences.html) propose une compatibilité partielle à tester avec le pilote, les types BSON et le scénario de reprise. [RDS](https://aws.amazon.com/rds/) est relationnel et ne propose pas de moteur MongoDB. Aucun service cloud n'a été déployé. Mesurer les temps, la mémoire et le coût de restauration avant dimensionnement.

## 10. Comprendre le modèle et les index

Une **base de données** regroupe les collections d’une application et sert ici de périmètre aux rôles. Une **collection** rassemble des documents de même usage. Un **document** est un ensemble de champs typés encodés en BSON. Dans cet exemple fictif, le document décrit une hospitalisation et son identifiant désigne le séjour.

```mermaid
flowchart TD
  A[healthcare_db] --> B[hospitalisations]
  B --> C[Document BSON • un séjour]
  C --> D[Identifiant ObjectId • nom • âge • genre • groupe sanguin]
  C --> E[Dates • hôpital • médecin • chambre • type d’admission]
  C --> F[Diagnostic • traitement • résultat]
  C --> G[Assureur • montant en double]
```

Le montant reste un double pour préserver le format de la migration initiale. Un usage comptable nécessiterait de définir une devise et des règles d’arrondi avant conversion en Decimal128. Les notebooks d’exploration restent facultatifs.

Le service migration crée deux index non uniques avant l’écriture. **admissions_date** sert aux recherches sur une période tous établissements confondus. **sejours_hopital** combine hospital croissant et date_of_admission décroissante pour consulter les derniers séjours d’un hôpital. L’index automatique _id sert aux corrections et suppressions ciblées. Les index coûtent de l’espace et ralentissent les insertions. La commande index utilise un plan forcé pour vérifier la disponibilité du second index, sans prétendre mesurer un gain de vitesse.

```sh
docker compose run --rm lecture python Scripts/migration.py index
docker compose run --rm lecture python Scripts/migration.py exporter
```

Le fichier audit/hospitalisations-*.jsonl contient tous les documents au format Extended JSON canonique, un par ligne. Le programme contrôle le fichier relu avant de le renommer. Cette sortie conserve ObjectId et dates, contrairement à un simple CSV. Le CSV Kaggle reste le format d’entrée courant. Pour une restauration fidèle, utiliser le couple BSON et SHA-256. L’export du lecteur exige un droit d’écriture dans le dossier local audit, sans droit de modification en base.

## 11. Authentification et séparation des droits

```mermaid
flowchart LR
  A[Initialisation] -->|admin • root| B[Gestion des utilisateurs]
  W[Service migration] -->|writer • readWrite| D[(healthcare_db)]
  R[Service lecture] -->|reader • read| D
```

MongoDB vérifie l’identité avant d’appliquer les permissions. Avec [SCRAM-SHA-256](https://www.mongodb.com/docs/manual/core/security-scram/), le serveur conserve des éléments de vérification dérivés du mot de passe avec un sel aléatoire et des itérations. Le client répond à un défi sans envoyer directement son mot de passe pendant l’authentification. Un sel distinct limite la réutilisation de calculs entre comptes. L’empreinte SHA-256 des fichiers de sauvegarde répond à un autre besoin, la détection des corruptions.

Dans cette démonstration, les fichiers de secrets contiennent les mots de passe applicatifs en clair dans un répertoire privé. Compose les monte comme fichiers et ne les chiffre pas. Le serveur lit les trois secrets à l’initialisation. Le rôle readWrite inclut aussi la gestion d’index. En production, restreindre les droits par collection, protéger les communications par TLS et organiser la rotation.

## 12. Docker et dépannage

Un conteneur isole un processus tout en partageant le noyau Linux de son hôte. Une machine virtuelle possède un système invité avec son propre noyau. Sur Mac, Docker Desktop fournit la machine virtuelle Linux dans laquelle tournent les conteneurs. Le client Docker transmet les commandes au démon qui gère images, conteneurs, volumes et réseaux. Un accès au démon est privilégié. Il ne garantit ni haute disponibilité ni sauvegarde et dépend du disque et de la mémoire disponibles.

Compose nomme le réseau interne avec le nom du projet suivi de _medical. Le montage data est un dossier du poste en lecture seule. Le volume mongodb_data appartient à Docker. Les rejets, exports et sauvegardes restent sur le poste dans audit. Les démonstrations séparées réutilisent ces dossiers mais possèdent des volumes MongoDB distincts.

- Si Docker ne répond pas, lancer Docker Desktop puis vérifier `docker info`.
- Si MongoDB reste indisponible, lire `docker compose logs mongodb` et vérifier la place avec `docker system df`. Une erreur OutOfDiskSpace peut empêcher la création d’index. Ne pas supprimer un volume contenant des données utiles.
- En cas d’erreur d’authentification, vérifier le projet Compose et les secrets liés au volume. Redémarrer un volume existant ne relance pas le script d’initialisation.
- Pour préparer les tests unitaires locaux avec Python 3.12 sur macOS ou Linux, utiliser les commandes ci-dessous. Les modules de la bibliothèque standard sont fournis avec Python.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s Tests -v
```



