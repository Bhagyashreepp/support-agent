import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from app.events.models import SupportEvent


def test_shared_event_fixtures() -> None:
    root = Path(__file__).parents[3]
    schema = json.loads((root / "shared/events/schema.json").read_text())
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    fixtures = json.loads((root / "shared/events/fixtures/all-events.json").read_text())
    assert set(fixtures) == set(schema["properties"]["type"]["enum"])
    for event_type, fixture in fixtures.items():
        assert fixture["type"] == event_type
        validator.validate(fixture)
        assert SupportEvent.model_validate(fixture).type == event_type
