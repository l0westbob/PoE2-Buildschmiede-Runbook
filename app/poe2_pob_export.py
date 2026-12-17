"""Plans of the Runbook as a Path of Building 2 build: the XML and the export code PoB2 imports.

PoB2 links a passive tree, a skill set and an item set of the same title into one loadout. Each phase of a plan (the
variants of a Mobalytics guide, the stages of a website build) becomes such a loadout, the last one is active."""

from __future__ import annotations

import base64
import re
import zlib
from xml.etree import ElementTree as ET

from poe2_build_interchange import POB_SLOTS
from poe2_game_build import interchange_ids
from poe2_lexicon import catalogue
from poe2_website_content import ContentError

TREE_VERSION = "1_0"
TARGET_VERSION = "0_1"
# PoB2's integer class ids (classInternalId of a tree spec) and the position of each class in its 1.0 tree data,
# which older PoB2 versions read as classId.
CLASS_IDS = {"Witch": 1, "Ranger": 2, "Duelist": 3, "Shadow": 4, "Warrior": 6, "Sorceress": 7, "Huntress": 8,
             "Mercenary": 9, "Monk": 10, "Druid": 11}
CLASS_INDEX = {name: index for index, name in enumerate(CLASS_IDS, 1)}
# The character level each skill gem level asks for (level 1 to 20), shared by almost all skills of PoE2 1.0.
GEM_LEVEL_REQUIREMENTS = (0, 3, 6, 10, 14, 18, 22, 26, 31, 36, 41, 46, 52, 58, 64, 66, 72, 78, 84, 90)
# A phase without an upper level ("Level 51+") is shown at this character level.
OPEN_LEVEL = 90
SLOT_NAMES = {key: name for name, key in POB_SLOTS.items()}
POB_RARITIES = {"normal": "NORMAL", "magic": "MAGIC", "rare": "RARE", "unique": "UNIQUE", "relic": "RELIC"}
LEVEL_RANGE = re.compile(r"(\d{1,3})\s*(?:[–-]\s*(\d{1,3})|(\+))")
LOADOUT_LIMIT = 50


def _text(value, limit=2000):
    """Plain single-line text for an attribute; PoB2 reads braces in set titles as loadout links."""
    return re.sub(r"\s+", " ", str(value or "")).replace("{", "(").replace("}", ")").strip()[:limit]


def _phase_label(phase):
    """Name and level range of a phase, the range only where the name does not already say it ("Level 1-6")."""
    name, levels = (str(phase.get(key) or "").strip() for key in ("name", "range"))
    def plain(value):
        return re.sub(r"\s+", "", value.casefold().replace("–", "-").replace("—", "-"))
    if levels and plain(levels) in plain(name):
        levels = ""
    return " · ".join(part for part in (name, levels) if part)


def _phase_level(phase, fallback):
    """The upper character level of a phase ("Level 15–28" → 28, "Level 51+" → 90)."""
    match = LEVEL_RANGE.search(str(phase.get("range") or ""))
    if match:
        high = OPEN_LEVEL if match[3] else int(match[2])
        return max(1, min(100, max(high, int(match[1]))))
    return fallback


def gem_level(character_level):
    """The highest skill gem level a character of this level can use."""
    return max(1, sum(1 for need in GEM_LEVEL_REQUIREMENTS if need <= character_level))


