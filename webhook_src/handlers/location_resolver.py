"""Сопоставление локации карточки и режима работы с внутренними кодами location_type."""

from typing import Final

LOCATION_REMOTE: Final = "remote"
LOCATION_PLANT_A: Final = "plant_a"
LOCATION_PLANT_B: Final = "plant_b"
LOCATION_OMSK: Final = "omsk"
LOCATION_MOSCOW: Final = "moscow"
LOCATION_OTHER: Final = "other"

_PLANT_A_KEYS = ("примерск завод a", "plant a", "site_a")
_PLANT_B_KEYS = ("примерск завод b", "plant b", "site_b")
_PLANT_C_KEYS = ("примерск завод c", "plant c", "site_c")


def resolve_location_type(location: str, work_mode: str = "") -> str:
    """
    Определить внутренний код локации по полям карточки Kaiten.

    Названия площадок должны совпадать с ключами в services/itsm_client/city.json
    (например, «Примерск Завод A»).
    """
    location_clean = (location or "").strip()
    location_lower = location_clean.lower()
    work_mode_clean = (work_mode or "").strip()

    if work_mode_clean == "Удаленный" or location_clean == "Удаленный":
        return LOCATION_REMOTE

    if any(key in location_lower for key in _PLANT_B_KEYS + _PLANT_C_KEYS):
        return LOCATION_PLANT_B
    if any(key in location_lower for key in _PLANT_A_KEYS):
        return LOCATION_PLANT_A
    if "омск" in location_lower:
        return LOCATION_OMSK
    if (
        "москв" in location_lower
        or "мск" in location_lower
        or "moscow" in location_lower
    ):
        return LOCATION_MOSCOW

    return LOCATION_OTHER
