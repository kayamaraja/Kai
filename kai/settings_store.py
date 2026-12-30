"""User settings: defaults, validation and SQLite persistence.

Kept separate from the Flask routes in ``app.py`` so the settings schema and
hotkey rules can be changed and tested without touching the HTTP layer.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any

ALLOWED_FONTS = (
    "bahnschrift",
    "segoe",
    "calibri",
    "candara",
    "corbel",
    "franklin",
    "trebuchet",
    "verdana",
    "tahoma",
    "arial",
    "georgia",
    "palatino",
    "consolas",
    "lucida",
)
ALLOWED_THEMES = ("violet", "blue", "teal", "green", "rose", "amber")
ALLOWED_EXAMPLE_RATES = (0.5, 0.75, 1.0)
ALLOWED_CARD_ORDERS = ("random", "forward", "reverse")
ALLOWED_WRITE_ZOOMS = (100, 125, 150, 175, 200, 225, 250, 275, 300)
ALLOWED_WRITE_FULLSCREEN_SIZES = (0, 800, 1000, 1200, 1400, 1600)
# Krita 4 dab brushes ported to the browser engine ("pen" is the original
# pressure-sensitive ink pen).  Retired styles from earlier versions
# ("standard", "watercolor", ...) and unknown values become "pen" on load.
ALLOWED_BRUSH_STYLES = (
    "pen",
    "wet_bristles_rough",
    "wet_bristles",
    "charcoal_pencil_thin",
    "chalk_soft",
    "chalk_grainy",
    "dry_textured_creases",
    "dry_brushing",
    "bristles_5_flat",
    "bristles_4_glaze",
)
DEFAULT_BRUSH_STYLE = "pen"
BRUSH_SIZE_MIN = 20
BRUSH_SIZE_MAX = 400
DEFAULT_BRUSH_SIZE = 100
BRUSH_OPACITY_MIN = 1
BRUSH_OPACITY_MAX = 100
DEFAULT_BRUSH_OPACITY = 100
DEFAULT_BRUSH_COLOR = "#ece9f4"
# Drawing sounds bundled in static/audio/sounds/ (sound.js maps each key to
# its WAV file): one short click played once on pointerdown. Off by default;
# volume is 0..100 %.
DRAW_SOUND_STYLES = ("soft_wood", "menu_click")
DEFAULT_DRAW_SOUND_STYLE = "soft_wood"
DEFAULT_DRAW_SOUND = False
DRAW_SOUND_VOLUME_MIN = 0
DRAW_SOUND_VOLUME_MAX = 100
DEFAULT_DRAW_SOUND_VOLUME = 80
# Fixed palette keys from Kai 1.4.0 are migrated to hex colours on load.
LEGACY_BRUSH_COLORS = {
    "light": "#ece9f4",
    "white": "#ffffff",
    "gold": "#f2c14e",
    "amber": "#f59e42",
    "coral": "#ff7a6b",
    "pink": "#f47bb5",
    "violet": "#a78bfa",
    "sky": "#5cc8ff",
    "mint": "#5fe0c0",
    "green": "#6fd67a",
}
DAILY_LIMIT_MAX = 9999
LEECH_THRESHOLD_MIN = 1
LEECH_THRESHOLD_MAX = 99

# Every training action with its own button has a rebindable keyboard shortcut.
# Values are canonical strings such as "q", "backspace" or "ctrl+z".
HOTKEY_LABELS: tuple[tuple[str, str], ...] = (
    ("hotkey_again", "Снова"),
    ("hotkey_good", "Хорошо"),
    ("hotkey_word", "Прослушать слово"),
    ("hotkey_sentence", "Прослушать предложение"),
    ("hotkey_undo_rating", "Отменить оценку"),
    ("hotkey_hint", "Подсказка Writing"),
    ("hotkey_undo_stroke", "Отменить последний штрих Writing"),
    ("hotkey_clear_strokes", "Очистить все клетки Writing"),
    ("hotkey_replay_strokes", "Повторить порядок черт Writing"),
)
HOTKEY_MODIFIERS = ("ctrl", "alt", "shift")
HOTKEY_NAMED_KEYS = ("backspace", "delete", "insert", "home", "end", "pageup", "pagedown") + tuple(
    f"f{i}" for i in range(1, 13)
)
HOTKEY_FALLBACKS = (
    "t", "s", "g", "f", "k", "l", "y", "u", "i", "o", "p", "b", "v", "c",
    "n", "m", "x", "j", "w", "a", "d", "h", "q", "e", "r", "z",
)
DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "violet",
    "font": "bahnschrift",
    "hotkey_again": "q",
    "hotkey_good": "e",
    "hotkey_word": "r",
    "hotkey_sentence": "t",
    "hotkey_undo_rating": "ctrl+z",
    "hotkey_hint": "h",
    "hotkey_undo_stroke": "z",
    "hotkey_clear_strokes": "delete",
    "hotkey_replay_strokes": "p",
    "card_order": "random",
    "example_rate": 0.75,
    "context_spoiler": False,
    "context_spoiler_pinyin": False,
    "auto_pronounce": False,
    "write_zoom": 100,
    "write_fullscreen_size": 0,
    "brush_style": DEFAULT_BRUSH_STYLE,
    "brush_size": DEFAULT_BRUSH_SIZE,
    "brush_opacity": DEFAULT_BRUSH_OPACITY,
    "brush_color": DEFAULT_BRUSH_COLOR,
    "draw_sound": DEFAULT_DRAW_SOUND,
    "draw_sound_style": DEFAULT_DRAW_SOUND_STYLE,
    "draw_sound_volume": DEFAULT_DRAW_SOUND_VOLUME,
    "auto_update": False,
    "new_limit": 0,
    "review_limit": 0,
    "leech_threshold": 8,
}
SETTING_KEYS = tuple(DEFAULT_SETTINGS)


def canonical_hotkey(value: Any) -> str | None:
    """Return the canonical hotkey string or None if it cannot be bound.

    A hotkey is either one printable non-space character, a named editing key
    (Backspace, Delete, Insert, Home, End, PageUp, PageDown) or one of those
    keys combined with Ctrl, Alt and/or Shift in that canonical order, e.g.
    ``"ctrl+z"`` or ``"shift+backspace"``.
    """
    if not isinstance(value, str):
        return None
    raw = value.strip().lower()
    if not raw:
        return None
    if raw in HOTKEY_NAMED_KEYS:
        return raw
    if len(raw) == 1:
        if raw == "+" or raw.isspace() or ord(raw) < 33:
            return None
        return raw
    if "+" not in raw:
        return None
    parts = [part.strip() for part in raw.split("+")]
    if len(parts) < 2 or any(not part for part in parts):
        return None
    modifiers = parts[:-1]
    key = parts[-1]
    if any(mod not in HOTKEY_MODIFIERS for mod in modifiers):
        return None
    if len(set(modifiers)) != len(modifiers):
        return None
    if key not in HOTKEY_NAMED_KEYS:
        if len(key) != 1 or key == "+" or key.isspace() or ord(key) < 33:
            return None
    ordered = [mod for mod in HOTKEY_MODIFIERS if mod in modifiers]
    return "+".join(ordered + [key])


def parse_hex_color(value: Any) -> str | None:
    """Return a canonical lowercase #rrggbb colour or None."""
    if not isinstance(value, str):
        return None
    raw = value.strip().lower()
    return raw if re.fullmatch(r"#[0-9a-f]{6}", raw) else None


