"""Crazy Cap items that are AP locations when `shop_checks` is on.

The Switch reports a bought item as (item type, internal item name), the two
fields the game stores for it. This table maps them to the AP location. Items
that are not here (default outfits, post-game outfits, moons) are not checks.
"""

from __future__ import annotations

_OUTFITS: dict[str, tuple[str | None, str]] = {
    # internal name: (hat location, outfit location)
    "MarioTailCoat": ("Black Top Hat", "Black Tuxedo"),
    "MarioPrimitiveMan": ("Caveman Headwear", "Caveman Outfit"),
    "MarioPoncho": ("Sombrero", "Poncho"),
    "MarioGunman": ("Cowboy Hat", "Cowboy Outfit"),
    "MarioSwimwear": ("Swim Goggles", "Swimwear"),
    "MarioExplorer": ("Explorer Hat", "Explorer Outfit"),
    "MarioScientist": ("Scientist Visor", "Scientist Outfit"),
    "MarioPilot": ("Aviator Cap", "Aviator Outfit"),
    "MarioMaker": ("Builder Helmet", "Builder Outfit"),
    "MarioGolf": ("Golf Cap", "Golf Outfit"),
    "MarioSnowSuit": ("Snow Hood", "Snow Suit"),
    "MarioAloha": ("Resort Hat", "Resort Outfit"),
    "MarioSailor": ("Sailor Hat", "Sailor Suit"),
    "MarioCook": ("Chef Hat", "Chef Suit"),
    "MarioPainter": ("Painter's Cap", "Painter's Outfit"),
    "MarioArmor": ("Samurai Helmet", "Samurai Armor"),
    "MarioHappi": ("Happi Headband", "Happi Outfit"),
    "MarioShopman": ("Employee Cap", "Employee Uniform"),
    "MarioUnderwear": (None, "Boxer Shorts"),
    "MarioNew3DS": ("Fashionable Cap", "Fashionable Outfit"),
    "MarioMechanic": ("Mechanic Cap", "Mechanic Outfit"),
    "MarioSuit": ("Black Fedora", "Black Suit"),
    "MarioPirate": ("Pirate Hat", "Pirate Outfit"),
    "MarioClown": ("Clown Hat", "Clown Suit"),
}

_GIFTS: dict[str, str] = {
    "SouvenirHat1": "Plush Frog",
    "SouvenirHat2": "Bonneton Tower Model",
    "SouvenirFall1": "T-Rex Model",
    "SouvenirFall2": "Triceratops Trophy",
    "SouvenirSand1": "Inverted Pyramid Model",
    "SouvenirSand2": "Jaxi Statue",
    "SouvenirLake1": "Underwater Dome",
    "SouvenirLake2": "Rubber Dorrie",
    "SouvenirForest1": "Flowers from Steam Gardens",
    "SouvenirForest2": "Steam Gardener Watering Can",
    "SouvenirCrash1": "Potted Palm Tree",
    "SouvenirCrash2": "Butterfly Mobile",
    "SouvenirCity1": "Pauline Statue",
    "SouvenirCity2": "New Donk City Hall Model",
    "SouvenirSnow1": "Shiverian Rug",
    "SouvenirSnow2": "Shiverian Nesting Dolls",
    "SouvenirSea1": "Sand Jar",
    "SouvenirSea2": "Glass Tower Model",
    "SouvenirLava1": "Souvenir Forks",
    "SouvenirLava2": "Vegetable Plate",
    "SouvenirSky1": "Paper Lantern",
    "SouvenirSky2": "Jizo Statue",
}

_STICKERS: dict[str, str] = {
    "StickerCap": "Cap", "StickerWaterfall": "Cascade", "StickerSand": "Sand",
    "StickerLake": "Lake", "StickerForest": "Wooded", "StickerClash": "Lost",
    "StickerCity": "Metro", "StickerSnow": "Snow", "StickerSea": "Seaside",
    "StickerLava": "Luncheon", "StickerSky": "Bowser's",
}

# (wire item type, internal name) -> AP location name. The wire types are the
# mod's names for the game's four bought-item lists.
SHOP_ITEM_TO_LOCATION: dict[tuple[str, str], str] = {
    **{("cap", k): f"Shop: {hat}" for k, (hat, _) in _OUTFITS.items() if hat},
    **{("clothes", k): f"Shop: {outfit}" for k, (_, outfit) in _OUTFITS.items()},
    **{("gift", k): f"Shop: {name}" for k, name in _GIFTS.items()},
    **{("sticker", k): f"Shop: {kingdom} Kingdom Sticker" for k, kingdom in _STICKERS.items()},
}
