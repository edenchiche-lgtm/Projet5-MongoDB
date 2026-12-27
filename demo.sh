#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 init_secrets.py
export COMPOSE_PROJECT_NAME="demo5$(date +%s)"
echo "Projet isolé $COMPOSE_PROJECT_NAME"
trap 'docker compose down' EXIT
docker compose build
docker compose up -d --wait mongodb
migration() {
  docker compose run --rm -T migration python Scripts/migration.py "$@"
}
migration audit --doublons exclure
migration ajouter
migration ajouter
migration remplacer --doublons exclure --negatifs exclure --confirmer >audit/demo.log
cat audit/demo.log
backup=$(awk '/^Sauvegarde / {print $2}' audit/demo.log)
test -n "$backup"
migration restaurer --backup "$backup" --confirmer
docker compose run --rm -T lecture
docker compose run --rm -T lecture python Scripts/migration.py index
docker compose run --rm -T lecture python Scripts/migration.py exporter
docker compose run --rm -T -e INTEGRATION=1 migration python -m unittest discover -s Tests -p 'test_qualite.py' -v
docker compose run --rm -T migration python -m unittest discover -s Tests -p 'test_migration.py' -v
docker compose run --rm -T -e LECTURE=1 lecture python -m unittest discover -s Tests -p 'test_lecture.py' -v