def normalize_brush_style(value: Any) -> str:
    """Return a supported brush style; retired and invalid values become pen."""
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in ALLOWED_BRUSH_STYLES:
            return raw
    return DEFAULT_BRUSH_STYLE


def normalize_draw_sound(value: Any) -> bool:
    """Return the drawing-sound switch; legacy pre-release names reset to default.

    Current values are booleans stored as "True"/"False".  Earlier pre-release
    builds stored a named sound ("off", "chalk", ...) in the same column; those
    rows all migrate to the current default (off).
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in ("true", "1", "yes", "on"):
            return True
        if raw in ("false", "0", "no"):
            return False
    return DEFAULT_DRAW_SOUND


def normalize_draw_sound_style(value: Any) -> str:
    """Return a bundled drawing-sound variant; unknown values become the default."""
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in DRAW_SOUND_STYLES:
            return raw
    return DEFAULT_DRAW_SOUND_STYLE


def parse_stored_int(value: Any, minimum: int, maximum: int, default: int) -> int:
    """Parse an integer setting stored as text in SQLite, with a safe fallback."""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        num = value
    elif isinstance(value, str) and re.fullmatch(r"\s*-?\d+\s*", value):
        num = int(value)
    else:
        return default
    return num if minimum <= num <= maximum else default


def normalize_brush_color(value: Any) -> str | None:
    """Return a canonical #rrggbb colour, migrating 1.4.0 palette keys."""
    if not isinstance(value, str):
        return None
    raw = value.strip().lower()
    if raw in LEGACY_BRUSH_COLORS:
        return LEGACY_BRUSH_COLORS[raw]
    return parse_hex_color(raw)


