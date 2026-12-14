from __future__ import annotations

import pytest

from linkcleaner.cleaner.youtube import clean_text, clean_url


def test_normal_watch_url_removes_tracking_parameters() -> None:
    url = "https://www.youtube.com/watch?v=ABC123&utm_source=discord&si=XYZ987&feature=shared"
    assert clean_url(url) == "https://www.youtube.com/watch?v=ABC123"


def test_short_youtu_be_url() -> None:
    assert clean_url("https://youtu.be/ABC123?si=XYZ987") == "https://youtu.be/ABC123"


def test_si_is_removed() -> None:
    assert (
        clean_url("https://www.youtube.com/watch?v=ABC123&si=tracking")
        == "https://www.youtube.com/watch?v=ABC123"
    )


def test_utm_parameters_are_removed() -> None:
    url = (
        "https://www.youtube.com/watch?v=ABC123"
        "&utm_source=newsletter&utm_medium=email&utm_campaign=launch"
    )
    assert clean_url(url) == "https://www.youtube.com/watch?v=ABC123"


def test_feature_is_removed() -> None:
    assert (
        clean_url("https://www.youtube.com/watch?v=ABC123&feature=share")
        == "https://www.youtube.com/watch?v=ABC123"
    )


def test_playlist_parameters_are_preserved() -> None:
    url = (
        "https://www.youtube.com/watch?v=ABC123&list=PL123&index=2"
        "&listType=playlist&si=tracking&utm_source=discord"
    )
    assert (
        clean_url(url)
        == "https://www.youtube.com/watch?v=ABC123&list=PL123&index=2&listType=playlist"
    )


def test_start_times_are_preserved() -> None:
    url = "https://www.youtube.com/watch?v=ABC123&t=1m30s&start=90&si=tracking"
    assert clean_url(url) == "https://www.youtube.com/watch?v=ABC123&t=1m30s&start=90"


def test_fragment_start_time_is_preserved() -> None:
    assert clean_url("https://youtu.be/ABC123?si=tracking#t=30") == "https://youtu.be/ABC123#t=30"


def test_multiple_youtube_links_in_one_message() -> None:
    text = (
        "Look: https://www.youtube.com/watch?v=AAA&si=one and "
        "https://youtu.be/BBB?si=two. "
        "Not YouTube: https://example.com/watch?v=CCC&si=three"
    )
    result = clean_text(text)

    assert result.changed
    assert result.text == (
        "Look: https://www.youtube.com/watch?v=AAA and https://youtu.be/BBB. "
        "Not YouTube: https://example.com/watch?v=CCC&si=three"
    )
    assert result.cleaned_urls == (
        "https://www.youtube.com/watch?v=AAA",
        "https://youtu.be/BBB",
    )


def test_non_youtube_urls_are_unchanged() -> None:
    text = (
        "https://example.com/watch?v=ABC&si=X "
        "https://notyoutube.com/watch?v=ABC&si=X "
        "https://youtube.com.evil.example/watch?v=ABC&si=X"
    )
    result = clean_text(text)
    assert result.text == text
    assert not result.changed


def test_invalid_urls_are_handled_safely() -> None:
    for value in (
        "not a url",
        "https://",
        "https://[::1/watch?v=ABC&si=X",
        "https://www.youtube.com:bad/watch?v=ABC&si=X",
    ):
        assert clean_url(value) == value

    text = "broken https://[::1/watch?v=ABC&si=X remains"
    result = clean_text(text)
    assert result.text == text
    assert not result.changed


def test_already_cleaned_url_is_not_changed() -> None:
    url = "https://www.youtube.com/watch?v=ABC123&list=PL123&index=2&t=42"
    result = clean_text(f"Watch {url} now")

    assert result.text == f"Watch {url} now"
    assert not result.changed
    assert result.changes == ()


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=ABC123",
        "https://youtu.be/ABC123",
        "https://www.youtube.com/shorts/ABC123",
        "https://www.youtube.com/embed/ABC123?start=10",
        "https://www.youtube.com/live/ABC123",
        "https://www.youtube.com/playlist?list=PL123",
        "https://music.youtube.com/watch?v=ABC123&t=30",
    ],
)
def test_cleaning_is_idempotent(url: str) -> None:
    cleaned = clean_url(url)
    assert clean_url(cleaned) == cleaned


def test_supported_youtube_paths_are_cleaned() -> None:
    assert clean_url("https://www.youtube.com/shorts/ABC?si=X") == (
        "https://www.youtube.com/shorts/ABC"
    )
    assert clean_url("https://www.youtube.com/embed/ABC?start=10&si=X") == (
        "https://www.youtube.com/embed/ABC?start=10"
    )
    assert clean_url("https://www.youtube.com/live/ABC?si=X") == (
        "https://www.youtube.com/live/ABC"
    )
    assert clean_url("https://www.youtube.com/clip/ABC?si=X") == (
        "https://www.youtube.com/clip/ABC"
    )
    assert clean_url("https://www.youtube.com/playlist?list=PL123&si=X") == (
        "https://www.youtube.com/playlist?list=PL123"
    )


def test_unknown_youtube_paths_are_left_alone() -> None:
    url = "https://www.youtube.com/redirect?q=https%3A%2F%2Fexample.com&si=X"
    assert clean_url(url) == url


def test_lookalike_hosts_userinfo_and_odd_ports_are_rejected() -> None:
    for url in (
        "https://youtube.com.evil.example/watch?v=ABC&si=X",
        "https://www.youtube.com@evil.example/watch?v=ABC&si=X",
        "https://www.youtube.com:8443/watch?v=ABC&si=X",
        "https://evil.example/?next=https://www.youtube.com/watch?v=ABC&si=X",
    ):
        assert clean_url(url) == url


def test_surrounding_markdown_and_discord_angle_brackets_are_preserved() -> None:
    assert (
        clean_text("<https://youtu.be/ABC?si=X> and [video](https://youtu.be/DEF?si=Y)").text
        == "<https://youtu.be/ABC> and [video](https://youtu.be/DEF)"
    )


def test_discord_spoiler_markers_are_preserved() -> None:
    assert clean_text("||https://youtu.be/ABC?si=X||").text == "||https://youtu.be/ABC||"


def test_trailing_sentence_punctuation_is_preserved() -> None:
    result = clean_text("Watch (https://youtu.be/ABC?si=X), then continue.")
    assert result.text == "Watch (https://youtu.be/ABC), then continue."


def test_scheme_is_preserved() -> None:
    assert clean_url("http://youtube.com/watch?v=ABC&si=X") == ("http://youtube.com/watch?v=ABC")


def test_empty_allowed_parameters_are_removed() -> None:
    assert clean_url("https://www.youtube.com/watch?v=ABC&list=") == (
        "https://www.youtube.com/watch?v=ABC"
    )
