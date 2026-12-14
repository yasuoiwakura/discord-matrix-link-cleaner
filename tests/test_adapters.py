from __future__ import annotations

from linkcleaner.adapters.matrix_adapter import (
    _build_cleaned_reply,
    _replace_in_formatted_body,
)
from linkcleaner.cleaner.youtube import clean_text


def test_formatted_body_replacement_handles_html_entities() -> None:
    message = "https://youtu.be/ABC?si=X&t=30"
    result = clean_text(message)
    formatted = (
        '<a href="https://youtu.be/ABC?si=X&amp;t=30">https://youtu.be/ABC?si=X&amp;t=30</a>'
    )

    updated = _replace_in_formatted_body(formatted, result.changes)

    assert updated == ('<a href="https://youtu.be/ABC?t=30">https://youtu.be/ABC?t=30</a>')


def test_cleaned_reply_lists_unique_urls() -> None:
    result = clean_text("https://youtu.be/ABC?si=X https://youtu.be/ABC?si=Y")
    text, formatted = _build_cleaned_reply(result)

    assert text == "Cleaned YouTube link:\n- https://youtu.be/ABC"
    assert formatted == "Cleaned YouTube link:<br>- https://youtu.be/ABC"
