## Dynamic Quick picker projections of cached Klipper status, not executable providers.
## This file may be distributed under the terms of the GNU GPLv3 license

import base64
import binascii
from functools import lru_cache
import re
import struct
from typing import NamedTuple


MAX_ROWS = 512
MAX_KEY_LENGTH = 64
MAX_TITLE_LENGTH = 48
MAX_SUBTITLE_LENGTH = 56
MAX_ICON_BYTES = 1024
MAX_ICON_SIDE = 64
_MAX_ICON_BASE64 = ((MAX_ICON_BYTES + 2) // 3) * 4
_KEY_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_KEY = re.compile(r"[A-Za-z0-9_.-]+")
_COLOR = re.compile(r"#[a-fA-F0-9]{6}")


def valid_key(value):
    """IDs must be stable, typed JSON scalars; never bools or arbitrary G-code."""
    return (type(value) is int and abs(value) <= (1 << 53) - 1
            or type(value) is str and 0 < len(value) <= MAX_KEY_LENGTH
            and _KEY.fullmatch(value) is not None)


@lru_cache(maxsize=128)
def _decode_fxi1(encoded):
    # Caller caps the string before hashing/caching. Match the small built-in
    # FXI1 icon profile; do not decompress or hand arbitrary data to Typer.
    try:
        blob = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not 20 <= len(blob) <= MAX_ICON_BYTES:
        return None
    magic, version, compression, colors, bpp, width, height, raw, size = struct.unpack_from(
        "<4sBBBBHHII", blob)
    if (magic != b"FXI1" or version != 1 or compression != 0
            or colors not in (2, 4) or bpp != (1 if colors == 2 else 2)
            or not 0 < width <= MAX_ICON_SIDE or not 0 < height <= MAX_ICON_SIDE
            or raw != (width * height * bpp + 7) // 8
            or size != raw or len(blob) != 20 + colors * 4 + size):
        return None
    return blob


def parse_icon(value):
    if type(value) is str and len(value) == 7 and _COLOR.fullmatch(value):
        return value[1:].upper()
    if type(value) is dict and len(value) == 1:
        encoded = value.get("fxi1_b64")
        if type(encoded) is str and 0 < len(encoded) <= _MAX_ICON_BASE64 and encoded.isascii():
            return _decode_fxi1(encoded)
    # Missing, malformed and unreadable are identical for this optional field.
    return None


def _expression(templates, source, field):
    env = templates.env
    if not (source.startswith(env.variable_start_string)
            and source.endswith(env.variable_end_string)):
        raise ValueError("picker %s must be one { expression }" % field)
    # The existing strict expression compiler checks the AST and uses the
    # read-only sandbox. Its boolean check happens only in read_state(), not
    # when compiling/evaluating the typed expression here.
    try:
        return templates.state(source)
    except ValueError as exc:
        raise ValueError("picker %s: %s" % (field, exc)) from exc


def _text(templates, source):
    if not 1 <= len(source) <= 256 or not source.isprintable():
        raise ValueError("picker caption source must contain 1–256 printable characters")
    return source, templates.command(source)


def _render_text(field, status, item, limit, fallback):
    if field is None:
        return fallback
    literal, template = field
    try:
        value = literal if template is None else template.render(printer=status, item=item)
        # Normalize controls rather than handing them to the screen transport.
        # Bound work on arbitrarily long status strings and preserve the detail.
        value = "".join(c if c.isprintable() else " " for c in value[:256]).strip()
        if len(value) > limit:
            value = value[:limit - 3].rstrip() + "..."
        return value or fallback
    except Exception:
        return fallback


class Picker(NamedTuple):
    items: object
    key: str
    title: tuple
    subtitle: object = None
    icon: object = None

    @classmethod
    def from_config(cls, fields, templates):
        for field in ("items", "key", "title"):
            if field not in fields:
                raise ValueError("picker needs %s" % field)
        key = fields["key"]
        if not (0 < len(key) <= MAX_KEY_LENGTH and _KEY_FIELD.fullmatch(key)):
            raise ValueError("picker key must name one item field")
        return cls(_expression(templates, fields["items"], "items"), key,
                   _text(templates, fields["title"]),
                   _text(templates, fields["subtitle"]) if "subtitle" in fields else None,
                   _expression(templates, fields["icon"], "icon") if "icon" in fields else None)

    def rows(self, status):
        """One snapshot, in provider order; invalid identity makes it unavailable."""
        try:
            rows = self.items(printer=status)
            if type(rows) not in (tuple, list) or len(rows) > MAX_ROWS:
                return None
            result = {}
            key_types = set()
            for item in rows:
                if type(item) is not dict:
                    return None
                key = item.get(self.key)
                if not valid_key(key) or key in result:
                    return None
                result[key] = item
                key_types.add(type(key))
            # Most providers have a single ID type, so the existing index
            # suffices. For mixed IDs the wire also equates 42 with "42".
            if len(key_types) > 1 and len({str(key) for key in result}) != len(result):
                return None
            return result
        except Exception:
            return None

    def display(self, item, status):
        title = _render_text(self.title, status, item, MAX_TITLE_LENGTH, "?")
        subtitle = _render_text(self.subtitle, status, item, MAX_SUBTITLE_LENGTH, "")
        try:
            icon = parse_icon(self.icon(printer=status, item=item)) if self.icon is not None else None
        except Exception:
            icon = None
        return title, subtitle, icon
