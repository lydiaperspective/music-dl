"""Loose-enough song matching between Spotify, YouTube Music and local tags.

Featured-artist notes and remaster labels are ignored. Live, remix, acoustic
and other versions stay distinct.
"""
import re
import unicodedata


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").casefold().replace("\u2019", "'")
    s = re.sub(r"\s*[(\[](?:feat|ft|featuring|with)\b\.?[^)\]]*[)\]]", "", s)
    s = re.sub(r"\s+(?:feat|ft)\.\s.*$", "", s)
    s = re.sub(r"\s*(?:-\s*|[(\[])(?:\d{4}\s+)?(?:digital(?:ly)?\s+)?remaster(?:ed)?(?:\s+(?:version|\d{4}))?[)\]]?\s*$", "", s)
    return " ".join(s.split())


def artist_names(*values):
    """Every name a tag may match: the whole string and each comma separated artist."""
    out = set()
    for value in values:
        if value:
            out.add(norm(value))
            out.update(norm(part) for part in value.split(", "))
    out.discard("")
    return out


def key(artist, title):
    return f"{norm(artist)}\x1f{norm(title)}"