class _Writer:
    def __init__(self):
        known = catalogue()
        self.skills, self.supports = known["skills"], known["supports"]
        self.geometry = known["plannerTree"]
        self.items = {row["name"]: row for row in known["items"]}
        self.ascendancies = {tuple(pair): internal for internal, pair in interchange_ids()["ascendancies"].items()}
        self.root = ET.Element("PathOfBuilding2")
        self.build = ET.SubElement(self.root, "Build", targetVersion=TARGET_VERSION, mainSocketGroup="1",
                                   characterLevelAutoMode="false")
        self.tree = ET.SubElement(self.root, "Tree")
        self.skill_root = ET.SubElement(self.root, "Skills", defaultGemLevel="normalMaximum", defaultGemQuality="0",
                                        sortGemsByDPS="true", showSupportGemTypes="ALL", showLegacyGems="false")
        self.item_root = ET.SubElement(self.root, "Items")
        self.item_ids = {}
        self.item_sets = []
        self.loadouts = []
        self.notes = []
        self.loose = 0

    # Items --------------------------------------------------------------------------------------------------------
    def item_text(self, gear):
        """PoB2 item text of a slot, or "" when the plan only describes the slot in words."""
        source = str(gear.get("sourceText") or "")
        if re.match(r"\s*(?:Item Class:[^\n]*\n\s*)?Rarity:", source):
            return source.strip()
        unique = gear.get("unique")
        record = self.items.get(unique) if unique else None
        if record and record.get("kind") == "unique":
            base = record.get("base") or gear.get("base") or ""
            implicit = (self.items.get(base, {}).get("item") or {}).get("implicit") or ""
            implicits = [line for line in str(implicit).splitlines() if line.strip()]
            stats = [str(line) for line in record.get("stats", ()) if str(line).strip()]
            count = len(implicits) if stats[:len(implicits)] == implicits else 0
            # The layout of PoB2's own unique list: name, base, implicit count, mods with their roll ranges.
            return "\n".join([record["name"], base, f"Implicits: {count}", *stats])
        base = gear.get("base") or ""
        if base not in self.items:
            return ""
        name = gear.get("unique") or gear.get("sourceName") or base
        mods = [line.strip() for line in source.splitlines()[1:] if line.strip()]
        rarity = POB_RARITIES.get(str(gear.get("rarity") or "").casefold()) or ("RARE" if mods else "NORMAL")
        if rarity == "UNIQUE" and not unique:
            rarity = "RARE"
        head = [f"Rarity: {rarity}"] + ([name, base] if rarity in ("RARE", "UNIQUE", "RELIC") else [base])
        return "\n".join([*head, "Implicits: 0", *mods])

    def item_id(self, gear, place):
        """The id of an item; phases share it in the same slot, two slots never do (two equal rings stay two)."""
        text = self.item_text(gear)
        if not text:
            return 0
        if (text, place) not in self.item_ids:
            self.item_ids[text, place] = len(self.item_ids) + 1
            ET.SubElement(self.item_root, "Item", id=str(self.item_ids[text, place])).text = text
        return self.item_ids[text, place]

    def item_set(self, setup, title, weapon_set):
        # weaponSet since PoB2 0.26, useSecondWeaponSet for the versions before.
        element = ET.Element("ItemSet", id=str(len(self.item_sets) + 1), title=title, weaponSet=str(weapon_set),
                             useSecondWeaponSet="true" if weapon_set == 2 else "false")
        for key, gear in (setup.get("gear") or {}).items():
            name = SLOT_NAMES.get(key)
            if not name or not isinstance(gear, dict):
                continue
            ident = self.item_id(gear, name)
            note = _text(gear.get("goal"), 500)
            if not ident and not note:
                continue
            if not ident:
                self.loose += 1
            ET.SubElement(element, "Slot", name=name, itemId=str(ident), **({"note": note} if note else {}))
        self.item_sets.append(element)

    # Skills -------------------------------------------------------------------------------------------------------
    def gem(self, parent, gem, level, support):
        ident = str(gem.get("id") or "")
        ref = gem.get("overlayRef") if isinstance(gem.get("overlayRef"), dict) else {}
        known = self.supports.get(ident) if support else self.skills.get(ident)
        known = known or self.skills.get(ident) or self.supports.get(ident) or {}
        attrs = {"nameSpec": _text(known.get("name") or ref.get("name") or ident, 200)}
        # PoB2 finds a gem by its granted effect (our id), and else by its name. A game item id it does not know
        # (PoB2 0.26 names Conceal Metadata/Items/Gem/SupportGemConceal) would skip the first, so it only goes out
        # where it is all we have.
        if ident.startswith("Metadata/"):
            attrs["gemId"] = ident
        elif ident:
            attrs["skillId"] = ident
        default = 1 if support else gem_level(level)
        value = gem.get("level")
        attrs.update(level=str(value if isinstance(value, int) and 1 <= value <= 40 else default),
                     quality=str(gem.get("quality") if isinstance(gem.get("quality"), int) else 0),
                     enabled="true", count="1")
        if note := _text(ref.get("note"), 500):
            attrs["note"] = note
        ET.SubElement(parent, "Gem", **attrs)

    def skill_set(self, setup, title, level):
        element = ET.SubElement(self.skill_root, "SkillSet", id=str(len(self.skill_root) + 1), title=title)
        for group in setup.get("gems") or ():
            if not isinstance(group, dict) or not group.get("id"):
                continue
            skill = ET.SubElement(element, "Skill", enabled="true", includeInFullDPS="false", mainActiveSkill="1",
                                  set1="true", set2="true", set3="true",
                                  **({"label": _text(group["label"], 200)} if group.get("label") else {}))
            self.gem(skill, group, level, False)
            for socket in group.get("sockets") or ():
                if isinstance(socket, dict) and socket.get("id"):
                    support = socket.get("kind") != "skill" and socket["id"] not in self.skills
                    self.gem(skill, socket, level, support)

    # Passive tree -------------------------------------------------------------------------------------------------
    def spec(self, setup, title):
        tree = setup.get("tree") or {}
        main = [str(node) for path in ("main", "asc") for node in tree.get(path) or ()]
        weapons = {number: [str(node) for node in tree.get(path) or ()] for number, path in ((1, "I"), (2, "II"))}
        nodes = list(dict.fromkeys([*main, *weapons[1], *weapons[2]]))
        class_name = setup.get("className") or ""
        if class_name not in CLASS_IDS:
            raise ContentError(f"{title or 'Build'}: PoB2 braucht eine der zehn Klassen von PoE2 1.0.")
        ascendancy = setup.get("ascendancy") or ""
        # An ascendancy PoB2 does not know yet loads as none (ascendClassId 0) instead of failing.
        element = ET.SubElement(self.tree, "Spec", title=title, treeVersion=TREE_VERSION,
                                classId=str(CLASS_INDEX[class_name]), ascendClassId="0",
                                classInternalId=str(CLASS_IDS[class_name]),
                                ascendancyInternalId=self.ascendancies.get((class_name, ascendancy), ""),
                                secondaryAscendClassId="0", nodes=",".join(nodes), masteryEffects="")
        for number, chosen in weapons.items():
            if chosen:
                ET.SubElement(element, f"WeaponSet{number}", nodes=",".join(chosen))
        sockets = ET.SubElement(element, "Sockets")
        for node, jewel in (setup.get("treeJewels") or {}).items():
            if isinstance(jewel, dict) and (ident := self.item_id(jewel, f"socket {node}")):
                ET.SubElement(sockets, "Socket", nodeId=str(node), itemId=str(ident))
        options = setup.get("treeOptions") or {}
        if options:
            chosen = {"Strength": [], "Dexterity": [], "Intelligence": []}
            for node, choice in options.items():
                name = next((row["name"] for row in self.geometry["nodes"].get(str(node), {}).get("choices", ())
                             if str(row.get("id")) == str(choice)), None)
                if name in chosen:
                    chosen[name].append(str(node))
            overrides = ET.SubElement(element, "Overrides")
            ET.SubElement(overrides, "AttributeOverride", strNodes=",".join(chosen["Strength"]),
                          dexNodes=",".join(chosen["Dexterity"]), intNodes=",".join(chosen["Intelligence"]))
        notes = {str(node): _text(text, 500) for node, text in (setup.get("treeNotes") or {}).items()
                 if str(node) in nodes and _text(text)}
        if notes:
            holder = ET.SubElement(element, "Notes")
            for node, text in notes.items():
                ET.SubElement(holder, "Note", nodeId=node).text = text
        return bool(nodes)

    # Plans --------------------------------------------------------------------------------------------------------
    def add(self, plan, prefix=""):
        phases = [phase for phase in plan.get("phases") or () if isinstance(phase.get("setup"), dict)]
        level = plan.get("sourceLevel") if isinstance(plan.get("sourceLevel"), int) else OPEN_LEVEL
        weapon_set = 2 if (plan.get("blueprintPlan") or {}).get("weaponSet") == 2 else 1
        rows = [(phase["setup"], _phase_label(phase), _phase_level(phase, level)) for phase in phases] or [
            (plan, "", level)]
        for setup, label, at in rows:
            if len(self.loadouts) >= LOADOUT_LIMIT:
                break
            setup = {**{key: plan.get(key) for key in ("className", "ascendancy", "gear", "gems", "tree")}, **setup}
            title = _text(" · ".join(part for part in (prefix, label) if part) or plan.get("name") or "Build", 120)
            while title in {row[0] for row in self.loadouts}:
                title += " ·"
            tree = self.spec(setup, title)
            self.skill_set(setup, title, at)
            self.item_set(setup, title, weapon_set)
            self.loadouts.append((title, setup, at, tree))
        intro = str(plan.get("guideIntro") or "").strip()
        source = ((plan.get("overlaySources") or {}).get("original") or {}).get("url", "")
        lines = [f"{plan.get('name') or 'Build'}" + (f" · {plan['author']}" if plan.get("author") else "")]
        if source:
            lines.append(source)
        if intro:
            lines.append(intro)
        self.notes.append("\n".join(lines))

    def finish(self):
        if not self.loadouts:
            raise ContentError("Der Build enthält keinen Baum, keine Gemmen und keine Ausrüstung für PoB2.")
        # PoB2 opens the active loadout. That is the last one with a tree: Mobalytics also exports variants without
        # one, and those come last when they name no levels.
        active = next((index for index in range(len(self.loadouts), 0, -1) if self.loadouts[index - 1][3]),
                      len(self.loadouts))
        _, setup, level, _ = self.loadouts[active - 1]
        self.build.set("level", str(level))
        self.build.set("className", setup.get("className") or "None")
        self.build.set("ascendClassName", setup.get("ascendancy") or "None")
        self.tree.set("activeSpec", str(active))
        self.skill_root.set("activeSkillSet", str(active))
        self.item_root.set("activeItemSet", str(active))
        self.item_root.set("weaponSet", self.item_sets[active - 1].get("weaponSet"))
        self.item_root.extend(self.item_sets)
        ET.SubElement(self.root, "Notes").text = (
            "Exportiert mit dem Buildschmiede Runbook · buildschmiede.de\n\n" + "\n\n".join(self.notes))
        body = ET.tostring(self.root, encoding="unicode")
        return ('<?xml version="1.0" encoding="UTF-8"?>\n' + body).encode("utf-8")


def pob_export(plans):
    """One PoB2 build of one or more plans: its XML, the export code PoB2 reads under "Import from code" and what it
    holds. Several plans keep their names in front of the loadout titles."""
    plans = [plans] if isinstance(plans, dict) else list(plans)
    writer = _Writer()
    for plan in plans:
        writer.add(plan, plan.get("name", "") if len(plans) > 1 else "")
    raw = writer.finish()
    active = int(writer.tree.get("activeSpec"))
    return {"xml": raw, "code": base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode("ascii"),
            "loadouts": [row[0] for row in writer.loadouts], "active": writer.loadouts[active - 1][0],
            "withoutTree": [row[0] for row in writer.loadouts if not row[3]], "items": len(writer.item_ids),
            "skills": len(writer.skill_root[active - 1]), "notesOnly": writer.loose}
