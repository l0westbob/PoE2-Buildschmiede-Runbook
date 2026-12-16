"""Game cards of the 1.0 client for skill, support and unique terms, as the website shows them in its tooltips.

app/poe2_term_cards.json.gz comes from the website's cards (tools/import_term_cards.py, written by
tools/export_website_term_cards.py): client name, German name, text, tags, level-1 values, unique base and lines. Keys are
the lower-case English names with single spaces, as on the website (normalize_phrase19); GGG's own names in
announcements point to the client name through "aliases".
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import gzip
import json
import logging
from pathlib import Path
import re

CARDS = Path(__file__).with_name("poe2_term_cards.json.gz")


@dataclass(frozen=True)
class TermCard:
    kind: str  # "skill", "support" or "unique": the header art and name colour
    english: str  # the client's English name, for the item picture
    title: str
    subtitle: str  # the unique's base, or the gem's type
    tags: str
    tier: int
    properties: tuple[tuple[str, str], ...]
    description: str
    lines: tuple[str, ...]


def card_key(name):
    return re.sub(r"\s+", " ", str(name or "")).strip().lower()


@lru_cache(maxsize=1)
def cards():
    try:
        with gzip.open(CARDS, "rt", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        logging.warning("Spielkarten fehlen: %s", CARDS.name)
        data = {}
    gems, uniques = data.get("gems", {}), data.get("uniques", {})
    by_id = {card["id"]: card for card in gems.values() if card.get("id")}
    return gems, uniques, data.get("aliases", {}), by_id


def _record(names, *, groups=("gems", "uniques"), ident=None):
    gems, uniques, aliases, by_id = cards()
    if ident and ident in by_id and "gems" in groups:
        return by_id[ident]
    tables = {"gems": gems, "uniques": uniques}
    for name in names:
        key = card_key(name)
        key = aliases.get(key, key)
        for group in groups:
            if card := tables[group].get(key):
                return card
    return None


def gem_card(ident, record, language):
    """The card of a catalogue skill or support, by game ID first, then by English name."""
    names = (record.get("name"), record.get("family"), *record.get("aliases", ())) if record else ()
    card = _record(names, groups=("gems",), ident=ident)
    return term_card_view(card, language) if card else None


def term_card(names, role, language):
    """The card of a glossary term with these English names. Only gem, support and unique terms carry one, so a
    mechanic named like a skill keeps its own text."""
    groups = {"unique": ("uniques",), "gem": ("gems",), "support": ("gems",)}.get(role)
    card = _record(names, groups=groups) if groups else None
    return term_card_view(card, language) if card else None


def _pick(values, game):
    if isinstance(values, dict):
        return values.get(game) or values.get("en") or ""
    return values or ""


def term_card_view(card, language):
    game = "de" if language == "de" else "en"
    german = language == "de"
    title = (card.get("de") if german else None) or card.get("en", "")
    lines = tuple(line for entry in _pick(card.get("lines"), game) or () for line in str(entry).split("\n") if line)
    if card.get("kind") == "unique":
        base = _pick(card.get("base"), game)
        kind_name = _pick(card.get("type"), game)
        properties = tuple((str(label), str(value)) for label, value in _pick(card.get("properties"), game) or ())
        return TermCard("unique", card.get("en", ""), title, base or kind_name, "", 0, properties, "", lines)
    description = card.get("description") or {}
    text = description.get(language) or (description.get("de") if language == "hybrid" else "") or description.get("en", "")
    tags = ", ".join(_pick(card.get("tags"), game) or ())
    kind = "support" if card.get("kind") == "support" else "skill"
    # Labels of the HUD: German in Deutsch and Hybrid, as the website's label15.
    subtitle = {"support": ("Unterstützung", "Support"), "skill": ("Fertigkeit", "Skill")}[kind][language == "en"]
    return TermCard(kind, card.get("en", ""), title, subtitle, tags, int(card.get("tier") or 0), (), text, lines)
