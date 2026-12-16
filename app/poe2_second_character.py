"""Second character mode: campaign steps a further character of the same account no longer needs.

PoE2 1.0 has no campaign skip. Every character plays all six acts and earns its own quest rewards, permanent
bonuses, waypoints and ascendancy points, so the guide keeps all of these. What a character does not need again
are unlocks that belong to the account in a league rather than to the character, and choices that apply to the
whole game client. Each group below names such an unlock and the campaign checks that only serve it.

Only unlocks with a source are listed (checked 14.12.2026):
- Hideout: poe2wiki "Hideout" (any of your characters in that league) and "Hostile Takeover".
- Salvage Bench: poe2wiki "Finding the Forge" (only completed once per league).
- Forgemaster's Bench: pathofexile.com forum thread 3755466 (unlocks for all characters in a league; a character
  migrated without "Migrate All" lacked it). No wiki statement yet, hence only the steps that serve the bench.
Not listed for lack of a source: Well of Souls, runeforging (Farrow, Verisium Anvil, The Runeseeker) and Plunder's
Point. Delwyn's The Hunt Begins is once per league too (patch notes 0.3.0), but the campaign has no row for it.

In second character mode these checks count as done in memory only (the saved run keeps the player's real
checks), so Intelligent, the objective bar and the live tracker move past them, and the area lists leave them out.
Only lines with a checkId drop out: lines without one are numbered per section, and removing one would shift the
numbers of the lines after it.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AccountUnlock:
    """An unlock the account keeps for every further character, and the campaign checks that only serve it."""

    ident: str
    label: tuple[str, str]  # German, English
    checks: tuple[str, ...]


ACCOUNT_UNLOCKS = (
    AccountUnlock("game-settings", ("Spieleinstellungen wie WASD", "game settings such as WASD"),
                  ("run:hud-d6421ad3fa3a5f61da6a7202",)),
    AccountUnlock("salvage-bench", ("Verwertungswerkbank", "Salvage Bench"),
                  ("route:a1-smithing-tools",)),
    # The Molten Vault itself stays: a character who enters it still sees the area and its boss.
    AccountUnlock("forgemaster-bench", ("Umschmiedewerkbank", "Forgemaster's Bench"),
                  ("run:a3-drowned-vault", "run:a3-town-reforge")),
    AccountUnlock("hideout", ("Versteck", "hideout"),
                  ("run:a4-ange", "route:a4-shoreline")),
)

SKIPPED_CHECKS = frozenset(check for unlock in ACCOUNT_UNLOCKS for check in unlock.checks)
SECOND_CHARACTER_LABEL = ("Zweitcharaktermodus", "Second character mode")


def with_account_unlocks(checked):
    """The run's checks plus every step the account already unlocked."""
    return {**checked, **dict.fromkeys(SKIPPED_CHECKS, True)}


def for_second_character(lines):
    """Campaign lines without the steps the account already unlocked."""
    return [line for line in lines if line.get("checkId") not in SKIPPED_CHECKS]


def second_character_summary(language):
    """The settings description: what drops out and what every character still does."""
    english = language == "en"
    unlocks = [unlock.label[english] for unlock in ACCOUNT_UNLOCKS]
    listed = ", ".join(unlocks[:-1]) + (" and " if english else " und ") + unlocks[-1] if len(unlocks) > 1 else unlocks[0]
    if english:
        return (f"For a further character in the same league: hides what your account already unlocked there "
                f"({listed}). Quests, waypoints, permanent bonuses and ascendancy stay, every character needs them.")
    return (f"Für einen weiteren Charakter in derselben Liga: blendet aus, was dein Account dort schon freigeschaltet "
            f"hat ({listed}). Quests, Wegpunkte, dauerhafte Boni und Aszendenz bleiben, die braucht jeder Charakter.")
