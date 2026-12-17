"""HUD control, glossary and passive-node tooltips.

In play mode the guide lets mouse input through to the game, so the guide gets no hover
events. Instead a light timer reads the pointer position while it is over a visible guide
and hit-tests the registered widgets. Glossary text comes from the website lexicon.
The passive map and its allocation list supply the selected node's own effects and notes.
"""

from __future__ import annotations

import logging
import re
import tkinter as tk

from poe2_build_editorial import reference_parts
from poe2_build_art import build_icon, item_art_ref
from poe2_build_items import item_card
from poe2_build_loadout import SLOTS, slot_label
from poe2_build_terms import gem_color, gem_entry, gem_record, gem_spans
from poe2_language import CATALOG, display_label
from poe2_lexicon import NODE_KINDS, catalogue, display_stats, lexicon_prose, public_name
from poe2_lexicon_explain import currencies, currency_names, node_copy, term_summary
from poe2_overlay_lookup import catalogue_entries, faq_entry, make, published_terms
from poe2_r18_features import PALETTE, TERM_CATALOG, term_key, term_labels, term_matches
from poe2_term_cards import gem_card, term_card
from poe2_website_content import LANGUAGES, localized_text

POLL_MS = 120
DELAY_MS = 400
LINK_GRACE_MS = 480  # a link tooltip stays while the pointer moves from the name onto it
MAX_WIDTH = 340
# The website's game card (guide-v15.css, [data-object-layout=game]) inside the item window colours of poe2_item_frame.
GAME_CARD = {"tags": "#a6a095", "label": "#b4ad9e", "value": "#e8e3f0", "description": "#c9b98f", "mod": "#8888ff"}


