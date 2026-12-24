#!/bin/bash
# Nach $HERMES_HOME/scripts/ kopieren: Hermes-Cron startet nur Skripte aus diesem Ordner.
# PYTHONPATH wird geleert, weil Hermes ihn auf seine eigene Python-Version setzt.
unset PYTHONPATH PYTHONHOME
H="${HERMES_HOME:-$HOME/.hermes}"
PY="${SKILL_PYTHON:-python3}"   # bei Bedarf Pfad zu einem venv mit den nötigen Paketen
S="$(find -L "$H/skills" -path '*/kleinanzeigen-watch/scripts/kleinanzeigen_watch.py' -print -quit)"
[ -n "$S" ] || { echo "Skill kleinanzeigen-watch nicht gefunden unter $H/skills" >&2; exit 1; }
exec "$PY" "$S" "$@"
