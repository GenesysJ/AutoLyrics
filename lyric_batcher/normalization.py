"""Track-title cleanup and robust, locale-insensitive fuzzy matching."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from rapidfuzz import fuzz

from lyric_batcher.models import LyricsCandidate, MatchResult, TrackMetadata

_VERSION_LABELS = re.compile(
    r"(?:\bextended(?:\s+(?:mix|version|edit))?|\b12\s*(?:inch|\")|"
    r"\bclub\s+mix|\bradio\s+(?:edit|version)|\bsingle\s+version|"
    r"\balbum\s+version|\bremaster(?:ed)?(?:\s+\d{4})?|"
    r"\b\d{4}\s+remaster(?:ed)?|\bofficial\s+(?:audio|video)|"
    r"\blyrics\s+video|\bhd\b|\bhq\b|"
    r"\bexplicit\s+version|\bclean\s+version)",
    re.IGNORECASE,
)
_FEATURED_ARTIST = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.+$", re.IGNORECASE)
_BRACKETED = re.compile(r"\s*[\[(]([^\])]+)[\])]\s*")
_PUNCTUATION = re.compile(r"[^\w\s]", re.UNICODE)
_WHITESPACE = re.compile(r"\s+")


def _is_version_label(value: str) -> bool:
    return bool(_VERSION_LABELS.search(value))


def clean_title(title: str) -> str:
    """Remove release/edit annotations that usually hurt song search."""
    cleaned = title.strip()
    cleaned = re.sub(
        r"\s*[\[(]\s*(?:feat\.?|ft\.?|featuring)\s+[^)\]]+[)\]]",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = _FEATURED_ARTIST.sub("", cleaned)

    def remove_bracketed(match: re.Match[str]) -> str:
        return " " if _is_version_label(match.group(1)) else match.group(0)

    cleaned = _BRACKETED.sub(remove_bracketed, cleaned)
    # Release labels are often appended with or without a dash separator.
    # Iterate so compound suffixes such as "Extended Mix - Remaster 2021" are removed.
    suffix_pattern = r"\s*(?:[-–—]\s*)?(?:" + _VERSION_LABELS.pattern + r")\s*$"
    previous = None
    while cleaned != previous:
        previous = cleaned
        cleaned = re.sub(suffix_pattern, "", cleaned, flags=re.IGNORECASE)

    cleaned = _WHITESPACE.sub(" ", cleaned)
    cleaned = cleaned.strip(" -–—_")
    return cleaned or title.strip()


def clean_artist(artist: str) -> str:
    """Keep the credited lead artist while dropping common feature annotations."""
    return _WHITESPACE.sub(" ", _FEATURED_ARTIST.sub("", artist).strip())


def normalize_text(value: str) -> str:
    """Fold accents and punctuation into a stable comparison string."""
    folded = unicodedata.normalize("NFKD", value.casefold())
    ascii_text = "".join(char for char in folded if not unicodedata.combining(char))
    ascii_text = ascii_text.replace("&", " and ")
    ascii_text = _PUNCTUATION.sub(" ", ascii_text)
    return _WHITESPACE.sub(" ", ascii_text).strip()


def search_title_variants(title: str) -> list[str]:
    """Return unique query variants, with noisy mix labels removed first."""
    variants = [clean_title(title), title.strip()]
    seen: set[str] = set()
    result: list[str] = []
    for variant in variants:
        key = normalize_text(variant)
        if key and key not in seen:
            seen.add(key)
            result.append(variant)
    return result


def _text_score(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    left_normalized = normalize_text(left)
    right_normalized = normalize_text(right)
    if not left_normalized or not right_normalized:
        return 0.0
    return float(
        max(
            fuzz.ratio(left_normalized, right_normalized),
            fuzz.token_sort_ratio(left_normalized, right_normalized),
            fuzz.token_set_ratio(left_normalized, right_normalized) * 0.97,
        )
    )


def _duration_score(left: float | None, right: float | None) -> float | None:
    if left is None or right is None or left <= 0 or right <= 0:
        return None
    difference = abs(left - right)
    tolerance = max(8.0, left * 0.08)
    return max(0.0, 100.0 - (difference / tolerance) * 100.0)


def score_candidate(track: TrackMetadata, candidate: LyricsCandidate) -> float:
    """Score a possible match from 0 to 100 using weighted metadata similarity."""
    title_score = _text_score(clean_title(track.title), clean_title(candidate.title))
    if not track.title or not candidate.title:
        return 0.0

    components: list[tuple[float, float]] = [(title_score, 0.56)]
    artist_score: float | None = None
    if track.artist and candidate.artist:
        artist_score = _text_score(clean_artist(track.artist), clean_artist(candidate.artist))
        components.append((artist_score, 0.34))
    if track.album and candidate.album:
        components.append((_text_score(track.album, candidate.album), 0.05))
    duration_score = _duration_score(track.duration, candidate.duration)
    if duration_score is not None:
        components.append((duration_score, 0.05))

    weight_total = sum(weight for _, weight in components)
    score = sum(value * weight for value, weight in components) / weight_total

    # A different credited artist is a strong warning, even when titles are identical.
    if artist_score is not None and artist_score < 85.0:
        score = min(score, 86.0)
    # Missing provider artist data is not evidence that the artist matched.
    if track.artist and not candidate.artist:
        score = min(score, 84.0)
    # Without a local artist tag, title-only collisions are common (e.g. "Home", "Stay").
    if not track.artist:
        score = min(score, 84.0)
    return round(score, 2)


def best_match(
    track: TrackMetadata,
    candidates: Iterable[LyricsCandidate],
) -> MatchResult | None:
    """Return the highest-scoring candidate, if any."""
    ranked = (MatchResult(item, score_candidate(track, item)) for item in candidates)
    return max(ranked, key=lambda match: match.score, default=None)