# Names that are ordinary words more often than game terms in the guide texts. Full names
# ("Trial of the Sekhemas", "Vaal Orb", "Waystone", "Zauberstab") keep their tooltip.
AMBIGUOUS_NAMES = {
    # Sekhemas or Chaos, the Vaal people, world or desert map, speedrun splits
    "*": {"trial", "vaal", "map", "split"},
    # German sentences (also in hybrid mode): wall, curve, a boss's staff, Asala's shield,
    # mirrored floors, a boss's attack chain, shooting a crossbow (not the Fire element)
    "de": {"wand", "bogen", "stab", "schild", "gespiegelt", "kombo", "feuern",
           "selten", "seltene", "seltenem", "seltenen", "seltener", "seltenes"},
}
# Names that are common verbs or phrases in lower case ("block your path", "as well"). German "fallen"
# (an item drops) is the verb; only "Fallen" is the trap alias of the trap tool entry.
CAPITALISED_ONLY = {"block", "hit", "fire", "focus", "rare", "well", "fallen"}
# Proper names and phrases that contain a term but mean something else. Area names are added
# from the campaign catalogue; a longer match wins, so "Temple of Chaos" hides the Chaos tooltip.
BLOCKED_PHRASES = (
    "as well", "world map", "Desert Map", "Forward Command Tents", "Beast Pen", "Hollow Focus",
    "Supporting-Fire", "Ritual of Meditation", "Ritual of Dance", "Dryadic Ritual", "Dryadisches Ritual",
    "Dryadischen Ritual", "das Muster", "flügelähnliches Muster",
    # quest items, not the Poison ailment
    "Molten One's Gift", "Orok-Gift", "das Gift hast", "das Gift nach dem Fund",
    # Act 5 and 6 names, not a Charm, the Knight ascendancy or a Divine Orb
    "Mysteriöse Phiole", "Mysteriösen Phiole", "Blighted Knight", "befallener Ritter", "Divine Sekhema",
    # Varric's battles in Acts 1-4: commander names, an area and a key, not Corrupted, a Claw, a Spear,
    # the Trap tool or a Ritual
    "Verderbten Weiler", "Gefrorene Klaue", "Launische Speer", "Launischen Speer", "Wayward Spear",
    "Fallen Chieftain", "Ritual Key",
    # the piece of armour at the Verisium Anvil, not the Armour defence
    "auf einer Rüstung", "Rüstung bearbeiten", "Anvil auf Armour", "piece of armour", "Anvil on armour",
    # Matiki's well and the short form of the Well of Souls are quest objects, not flask wells
    "Matiki am Brunnen", "Interagiere mit dem Brunnen", "Matiki by the well", "Interact with the well",
    "bis zum Brunnen", "Brunnen für entweihte", "am Brunnen enthüllen",
    # the charges list, "Widerstands-" stands for Endurance Charges
    "Widerstands-, Raserei-",
)
ARTICLES = ("the ", "der ", "die ", "das ")
# Lexicon names are base forms, but sentences inflect them: "die regulären Affixe", "einen entweihten
# Modifikator", "two Desecrated Modifiers". The index adds the regular endings, so a new article needs no
# hand-kept list. German nouns stay capitalised-only, which keeps verbs such as "fallen" plain.
# Umlaut plurals ("Flüche") and irregular forms stay with the aliases in the lexicon and terms.json.
ADJECTIVE_ENDINGS = ("er", "en", "em", "es", "e")
DETERMINERS = {"der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "einer", "eines"}
# Plural titles ("Widerstands-Ladungen") whose singular is regular.
PLURAL_SUFFIXES = ("ungen", "heiten", "keiten", "ionen", "täten", "schaften")
# English words that are nouns only. Other single words are often verbs too ("Supports", "Fires an arrow",
# "Ignites enemies"), so English sentences get only these plurals and those of multi-word names.
ENGLISH_NOUN_SUFFIXES = ("ion", "ity", "ance", "ence", "ness", "ism", "ist", "ix", "ex")


def catalog_term(ident):
    """terms.json entry of a lexicon id; the catalogue writes "desecrated_modifier" where the website has "-"."""
    return TERM_CATALOG.get(ident) or TERM_CATALOG.get(str(ident).replace("-", "_"))


def _noun_endings(word):
    lower = word.lower()
    if lower.endswith("e"):
        return ("n",)
    if lower.endswith(("el", "er")):
        return ("n", "s")
    if lower.endswith("en"):
        return ("s",)
    if lower.endswith(("ung", "heit", "keit", "schaft", "ion", "tät", "ik")):
        return ("en",)
    if lower.endswith("or"):
        return ("en", "s")
    if lower.endswith(("um", "us")):
        return ()
    if lower.endswith(("s", "x", "z", "ß")):
        return ("e", "en", "es")
    if lower.endswith(("a", "i", "o", "u", "y")):
        return ("s",)
    return ("e", "en", "es", "s")


def _is_noun(word):
    last = word.rsplit("-", 1)[-1]
    return len(last) >= 4 and last.isalpha() and last[:1].isupper() and not last.isupper()


def _adjective_stem(word):
    lower = word.lower()
    if lower in DETERMINERS:
        return None
    for ending in ADJECTIVE_ENDINGS:
        stem = word[:-len(ending)]
        if lower.endswith(ending) and len(stem) >= 4 and stem.isalpha():
            return stem
    return None


def german_forms(name, *, genitive=True):
    """Inflected spellings of a German name as (spelling, capitalised_only).
    genitive=False leaves out a bare "-s": for aliases that are proper names ("Kulemaks Einladung")."""
    words = name.split()
    if len(words) == 1:
        if _is_noun(name):
            yield from ((name + ending, True) for ending in _noun_endings(name) if genitive or ending != "s")
            if name.lower().endswith(PLURAL_SUFFIXES):
                yield name[:-2], True
        return
    stem = _adjective_stem(words[0]) if len(words) == 2 else None
    if stem:
        noun = words[1]
        nouns = (noun, *(noun + ending for ending in _noun_endings(noun))) if _is_noun(noun) else (noun,)
        yield from ((f"{stem}{ending} {form}", False) for ending in ADJECTIVE_ENDINGS for form in nouns)


def property_forms(phrases, names):
    """The bare adjective ("ein entweihter Wert") when the entry is also named after the property
    ("Entweihung" beside "Entweihter Modifikator"). Other adjectives ("große", "seltene") stay plain."""
    stems = {stem.lower() for phrase in phrases if len(words := phrase.split()) == 2
             and (stem := _adjective_stem(words[0]))}
    for name in names:
        participle = name[:-3].lower() + "t"
        if " " not in name and name.lower().endswith("ung") and participle in stems:
            yield from ((participle + ending, False) for ending in ("", *ADJECTIVE_ENDINGS))


def english_plural(name, *, nouns_only=True):
    """'Orb of Annulment' -> 'Orbs of Annulment', 'Desecrated Modifier' -> 'Desecrated Modifiers'.
    nouns_only keeps single words that are also verbs plain ("Supports", "Fires")."""
    words = name.split()
    at = words.index("of", 1) - 1 if "of" in words[1:] else len(words) - 1
    word, lower = words[at], words[at].lower()
    if len(word) < 3 or not word.isalpha() or word.isupper():
        return None
    if nouns_only and len(words) == 1 and not lower.endswith(ENGLISH_NOUN_SUFFIXES)             and not (lower.endswith("y") and lower[-2:-1] not in "aeiou"):
        return None
    if lower.endswith(("ss", "us", "x", "z", "ch", "sh")):
        words[at] = word + "es"
    elif lower.endswith("s"):
        return None
    elif lower.endswith("y") and lower[-2:-1] not in "aeiou":
        words[at] = word[:-1] + "ies"
    else:
        words[at] = word + "s"
    return " ".join(words)


def _inflections(entry, term, language, ident):
    """(name, spelling, capitalised_only) for one entry: German forms for German sentences, English plurals
    for English names."""
    titles = entry["title"]
    german = {titles.get("de"), *(term_labels(term, "de") if term else ())} - {None, ""}
    english = {titles.get("en"), *(term_labels(term, "en") if term else ())} - {None, ""}
    aliases = {name for name in (*entry.get("aliases", ()), *((term or {}).get("aliases", ())),
                                 *((term or {}).get("routeAliases", ()))) if public_name(name, ident)}
    if language != "en":
        nouns = german | (aliases - (english - german))
        for name in (*(name for name in nouns if " " not in name), *(name for name in german if " " in name)):
            yield from ((name, *form) for form in german_forms(name, genitive=name in german))
        yield from (("", *form) for form in property_forms(german, nouns))
    if language != "de":
        # Hybrid sentences are German, so an English name there is a noun.
        for name in english | {name for name in aliases - (german - english) if name.isascii()}:
            if term_key(name) not in CAPITALISED_ONLY and (plural := english_plural(name, nouns_only=language == "en")):
                yield name, plural, False


def _area_names():
    for name, entry in CATALOG.get("areas", {}).items():
        yield name
        if isinstance(entry, dict) and entry.get("de"):
            yield entry["de"]


def _bare(name):
    key = term_key(name)
    for article in ARTICLES:
        key = key.removeprefix(article)
    return key


TIER = re.compile(r" (?:I{1,3}|IV|V)$")


ENGLISH_WORDS = frozenset("to of the and or with increased reduced more less damage adds added per your all maximum "
                          "chance gain grants while when on from for at by is are".split())
SEGMENT = re.compile(r"[^·→\n();|]+")


def part_of_name(value, start, end):
    """Mechanic words inside English names or mod lines keep their spelling.

    "Living Lightning", "Wooden Buckler", "Stun Threshold" and "Adds 4 to 7 Cold damage" stay English;
    only a word that stands on its own in German prose becomes the German term.
    """
    before = re.search(r"(\S+) $", value[:start])
    if before and re.fullmatch(r"[A-Z][A-Za-z']+", before[1]):
        return True
    if re.match(r" [A-Z][A-Za-z']+\b", value[end:]):
        return True
    segment = next((m[0] for m in SEGMENT.finditer(value) if m.start() <= start and end <= m.end()), "")
    return bool(ENGLISH_WORDS.intersection(re.findall(r"[a-z]+", segment)))


def _article(entry, language):
    titles = entry["title"]
    title = localized_text(titles, language) if language == "hybrid" else titles.get(language)
    if title and (lexicon_prose(entry.get("tooltipSummary"), language)
                  or lexicon_prose(entry.get("summary"), language)):
        return title, term_summary(entry, language)
    return None


def tooltip_terms(lexicon, language, *, include_ids=False):
    """Tooltip index plus the spellings a name must match exactly.

    index: {term_key(name): (title, summary)} for every name of a website entry with a summary,
    and {term_key(phrase): None} for proper names that must not show a tooltip for a part.
    exact: {term_key(name): {spelling, ...}} for abbreviations (ES, AS) and capitalised-only names.
    """
    index = {}
    titles, catalogue_aliases, published_aliases, forms = [], [], [], []
    exact = {}
    ignored = AMBIGUOUS_NAMES["*"] | (set() if language == "en" else AMBIGUOUS_NAMES["de"])
    for ident, entry in (lexicon or {}).items():
        # Map and boss names (Forge, Port, Spring) are ordinary words; they link only through their own entries.
        if entry.get("section") == "maps":
            continue
        article = _article(entry, language)
        if not article:
            continue
        shown = entry["title"]
        if language == "en" and shown.get("en"):
            # English texts never use German names, so "Gift" or "Leben" stay plain English words.
            shown = {"en": shown["en"]}
        if include_ids:
            article = (*article, ident)
        titles.extend((name, article) for name in shown.values())
        published_aliases.extend((name, article) for name in entry.get("aliases", ()) if public_name(name, ident))
        term = catalog_term(ident)
        if term:
            languages = ("en",) if language == "en" else LANGUAGES
            names = [label for lang in languages for label in term_labels(term, lang)]
            names += [*term.get("aliases", ()), *term.get("routeAliases", ())]
            catalogue_aliases.extend((name, article) for name in names if public_name(name, ident))
        forms.extend((*form, article) for form in _inflections(entry, term, language, ident))
    for name, article in (*titles, *catalogue_aliases, *published_aliases):
        key = term_key(name)
        if key in ignored:
            continue
        index.setdefault(key, article)
        if (len(name) > 1 and name.isupper()) or key in CAPITALISED_ONLY:
            exact.setdefault(key, set()).add(name if name.isupper() else name[:1].upper() + name[1:])
    # Written names win; a generated form only fills a gap and never inflects an ignored word.
    for name, spelling, capitalised, article in forms:
        key, source = term_key(spelling), term_key(name)
        if key in index or key in ignored or source in ignored:
            continue
        index[key] = article
        if capitalised or source in CAPITALISED_ONLY:
            exact[key] = {spelling[:1].upper() + spelling[1:]}
    terms = dict(index)
    phrases = (*map(term_key, BLOCKED_PHRASES), *map(_bare, _area_names())) if terms else ()
    for key in phrases:
        if key not in terms and any(term_matches(key, terms)):
            index[key] = None
    return index, exact


def tooltip_index(lexicon, language):
    return tooltip_terms(lexicon, language)[0]


def tooltip_art_ref(record, *, node_id=None):
    """Resolve exact local art for a catalogue record or editorial title."""
    if node_id:
        node = catalogue()["plannerTree"]["nodes"].get(node_id)
        if node is None:
            # Anointment-only entries stand in no tree position; their record names the picture.
            return record.get("icon") or ""
        icon = node.get("icon", -1)
        if icon < 0 and node.get("frames"):
            icon = node["frames"][0]
        return f"tree/{icon}" if icon >= 0 else ""
    if record.get("currencyId") and "title" in record:
        related = currencies().get(record["currencyId"],{})
        if related.get("imageLocal"):
            return related["imageLocal"]
    name = record.get("name") or record.get("title", {}).get("en", "")
    variant = f"{name} ({record['base']})" if record.get("kind") == "unique" and record.get("base") else ""
    return (record.get("imageLocal") or record.get("icon")
            or currency_names().get(name.casefold(), {}).get("imageLocal")
            or item_art_ref(variant)
            or item_art_ref(name))


def tooltip_spans(text, index, exact):
    """(start, end) of every term in text that gets a tooltip."""
    spans = []
    for start, end, article in term_matches(text, index):
        allowed = exact.get(term_key(text[start:end]))
        if article is not None and (allowed is None or text[start:end] in allowed):
            spans.append((start, end))
    return spans


def term_at(boxes, x, y):
    """Phrase of the term box under canvas coordinates (x, y), or None."""
    for left, top, right, bottom, phrase in boxes:
        if left <= x < right and top <= y < bottom:
            return phrase
    return None


class TermTooltips:
    def __init__(self, app):
        self.app = app
        self.canvases = []
        self.window = None
        self.job = None
        self.pending = None
        self.shown = None
        self.lexicon = None
        self.language = None
        self.index = {}
        self.exact = {}
        self.grace = 0
        self.card_cache = {}

    # Registration from pack_message -----------------------------------------------------

    def register(self, canvas):
        if canvas not in self.canvases:
            self.canvases.append(canvas)

    # Data ----------------------------------------------------------------------------------

    def _entries(self):
        lexicon = self.app.website_lexicon()
        language = self.app.language
        if lexicon is not self.lexicon or language != self.language:
            self.lexicon, self.language = lexicon, language
            self.index, self.exact = tooltip_terms(lexicon, language, include_ids=True)
            self.card_cache.clear()
        return self.index

    def card_for(self, source):
        """The client's game card for a gem or glossary target, as the website shows it; None for other tooltips."""
        if not source or source[0] not in ("gem", "term"):
            return None
        language = self.app.language
        key = (*source, language)
        if key not in self.card_cache:
            kind, ident = source
            if kind == "gem":
                card = gem_card(ident, gem_record(ident), language)
            else:
                row = (self.app.website_lexicon() or {}).get(ident) or {}
                titles = row.get("title", {})
                term = TERM_CATALOG.get(ident, {})
                names = [name for name in (titles.get("en"), titles.get("hybrid"), *term_labels(term, "en")) if name]
                card = term_card(names, row.get("role") or term.get("role"), language)
            self.card_cache[key] = card
        return self.card_cache[key]

    def lookup(self, phrase):
        article = self._entries().get(term_key(phrase))
        return article[:2] if article else None

    def campaign_entry(self, phrase, term_refs):
        """Resolve a matched campaign phrase using the row's authored references first."""
        index = self._entries()
        key = term_key(phrase)
        article = self._article_by_id(term_refs.get(key)) or index.get(key)
        if article:
            title, summary, ident = article
            return title, summary, ident, tooltip_art_ref(self.lexicon[ident])
        return None

    def spans(self, text, term_refs=None):
        return [(start, end) for start, end, _ in self.term_entries(text, term_refs)]

    def term_entries(self, text, term_refs=None, *, prefer_longer_inferred=False):
        """Return matched character ranges with their published glossary records."""
        index = self._entries()
        inferred = tooltip_spans(text, index, self.exact)
        authored = {key: article for key, ident in (term_refs or {}).items() if (article := self._article_by_id(ident))}
        bound = [(start, end, self.lexicon[article[2]]) for start, end, article in term_matches(text, authored)]
        if prefer_longer_inferred:
            bound = [(start, end, entry) for start, end, entry in bound
                     if not any(left <= start and end <= right and (start, end) != (left, right)
                                for left, right in inferred)]
        ordinary = [(start, end, self.lexicon[index[term_key(text[start:end])][2]]) for start, end in inferred
                    if all(end <= left or start >= right for left, right, _ in bound)]
        return sorted(bound + ordinary, key=lambda match: match[0])

    def _article_by_id(self, ident):
        if entry := (self.lexicon or {}).get(ident):
            if article := _article(entry, self.app.language):
                return (*article, ident)
        return None

    def build_markup(self, value, preferred=(), context=()):
        """Render author references and fill unlinked prose from the local catalogues."""
        language = self.app.language
        pieces, explicit, offset = [], [], 0
        for part, ref, _ in reference_parts(value):
            kind, _, ident = ref.partition(":")
            if kind == "gem" and gem_record(ident):
                explicit.append((offset, offset + len(part), ("gem", ident), gem_color(ident)))
            elif kind == "node" and ident in catalogue()["nodes"]:
                explicit.append((offset, offset + len(part), ("node", ident), PALETTE["mod"]))
            elif kind == "item" and context and ident in SLOTS:
                explicit.append((offset, offset + len(part), ("item", (*context, ident)), PALETTE["normal"]))
            pieces.append(part)
            offset += len(part)
        value = "".join(pieces)
        candidates = []
        for start, end in self.spans(value):
            _, _, ident = self.index[term_key(value[start:end])]
            role = TERM_CATALOG.get(ident, {}).get("role")
            candidates.append((start, end, ("term", ident), PALETTE.get(role)))
        for start, end, ident in gem_spans(value, language, preferred):
            candidates.append((start, end, ("gem", ident), gem_color(ident)))

        # Full names beat contained words. At equal length preserve a glossary mechanic,
        # but prefer the catalogue's actual gem over an editorial entry about that gem.
        def priority(span):
            start, end, (kind, ident), _ = span
            mechanic = kind == "term" and TERM_CATALOG.get(ident, {}).get("role") not in ("gem", "support")
            return (end - start, mechanic, kind == "gem")

        spans = list(explicit)
        for candidate in sorted(candidates, key=priority, reverse=True):
            start, end = candidate[:2]
            if all(end <= left or start >= right for left, right, *_ in spans):
                spans.append(candidate)
        spans = sorted(spans)
        return self.german_names(value, spans) if language == "de" else (value, spans)

    def german_name(self, phrase, target):
        """German game name for an English one the author wrote, or None."""
        kind, ident = target
        if kind in ("gem", "node"):
            row = gem_record(ident) if kind == "gem" else catalogue()["nodes"].get(ident)
            english = (row["name"], *row.get("aliases", ())) if row else ()
            german = row.get("de") if row else None
        elif kind == "term":
            entry = (self.lexicon or {}).get(ident) or {}
            titles = entry.get("title", {})
            english = (titles.get("en"), titles.get("hybrid"), *term_labels(TERM_CATALOG.get(ident, {}), "en"))
            german = titles.get("de")
        else:
            return None
        key = term_key(phrase)
        if not german or term_key(german) == key:
            return None
        if any(name and term_key(name) == key for name in english):
            return german
        # "Living Lightning" for the tier the phase equips ("Living Lightning II" -> "Lebendiger Blitz")
        if any(name and term_key(TIER.sub("", name)) == key for name in english):
            return TIER.sub("", german)
        return None

    def german_names(self, value, spans):
        """Show German names in German mode, even where an imported guide wrote the English one."""
        text, moved, shift, cursor = [], [], 0, 0
        for start, end, target, color in spans:
            german = None if target[0] == "term" and part_of_name(value, start, end) else \
                self.german_name(value[start:end], target)
            shown = german or value[start:end]
            text.append(value[cursor:start] + shown)
            moved.append((start + shift, start + shift + len(shown), target, color))
            shift += len(shown) - (end - start)
            cursor = end
        text.append(value[cursor:])
        return "".join(text), moved

    def build_lexicon_entry(self, target):
        kind, ident = target
        language = self.app.language
        if kind == "term":
            row = (self.app.website_lexicon() or {}).get(ident)
            if not row:
                return None
            if item_name := row.get("catalogueItem"):
                item = next((entry for entry in catalogue_entries(language, "items")
                             if entry.target["row"].get("name") == item_name), None)
                if item:
                    return item
            return next(published_terms(language, {ident: row}), None)
        if kind == "gem" and (row := gem_record(ident)):
            facet = "support" if ident in catalogue()["supports"] else "skill"
        elif kind == "node" and (row := catalogue()["nodes"].get(ident)):
            facet = row["type"]
        else:
            return None
        title = (row.get("de") if language == "de" else None) or row["name"]
        return make("lexicon", title, {"group": "nodes", "facet": facet, "ident": ident, "row": row, "positions": None},
                    details=(display_label(NODE_KINDS[facet], language),))

    @property
    def enabled(self):
        return self.app.tooltips_enabled

    # Polling -------------------------------------------------------------------------------

    def start(self):
        if self.job is None:
            self.job = self.app.root.after(POLL_MS, self.poll)

    def stop(self):
        if self.job is not None:
            self.app.root.after_cancel(self.job)
            self.job = None
        self.hide()

    def pointer(self):
        native = self.app.native
        return (native.pointer() if native else None) or self.app.root.winfo_pointerxy()

    def poll(self):
        self.job = None
        try:
            self._poll()
        except tk.TclError:
            self.hide()
        except Exception:
            logging.exception("Tooltip-Abfrage fehlgeschlagen.")
            self.hide()
            return  # stop polling after an unexpected error instead of logging it every 120 ms
        if not self.app.closed:
            self.job = self.app.root.after(POLL_MS, self.poll)

    def _hit(self, x, y):
        guide = self.app.current
        if guide is None:
            return None
        if not (self.app.visible and guide.window.winfo_viewable()):
            return None
        left, top = guide.window.winfo_rootx(), guide.window.winfo_rooty()
        if not (left <= x < left + guide.window.winfo_width() and top <= y < top + guide.window.winfo_height()):
            return None
        for dialog in (guide.lookup_dialog, self.app.welcome, self.app.settings):
            if dialog is not None and dialog.winfo_exists() and dialog.winfo_viewable():
                dx, dy = dialog.winfo_rootx(), dialog.winfo_rooty()
                if dx <= x < dx + dialog.winfo_width() and dy <= y < dy + dialog.winfo_height():
                    return None
        hud_actions = getattr(guide, "hud_hover_actions", None)
        if hud_actions:
            for button, label in hud_actions():
                if button.winfo_viewable():
                    bx, by = x - button.winfo_rootx(), y - button.winfo_rooty()
                    if 0 <= bx < button.winfo_width() and 0 <= by < button.winfo_height():
                        return button, label, (label, ""), None
        if not self.enabled:
            return None
        self.canvases = [canvas for canvas in self.canvases if canvas.winfo_exists()]
        for canvas in self.canvases:
            boxes = getattr(canvas, "term_boxes", ())
            links = getattr(canvas, "link_boxes", ())
            resolver = getattr(canvas, "term_at_point", None)
            lexicon_link = getattr(canvas, "lexicon_at_point", None)
            details = getattr(canvas, "detail_at_point", None)
            if ((not boxes and not links and not resolver and not lexicon_link and not details) or not canvas.winfo_viewable()
                    or canvas.winfo_toplevel() is not guide.window):
                continue
            cx, cy = x - canvas.winfo_rootx(), y - canvas.winfo_rooty()
            if 0 <= cx < canvas.winfo_width() and 0 <= cy < canvas.winfo_height():
                viewport = guide.route_canvas
                if details or str(canvas).startswith(str(viewport) + "."):
                    vx, vy = x - viewport.winfo_rootx(), y - viewport.winfo_rooty()
                    if not (0 <= vx < viewport.winfo_width() and 0 <= vy < viewport.winfo_height()):
                        continue  # a scrolled row can extend behind the header or buttons
                if details:
                    detail = details(cx, cy)
                    if detail:
                        identity, entry = detail
                        return canvas, identity, entry, None
                    continue
                for box_left, box_top, box_right, box_bottom, target in links:
                    if box_left <= cx < box_right and box_top <= cy < box_bottom:
                        anchor = (canvas.winfo_rootx() + box_left, canvas.winfo_rooty() + box_bottom)
                        if not hasattr(canvas, "link_previews"):
                            canvas.link_previews = {}
                        if target not in canvas.link_previews:
                            canvas.link_previews[target] = self.link_entry(guide, target, with_art=True)
                        return canvas, target, canvas.link_previews[target], anchor
                if lexicon_link and (link := lexicon_link(cx, cy)):
                    ident, left, bottom = link
                    self._entries()
                    if article := self._article_by_id(ident):
                        title, summary, _ = article
                        target = ("term", ident)
                        anchor = (canvas.winfo_rootx() + left, canvas.winfo_rooty() + bottom)
                        return canvas, target, (title, summary, target), anchor
                phrase = resolver(cx, cy) if resolver else term_at(boxes, cx, cy)
                if phrase:
                    entry = self.campaign_entry(phrase, getattr(canvas, "term_refs", {}))
                    if entry:
                        title, summary, ident, art = entry
                        # No link, but the glossary entry may carry the client's game card.
                        return canvas, phrase, (title, summary, None, art, ("term", ident)), None
        return None

    def link_entry(self, guide, target, *, with_art=False):
        """Article preview or the destination of a campaign navigation link."""
        english = self.app.language == "en"
        language = self.app.language
        if target[0] == "faq":
            entry = faq_entry(language, target[1])
            if entry:
                return entry.title, "Open FAQ" if english else "FAQ öffnen", target
        if target[0] == "item":
            key, phase, slot = target[1]
            stage = next((s for build in guide.companion.data.get("builds", ()) if build["id"] == key
                          for s in build["stages"] if s["id"] == phase), {})
            label = slot_label(slot, language)
            gear = stage.get("plannerGear", {}).get(slot)
            if gear:
                card = item_card(gear, language, show_targets=True)
                lines = [card.base, *(line for _, entries in card.sections for line in entries)]
                preview = (card.title or label, "\n".join(filter(None, [label, *lines[:4]])), target)
                return (*preview, card.icon) if with_art else preview
            return label, ("Equipment slot in this phase" if english else "Ausrüstungsplatz dieser Phase"), target
        if target[0] == "node":
            row = catalogue()["nodes"][target[1]]
            title = (row.get("de") if language == "de" else None) or row["name"]
            stats = display_stats(row.get("stats", ()), language, german=row.get("statsDe", ()),
                                  hybrid=row.get("statsHybrid", ()))
            summary, _ = node_copy(row, row["type"], target[1], language)
            return title, "\n".join(stats) if stats else summary, target
        if target[0] in ("gem", "term"):
            if target[0] == "gem":
                title, summary = gem_entry(target[1], self.app.language)
            else:
                row = self.app.website_lexicon()[target[1]]
                title = localized_text(row["title"], self.app.language)
                summary = term_summary(row, self.app.language)
            return title, summary, target
        if target[0] == "boss":
            action = "Click to open the boss guide" if english else "Klicken öffnet den Boss-Guide"
        else:
            action = "Click to open the area" if english else "Klicken öffnet das Gebiet"
        return guide.link_title(target), action, target

    def over_window(self, x, y):
        window = self.window
        if window is None or not window.winfo_exists() or not window.winfo_viewable():
            return False
        margin = self.app.current.layout.px(6) if self.app.current else 6
        left, top = window.winfo_rootx() - margin, window.winfo_rooty() - margin
        return (left <= x < left + window.winfo_width() + 2 * margin
                and top <= y < top + window.winfo_height() + 2 * margin)

    def _poll(self):
        if self.app.locked_mouse_passthrough:
            self.pending = None
            self.hide()
            return
        x, y = self.pointer()
        link_shown = self.shown is not None and isinstance(self.shown[1], tuple)
        if link_shown and self.over_window(x, y):
            self.grace = LINK_GRACE_MS  # over the clickable link tooltip
            return
        hit = self._hit(x, y)
        target = (hit[0], hit[1]) if hit else None
        if target is None:
            if link_shown and self.grace > 0:
                self.grace -= POLL_MS  # on the way from the name to the tooltip
                return
            self.pending = None
            self.hide()
            return
        if self.shown == target:
            self.grace = LINK_GRACE_MS
            return
        if self.pending and self.pending[0] == target:
            if self.pending[1] >= DELAY_MS:
                self.show(hit[2], x, y, anchor=hit[3])
                self.shown = target
                self.grace = LINK_GRACE_MS
                self.pending = None
            else:
                self.pending = (target, self.pending[1] + POLL_MS)
        else:
            self.hide()
            self.pending = (target, POLL_MS)

    # Window --------------------------------------------------------------------------------

    def _build(self):
        app = self.app
        window = tk.Toplevel(app.root)
        window.withdraw()
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        frame = tk.Frame(window, padx=app.current.layout.px(10), pady=app.current.layout.px(7))
        frame.pack(fill="both", expand=True)
        window.title_label = tk.Label(frame, anchor="w", justify="left", compound="left")
        window.title_label.pack(anchor="w")
        window.body_label = tk.Label(frame, anchor="w", justify="left")
        window.action_label = tk.Label(frame, anchor="w")
        window.frame = frame
        window.card = None
        window.link_target = None
        for widget in (window, frame, window.title_label, window.body_label, window.action_label):
            widget.bind("<ButtonRelease-1>", lambda event: self.open_link())
        return window

    def open_link(self):
        target = getattr(self.window, "link_target", None)
        guide = self.app.current
        if target and guide is not None:
            self.hide()
            guide.open_link(target)

    def show(self, entry, x, y, anchor=None):
        title, summary = entry[:2]
        target = entry[2] if len(entry) > 2 else None
        link = (target,) if target else ()
        icon_ref = entry[3] if len(entry) > 3 else ""
        app = self.app
        if self.window is None or not self.window.winfo_exists():
            self.window = self._build()
        window = self.window
        if target and not icon_ref:
            kind, ident = target
            if kind == "gem":
                icon_ref = tooltip_art_ref(gem_record(ident) or {})
            elif kind == "node":
                icon_ref = tooltip_art_ref({}, node_id=ident)
            elif kind == "term":
                icon_ref = tooltip_art_ref((app.website_lexicon() or {}).get(ident, {}))
        card = self.card_for(entry[4] if len(entry) > 4 else target)
        if window.card is not None:
            window.card.destroy()
            window.card = None
        if card:
            window.frame.pack_forget()
            self._fill_card(window, card, icon_ref, link)
        else:
            window.frame.pack(fill="both", expand=True)
            self._fill_plain(window, title, summary, icon_ref, link)
        self._place(window, x, y, anchor, link)

    def _fill_plain(self, window, title, summary, icon_ref, link):
        app = self.app
        layout = app.current.layout
        theme = app.theme
        family = app.theme_font()
        window.configure(bg=theme.edge, padx=1, pady=1)
        window.frame.configure(bg=theme.control)
        window.icon = build_icon(window, icon_ref, layout.px(26)) if icon_ref else None
        window.title_label.configure(text=title, bg=theme.control, fg=theme.accent,
                                     image=window.icon or "", padx=layout.px(3) if window.icon else 0,
                                     wraplength=layout.px(MAX_WIDTH - (30 if window.icon else 0)),
                                     font=(app.theme_font(heading=True), 10, "bold"))
        article = bool(link and link[0][0] in ("gem", "term", "node", "item"))
        navigation = bool(link and not article)
        window.body_label.configure(text=summary, bg=theme.control, fg=theme.accent if navigation else theme.text,
                                    font=(family, 10, "underline") if navigation else (family, 10),
                                    wraplength=layout.px(MAX_WIDTH))
        if summary:
            window.body_label.pack(anchor="w", pady=(layout.px(3), 0), after=window.title_label)
        else:
            window.body_label.pack_forget()
        if article:
            action = "Open glossary entry" if app.language == "en" else "Im Lexikon öffnen"
            if link[0][0] == "item":
                action = ("Show gear in build guide" if app.language == "en"
                          else "Ausrüstung im Buildguide anzeigen")
            window.action_label.configure(text=action, bg=theme.control, fg=theme.accent, cursor="hand2",
                                          font=(family, 9, "underline"))
            window.action_label.pack(anchor="w", pady=(layout.px(4), 0))
        else:
            window.action_label.pack_forget()
        window.link_target = link[0] if link else None
        for widget in (window, window.frame, window.title_label, window.body_label):
            widget.configure(cursor="hand2" if link else "")

    def _fill_card(self, window, card, icon_ref, link):
        """The client's game card in the look of the website and the planner's item window: framed header in the gem
        or unique art, centred tags, level and properties, the description and the values under thin gold rules."""
        from poe2_item_frame import CARD, ItemHeader, fontin_installed, game_family, separator

        app = self.app
        px = app.current.layout.px
        width = px(MAX_WIDTH)
        window.configure(bg=CARD["border"], padx=1, pady=1)
        holder = window.card = tk.Frame(window, bg=CARD["window"])
        holder.pack(fill="both", expand=True)
        holder.columnconfigure(0, weight=1)
        family = game_family(holder)
        fontin = fontin_installed(holder)
        theme_family = app.theme_font()

        def face(size, *, style="normal"):
            return (family, -px(size + 5), style) if fontin else (theme_family, size, style)

        title_font = (family, -px(17)) if family else (theme_family, 12, "bold")
        base_font = (family, -px(13)) if family else (theme_family, 9)
        header = ItemHeader(holder, "unique" if card.kind == "unique" else "gem", card.title, card.subtitle, px=px,
                            title_font=title_font, base_font=base_font)
        header.configure(width=width)
        header.grid(row=0, column=0, sticky="ew")
        body = tk.Frame(holder, bg=CARD["window"], padx=px(12), pady=px(5))
        body.grid(row=1, column=0, sticky="ew")
        widgets = [holder, header, body]

        def text(parent, value, color, size=10, style="normal"):
            label = tk.Label(parent, text=value, fg=color, bg=CARD["window"], font=face(size, style=style), bd=0,
                             justify="center", anchor="center", wraplength=width - px(24))
            widgets.append(label)
            return label

        def pair(name, value):
            row = tk.Frame(body, bg=CARD["window"])
            row.pack()
            widgets.append(row)
            text(row, name, GAME_CARD["label"]).pack(side="left")
            text(row, value, GAME_CARD["value"]).pack(side="left", padx=(px(3), 0))

        art_size = px(72) if card.kind == "unique" else px(48)
        icon_ref = icon_ref or (item_art_ref(card.english) if card.kind == "unique" else "")
        window.icon = build_icon(window, icon_ref, art_size) if icon_ref else None
        if window.icon:
            art = tk.Label(body, image=window.icon, bg=CARD["window"], bd=0)
            art.pack(pady=(px(2), px(3)))
            widgets.append(art)
        filled = False
        if card.tags:
            text(body, card.tags, GAME_CARD["tags"]).pack(fill="x")
            filled = True
        if card.tier:
            pair("Stufe:" if app.language != "en" else "Level:", f"1 · T{card.tier}")
            filled = True
        for name, value in card.properties:
            pair(f"{name}:", value)
            filled = True
        if card.description:
            if filled:
                separator(body, px).pack(fill="x", pady=(px(3), px(1)))
            text(body, card.description, GAME_CARD["description"]).pack(fill="x")
            filled = True
        if card.lines:
            if filled:
                separator(body, px).pack(fill="x", pady=(px(3), px(1)))
            for line in card.lines:
                text(body, line, GAME_CARD["mod"]).pack(fill="x")
        if link:
            action = "Open glossary entry" if app.language == "en" else "Im Lexikon öffnen"
            footer = tk.Label(holder, text=action, fg=app.theme.accent, bg=CARD["window"], cursor="hand2",
                              font=(theme_family, 9, "underline"))
            footer.grid(row=2, column=0, pady=(0, px(6)))
            widgets.append(footer)
        window.link_target = link[0] if link else None
        for widget in widgets:
            widget.bind("<ButtonRelease-1>", lambda event: self.open_link())
            if link:
                widget.configure(cursor="hand2")

    def _place(self, window, x, y, anchor, link):
        app = self.app
        layout = app.current.layout
        window.update_idletasks()
        width, height = window.winfo_reqwidth(), window.winfo_reqheight()
        native = app.native
        work = native.work_area(point=(x, y)) if native else None
        left, top, right, bottom = work or (0, 0, window.winfo_screenwidth(), window.winfo_screenheight())
        if anchor:
            # Directly under the name, so the pointer reaches the clickable tooltip without a gap.
            tx, ty = anchor
            if tx + width > right:
                tx = max(left, right - width)
            if ty + height > bottom:
                ty = max(top, anchor[1] - layout.px(22) - height)
        else:
            tx = x + layout.px(16)
            ty = y + layout.px(20)
            if tx + width > right:
                tx = max(left, x - layout.px(16) - width)
            if ty + height > bottom:
                ty = max(top, y - layout.px(12) - height)
        window.geometry(f"+{tx}+{ty}")
        window.deiconify()
        window.lift()
        if native:
            try:
                window.update_idletasks()
                # Only a link tooltip takes clicks, without taking the focus from the game.
                native.set_click_mode(window, not link, no_activate=True)
            except OSError:
                logging.debug("Tooltip ohne Klickdurchlässigkeit.", exc_info=True)

    def hide(self):
        self.shown = None
        if self.window is not None and self.window.winfo_exists():
            self.window.withdraw()
