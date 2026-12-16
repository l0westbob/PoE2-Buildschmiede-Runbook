"""The permanent bonuses of the whole campaign, for the Runbook's list of them."""

from __future__ import annotations

from poe2_language import CATALOG
from poe2_overlay_base import area_clues, campaign_layout_id
from poe2_shared_content import campaign_section_rows

BONUS_HEADING = "Permanenter Bonus"
CAMPAIGN_BONUSES = ("Dauerhafte Boni", "Permanente Boni", "Permanent bonuses")
# The lookup subcategory of the campaign that shows the list.
CAMPAIGN_BONUS_PAGE = "bonuses"


def permanent_bonuses(state, index, language, catalog=CATALOG):
    """The permanent bonuses in campaign order, each once: act, area key and name, its check and its compact text
    (what to do, in a few words). A bonus that two areas share by one check stays with the first of them."""
    layouts = catalog.get("areaLayouts", {})
    seen, bonuses = set(), []
    for act, areas in index.items():
        for area, name in areas.items():
            layout = layouts.get(campaign_layout_id(catalog, name, area_clues(state, name)))
            if not layout or "sections" not in layout:
                continue
            for section, _, rows in campaign_section_rows(layout, "veteran"):
                if section["heading"] != BONUS_HEADING:
                    continue
                for row in rows:
                    check, text = row.get("checkId"), row.get(language) or row.get("hybrid")
                    if not check or not text or check in seen:
                        continue
                    seen.add(check)
                    bonuses.append({"act": act, "area": area, "name": name, "check": check, "text": text})
    return bonuses


def bonus_status(bonus, checked, acts, current_act):
    """"done" once its check is ticked, "missed" while the player is already in a later act, else "open"."""
    if checked.get(bonus["check"]):
        return "done"
    if current_act in acts and bonus["act"] in acts and acts.index(bonus["act"]) < acts.index(current_act):
        return "missed"
    return "open"


def bonus_statuses(bonuses, checked, acts, current_act):
    """The status of each bonus. A run that ticks none of them does not use the ticks for bonuses, so nothing of an
    earlier act counts as missed there."""
    tracking = any(checked.get(bonus["check"]) for bonus in bonuses)
    return [status if tracking or status != "missed" else "open"
            for status in (bonus_status(bonus, checked, acts, current_act) for bonus in bonuses)]