def parse_int_setting(value: Any, minimum: int, maximum: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < minimum or value > maximum:
        return None
    return value


def validate_hotkey(value: Any, label: str) -> tuple[str | None, str | None]:
    if not isinstance(value, str):
        return None, f"{label}: нужна одна клавиша или сочетание клавиш."
    key = canonical_hotkey(value)
    if key is None:
        return None, f"{label}: назначьте клавишу или сочетание клавиш (например, Q, Backspace или Ctrl+Z)."
    return key, None


def _bool_setting(raw: dict[str, str], key: str) -> bool:
    return str(raw.get(key, DEFAULT_SETTINGS[key])).strip().lower() in ("1", "true", "yes", "on")


def load_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    raw = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM settings")}
    theme = str(raw.get("theme", DEFAULT_SETTINGS["theme"])).strip().lower()
    if theme not in ALLOWED_THEMES:
        theme = DEFAULT_SETTINGS["theme"]
    font = str(raw.get("font", DEFAULT_SETTINGS["font"])).strip().lower()
    if font not in ALLOWED_FONTS:
        font = DEFAULT_SETTINGS["font"]
    card_order = str(raw.get("card_order", DEFAULT_SETTINGS["card_order"])).strip().lower()
    if card_order not in ALLOWED_CARD_ORDERS:
        card_order = DEFAULT_SETTINGS["card_order"]
    try:
        example_rate = float(raw.get("example_rate", DEFAULT_SETTINGS["example_rate"]))
    except (TypeError, ValueError):
        example_rate = DEFAULT_SETTINGS["example_rate"]
    if not any(abs(example_rate - rate) < 1e-6 for rate in ALLOWED_EXAMPLE_RATES):
        example_rate = DEFAULT_SETTINGS["example_rate"]
    context_spoiler = _bool_setting(raw, "context_spoiler")
    context_spoiler_pinyin = _bool_setting(raw, "context_spoiler_pinyin")
    auto_pronounce = _bool_setting(raw, "auto_pronounce")
    try:
        write_zoom = int(raw.get("write_zoom", DEFAULT_SETTINGS["write_zoom"]))
    except (TypeError, ValueError):
        write_zoom = DEFAULT_SETTINGS["write_zoom"]
    if write_zoom not in ALLOWED_WRITE_ZOOMS:
        write_zoom = DEFAULT_SETTINGS["write_zoom"]
    try:
        write_fullscreen_size = int(raw.get("write_fullscreen_size", DEFAULT_SETTINGS["write_fullscreen_size"]))
    except (TypeError, ValueError):
        write_fullscreen_size = DEFAULT_SETTINGS["write_fullscreen_size"]
    if write_fullscreen_size not in ALLOWED_WRITE_FULLSCREEN_SIZES:
        write_fullscreen_size = DEFAULT_SETTINGS["write_fullscreen_size"]
    brush_style = normalize_brush_style(raw.get("brush_style", DEFAULT_SETTINGS["brush_style"]))
    brush_size = parse_stored_int(
        raw.get("brush_size", DEFAULT_SETTINGS["brush_size"]),
        BRUSH_SIZE_MIN,
        BRUSH_SIZE_MAX,
        DEFAULT_SETTINGS["brush_size"],
    )
    brush_opacity = parse_stored_int(
        raw.get("brush_opacity", DEFAULT_SETTINGS["brush_opacity"]),
        BRUSH_OPACITY_MIN,
        BRUSH_OPACITY_MAX,
        DEFAULT_SETTINGS["brush_opacity"],
    )
    brush_color = normalize_brush_color(raw.get("brush_color"))
    if brush_color is None:
        brush_color = DEFAULT_SETTINGS["brush_color"]
    draw_sound = normalize_draw_sound(raw.get("draw_sound", DEFAULT_SETTINGS["draw_sound"]))
    draw_sound_style = normalize_draw_sound_style(
        raw.get("draw_sound_style", DEFAULT_SETTINGS["draw_sound_style"])
    )
    draw_sound_volume = parse_stored_int(
        raw.get("draw_sound_volume", DEFAULT_SETTINGS["draw_sound_volume"]),
        DRAW_SOUND_VOLUME_MIN,
        DRAW_SOUND_VOLUME_MAX,
        DEFAULT_SETTINGS["draw_sound_volume"],
    )
    auto_update = _bool_setting(raw, "auto_update")
    try:
        new_limit = int(raw.get("new_limit", DEFAULT_SETTINGS["new_limit"]))
    except (TypeError, ValueError):
        new_limit = DEFAULT_SETTINGS["new_limit"]
    if not 0 <= new_limit <= DAILY_LIMIT_MAX:
        new_limit = DEFAULT_SETTINGS["new_limit"]
    try:
        review_limit = int(raw.get("review_limit", DEFAULT_SETTINGS["review_limit"]))
    except (TypeError, ValueError):
        review_limit = DEFAULT_SETTINGS["review_limit"]
    if not 0 <= review_limit <= DAILY_LIMIT_MAX:
        review_limit = DEFAULT_SETTINGS["review_limit"]
    try:
        leech_threshold = int(raw.get("leech_threshold", DEFAULT_SETTINGS["leech_threshold"]))
    except (TypeError, ValueError):
        leech_threshold = DEFAULT_SETTINGS["leech_threshold"]
    if not LEECH_THRESHOLD_MIN <= leech_threshold <= LEECH_THRESHOLD_MAX:
        leech_threshold = DEFAULT_SETTINGS["leech_threshold"]
    hotkeys: dict[str, str] = {}
    taken: set[str] = set()
    # New hotkey settings arrived in later versions; older databases and
    # backups have no rows for them (or old bindings may collide with a new
    # default). Fill each missing/invalid slot with its default or a free key.
    for setting_key, _label in HOTKEY_LABELS:
        raw_value = raw.get(setting_key)
        candidate = canonical_hotkey(raw_value) if raw_value is not None else None
        if candidate is None or candidate in taken:
            default = DEFAULT_SETTINGS[setting_key]
            if default not in taken:
                candidate = default
            else:
                candidate = next(
                    (key for key in HOTKEY_FALLBACKS if key not in taken),
                    default,
                )
        hotkeys[setting_key] = candidate
        taken.add(candidate)
    return {
        "theme": theme,
        "font": font,
        "hotkey_again": hotkeys["hotkey_again"],
        "hotkey_good": hotkeys["hotkey_good"],
        "hotkey_word": hotkeys["hotkey_word"],
        "hotkey_sentence": hotkeys["hotkey_sentence"],
        "hotkey_undo_rating": hotkeys["hotkey_undo_rating"],
        "hotkey_hint": hotkeys["hotkey_hint"],
        "hotkey_undo_stroke": hotkeys["hotkey_undo_stroke"],
        "hotkey_clear_strokes": hotkeys["hotkey_clear_strokes"],
        "hotkey_replay_strokes": hotkeys["hotkey_replay_strokes"],
        "card_order": card_order,
        "example_rate": example_rate,
        "context_spoiler": context_spoiler,
        "context_spoiler_pinyin": context_spoiler_pinyin,
        "auto_pronounce": auto_pronounce,
        "write_zoom": write_zoom,
        "write_fullscreen_size": write_fullscreen_size,
        "brush_style": brush_style,
        "brush_size": brush_size,
        "brush_opacity": brush_opacity,
        "brush_color": brush_color,
        "draw_sound": draw_sound,
        "draw_sound_style": draw_sound_style,
        "draw_sound_volume": draw_sound_volume,
        "auto_update": auto_update,
        "new_limit": new_limit,
        "review_limit": review_limit,
        "leech_threshold": leech_threshold,
    }


def save_setting(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )
