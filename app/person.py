import logging
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

from flask import Blueprint, current_app, jsonify, request


LOGGER = logging.getLogger("health_easy.person")
SOURCE_PATTERN = re.compile(r"^[a-z0-9_]+$")
PERSON_ENTITY_PATTERN = re.compile(r"^person\.[a-z0-9_]+$")

blueprint = Blueprint("person", __name__)


class PersonDirectoryUnavailable(RuntimeError):
    pass


def configure(app, database_connector, webhook_request):
    app.config["PERSON_DATABASE_CONNECTOR"] = database_connector
    app.config["PERSON_WEBHOOK_REQUEST"] = webhook_request
    app.register_blueprint(blueprint)


def get_binding(
    connection: sqlite3.Connection, source: str, external_id: str
) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT source, external_id, person_entity_id, person_name, updated_at
        FROM person_bindings
        WHERE source = ? AND external_id = ?
        """,
        (source, external_id),
    ).fetchone()
    return None if row is None else dict(row)


def save_binding(
    connection: sqlite3.Connection,
    source: str,
    external_id: str,
    person_entity_id: str,
    person_name: str,
    updated_at: str,
) -> None:
    connection.execute(
        """
        INSERT INTO person_bindings (
            source, external_id, person_entity_id, person_name, updated_at
        ) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(source, external_id) DO UPDATE SET
            person_entity_id = excluded.person_entity_id,
            person_name = excluded.person_name,
            updated_at = excluded.updated_at
        """,
        (source, external_id, person_entity_id, person_name, updated_at),
    )


def _person_directory():
    result = current_app.config["PERSON_WEBHOOK_REQUEST"]({"action": "list_people"})
    people = result.get("people") if isinstance(result, dict) else None
    if not isinstance(people, list):
        raise PersonDirectoryUnavailable(
            "Health Easy integration returned an invalid people list."
        )

    normalized = []
    for person in people:
        if (
            not isinstance(person, dict)
            or not isinstance(person.get("entity_id"), str)
            or not person["entity_id"].startswith("person.")
            or not isinstance(person.get("name"), str)
            or not person["name"]
        ):
            raise PersonDirectoryUnavailable(
                "Health Easy integration returned an invalid person entry."
            )
        normalized_person = {
            "entity_id": person["entity_id"],
            "name": person["name"],
        }
        picture = person.get("picture")
        if (
            isinstance(picture, str)
            and picture.startswith("/")
            and not picture.startswith("//")
            and "\\" not in picture
            and all(character.isprintable() for character in picture)
        ):
            normalized_person["picture"] = picture
        normalized.append(normalized_person)
    return normalized


def _database_connection():
    return current_app.config["PERSON_DATABASE_CONNECTOR"]()


@blueprint.get("/api/persons")
def api_persons():
    try:
        people = _person_directory()
    except PersonDirectoryUnavailable as error:
        LOGGER.info("Could not load Home Assistant people: %s", error)
        return jsonify(error="home_assistant_people_unavailable"), 503
    return jsonify(people=people)


@blueprint.put("/api/persons/<source>/<external_id>")
def api_bind_person(source, external_id):
    if (
        not SOURCE_PATTERN.fullmatch(source)
        or len(source) > 64
        or not external_id
        or len(external_id) > 128
    ):
        return jsonify(error="invalid_person_reference"), 400
    if source == "scale" and not external_id.isdecimal():
        return jsonify(error="invalid_person_reference"), 400
    if source == "scale" and external_id == "0":
        return jsonify(error="guest_user_cannot_be_bound"), 400

    payload = request.get_json(silent=True)
    person_entity_id = (
        payload.get("person_entity_id") if isinstance(payload, dict) else None
    )
    if (
        not isinstance(person_entity_id, str)
        or not PERSON_ENTITY_PATTERN.fullmatch(person_entity_id)
    ):
        return jsonify(error="invalid_person_entity_id"), 400

    try:
        people = _person_directory()
    except PersonDirectoryUnavailable as error:
        LOGGER.info("Could not validate Home Assistant person: %s", error)
        return jsonify(error="home_assistant_people_unavailable"), 503

    person = next(
        (item for item in people if item["entity_id"] == person_entity_id),
        None,
    )
    if person is None:
        return jsonify(error="person_entity_not_found"), 404

    with closing(_database_connection()) as connection:
        with connection:
            save_binding(
                connection,
                source,
                external_id,
                person["entity_id"],
                person["name"],
                datetime.now(timezone.utc).isoformat(),
            )
    return jsonify(
        binding={
            "source": source,
            "external_id": external_id,
            **person,
        }
    )
