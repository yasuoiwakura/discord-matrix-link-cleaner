"""Platform-independent YouTube URL cleaning.

The cleaner intentionally uses an allow-list for query parameters.  This keeps
functionally relevant parameters while dropping tracking parameters such as
``si``, ``feature`` and every ``utm_*`` key.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import SplitResult, parse_qsl, urlencode, urlsplit, urlunsplit

# Parameters that change what YouTube plays or where playback starts.
ALLOWED_QUERY_PARAMETERS: frozenset[str] = frozenset(
    {
        "v",  # video id
        "list",  # playlist id
        "index",  # position in a playlist
        "t",  # start position (for example 90 or 1m30s)
        "start",  # start position used by embeds
        "listType",  # playlist type
    }
)

# Exact host allow-list.  No suffix matching is used, so look-alike domains
# such as youtube.com.example.org are never modified.
YOUTUBE_HOSTS: frozenset[str] = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
    }
)
SHORT_HOSTS: frozenset[str] = frozenset({"youtu.be"})

# Supported YouTube content paths.  Unknown paths (for example redirect or
# attribution endpoints) are deliberately left untouched.
_VIDEO_PATH_RE = re.compile(r"^/(?:shorts|embed|live|clip)/[^/]+/?$")
_SIMPLE_PATHS = frozenset({"/watch", "/playlist"})

# A conservative URL matcher for message text.  Quotes, angle brackets and
# backticks are terminators so Discord's <https://...> embed suppression and
# Markdown code spans are handled correctly.
_URL_RE = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)

_MAX_URL_LENGTH = 8192
_MAX_QUERY_FIELDS = 100
_TRAILING_PUNCTUATION = ".,;:!?*~|"


@dataclass(frozen=True, slots=True)
class LinkChange:
    """A single URL that was changed."""

    original: str
    cleaned: str


@dataclass(frozen=True, slots=True)
class CleanResult:
    """Result of cleaning a piece of message text."""

    text: str
    changes: tuple[LinkChange, ...] = ()

    @property
    def changed(self) -> bool:
        return bool(self.changes)

    @property
    def cleaned_urls(self) -> tuple[str, ...]:
        """Unique cleaned URLs in their original order."""

        seen: set[str] = set()
        urls: list[str] = []
        for change in self.changes:
            if change.cleaned not in seen:
                seen.add(change.cleaned)
                urls.append(change.cleaned)
        return tuple(urls)


def clean_url(url: str) -> str:
    """Return a cleaned YouTube URL, or ``url`` unchanged.

    Only http(s) URLs on the exact host allow-list and on known content paths
    are processed.  Malformed URLs never raise; they are returned verbatim.
    """

    if not url or len(url) > _MAX_URL_LENGTH:
        return url
    if any(char.isspace() or ord(char) < 0x20 or ord(char) == 0x7F for char in url):
        return url

    try:
        parts = urlsplit(url)
    except ValueError:
        return url

    if parts.scheme.lower() not in {"http", "https"}:
        return url
    if not _is_supported_url(parts):
        return url

    # Keep already-clean URLs byte-for-byte stable (including unusual but
    # harmless percent-encoding).  This also makes the function idempotent.
    if not parts.query:
        return url

    try:
        pairs = parse_qsl(
            parts.query,
            keep_blank_values=True,
            strict_parsing=False,
            max_num_fields=_MAX_QUERY_FIELDS,
        )
    except (TypeError, ValueError):
        return url

    kept = [(key, value) for key, value in pairs if key in ALLOWED_QUERY_PARAMETERS and value != ""]
    if len(kept) == len(pairs):
        return url

    cleaned_query = urlencode(kept, doseq=True)
    try:
        return urlunsplit((parts.scheme, parts.netloc, parts.path, cleaned_query, parts.fragment))
    except ValueError:  # pragma: no cover - defensive for exotic inputs
        return url


def clean_text(text: str) -> CleanResult:
    """Clean every supported YouTube URL found in ``text``.

    Non-YouTube URLs, surrounding text and trailing punctuation are preserved.
    """

    if not text:
        return CleanResult(text)

    changes: list[LinkChange] = []
    pieces: list[str] = []
    cursor = 0

    for match in _URL_RE.finditer(text):
        raw_url = match.group(0)
        candidate, suffix = _split_trailing_punctuation(raw_url)
        if not candidate:
            continue

        cleaned = clean_url(candidate)
        if cleaned == candidate:
            continue

        pieces.append(text[cursor : match.start()])
        pieces.append(cleaned)
        pieces.append(suffix)
        cursor = match.end()
        changes.append(LinkChange(original=candidate, cleaned=cleaned))

    if not changes:
        return CleanResult(text)

    pieces.append(text[cursor:])
    return CleanResult(text="".join(pieces), changes=tuple(changes))


def _split_trailing_punctuation(url: str) -> tuple[str, str]:
    """Split punctuation that belongs to the surrounding sentence.

    Parentheses, brackets and braces are only removed if they are unbalanced,
    which keeps valid URLs such as ``...?v=(x)`` intact.
    """

    end = len(url)
    while end > 0:
        char = url[end - 1]
        if char in _TRAILING_PUNCTUATION:
            end -= 1
            continue
        if char in ")]}" and _is_unbalanced_closer(url[:end], char):
            end -= 1
            continue
        break
    return url[:end], url[end:]


def _is_unbalanced_closer(text: str, closer: str) -> bool:
    opener = {")": "(", "]": "[", "}": "{"}[closer]
    return text.count(closer) > text.count(opener)


def _is_supported_url(parts: SplitResult) -> bool:
    """Check host, port, path and absence of userinfo."""

    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        return False
    if parts.username is not None or parts.password is not None:
        return False

    try:
        port = parts.port
    except ValueError:
        return False
    if port not in (None, 80, 443):
        return False

    path = parts.path or "/"
    if host in SHORT_HOSTS:
        # A youtu.be URL must contain exactly one non-empty path segment.
        return path.strip("/") != "" and "/" not in path.strip("/")

    if host not in YOUTUBE_HOSTS:
        return False

    normalised_path = path.rstrip("/") if path != "/" else path
    if normalised_path in _SIMPLE_PATHS:
        return True
    return bool(_VIDEO_PATH_RE.match(path))
