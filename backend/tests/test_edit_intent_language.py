import pytest

from services.edit_intent_language import parse_interpretation


def test_parse_multilingual_interpretation():
    canonical, localized = parse_interpretation(
        '{"instruction":"Lower the music","interpretation":"సంగీతం కొంచెం తగ్గించమన్నారు."}'
    )
    assert canonical == "Lower the music"
    assert localized.startswith("సంగీతం")


@pytest.mark.parametrize("payload", [
    "not json",
    '{"instruction":"","interpretation":"Unsupported"}',
    '{"instruction":["edit"],"interpretation":"bad"}',
    '{"instruction":"Lower the music"}',
])
def test_reject_invalid_or_unsupported_interpretations(payload):
    with pytest.raises(ValueError):
        parse_interpretation(payload)
