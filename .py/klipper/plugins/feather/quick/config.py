## Static Quick Actions configuration. Template expressions are not structural.
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license

import json
import logging
import re
from typing import NamedTuple

from .groups import group_sources
from .templates import QuickTemplates


DEFAULT_ACTIONS = "LIGHT\nAIR\nPOWER"
BUILTINS = frozenset(("LIGHT", "AIR", "POWER"))
MAX_LABEL_LENGTH = 24
MAX_ACTIONS = 8
MAX_SHORTCUTS = 5
MAX_DEPTH = 3
MAX_LINES = 128
MAX_ROW = 3
PICKER_PAGE_SIZE = 4
CONTAINERS = ("ROW", "WRAP")
PRINT_SCOPES = ("yes", "no", "always")
BLOCK_FIELDS = {"COMMAND": ("gcode",), "TOGGLE": ("state", "on", "off"), "LABEL": (), "MENU": (),
                "NUMBER": ("gcode",), "PICKER": ("items", "key", "title", "gcode")}
HEADER = re.compile(r'(command|toggle|label|menu|number|picker)\s+"([^"\r\n]+)"\s*(?::\s*(.*))?', re.IGNORECASE)


class QuickEntry(NamedTuple):
    kind: str
    label: str
    command: str = ""
    off_command: str = ""
    state: str = ""
    children: tuple = ()
    on_template: object = None
    off_template: object = None
    state_template: object = None
    during_print: str = "always"
    keep_open: bool = False
    label_template: object = None
    label_fallback: str = ""
    layout: tuple = ()
    condition: object = None
    enabled_if: object = None
    disabled_hint: str = ""
    number: object = None
    picker: object = None


def _command(template):
    if (len(template) > 256 or any(ord(char) < 32 for char in template)
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?: +[^\r\n]+)?", template)):
        raise ValueError("expected one G-code command with a literal name and optional arguments")
    if template.split(None, 1)[0].upper() in ("SHUTDOWN", "REBOOT"):
        raise ValueError("use POWER for shutdown and reboot confirmations")
    return template


def _label(value):
    value = value.strip().upper()
    if not 1 <= len(value) <= MAX_LABEL_LENGTH or not value.isprintable():
        raise ValueError("label must contain 1–24 printable characters")
    return value


def _append(entries, entry, limit):
    if entry in entries:
        raise ValueError("duplicate action")
    if len(entries) >= limit:
        raise ValueError("this menu allows up to %d actions" % limit)
    entries.append(entry)


def _legacy_entry(line, append):
    if not append and line.upper() in BUILTINS:
        kind = line.upper()
        return QuickEntry(kind, "", during_print="no" if kind == "POWER" else "always")
    if append and line.upper() in BUILTINS:
        raise ValueError("built-ins belong in quick_actions, not quick_actions_append")
    label, separator, spec = line.partition("|")
    if not separator:
        raise ValueError("expected LABEL | MACRO or a documented command/toggle/label/menu declaration")
    label, spec = _label(label), spec.strip()
    if append and spec.upper() == "MENU":
        return QuickEntry("MENU", label)
    marker, _, fields = spec.partition("|")
    if append and marker.strip().upper() == "TOGGLE" and "|" in spec:
        fields = [part.strip() for part in fields.split("|")]
        if len(fields) != 4 or not fields[0] or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", fields[1]):
            raise ValueError("use LABEL | TOGGLE | STATUS OBJECT | FIELD | ON MACRO | OFF MACRO")
        obj, field, on, off = fields
        state = "{ printer[%s][%s] }" % (json.dumps(obj), json.dumps(field))
        return QuickEntry("TOGGLE", label, _command(on), _command(off), state, keep_open=True)
    return QuickEntry("MACRO", label, _command(spec))


def _legacy(lines, option, append):
    entries = []
    for number, line in lines:
        try:
            if append and line.startswith(">"):
                if not entries or entries[-1].kind != "MENU":
                    raise ValueError("a > shortcut must follow its MENU entry")
                child = _legacy_entry(line[1:].strip(), append=True)
                parent = entries[-1]
                if child.kind == "MENU":
                    raise ValueError("use menu blocks for nested menus")
                children = list(parent.children)
                _append(children, child, MAX_SHORTCUTS)
                entries[-1] = parent._replace(children=tuple(children))
            else:
                if entries and entries[-1].kind == "MENU" and not entries[-1].children:
                    raise ValueError("add at least one > shortcut after %s | MENU" % entries[-1].label)
                _append(entries, _legacy_entry(line, append), MAX_ACTIONS)
        except ValueError as exc:
            raise ValueError("%s, line %d: %s" % (option, number, exc)) from exc
    if entries and entries[-1].kind == "MENU" and not entries[-1].children:
        raise ValueError("%s: add at least one > shortcut after %s | MENU" % (option, entries[-1].label))
    return entries


def _blocks(lines, templates, option="quick_actions_append"):
    entries = []
    stack = [(0, "MENU", "", {}, entries)]
    for number, line in lines:
        try:
            start, kind, label, fields, children = stack[-1]
            name, separator, value = line.partition(":")
            name, value = name.strip().lower(), value.strip()
            limit = MAX_LINES
            if line.lower() == "end":
                if len(stack) == 1:
                    raise ValueError("unexpected end")
                stack.pop()
                if kind in CONTAINERS:
                    if not children or (kind == "ROW" and len(children) > MAX_ROW):
                        raise ValueError("row needs 1–%d items; wrap needs at least one" % MAX_ROW)
                    # Containers affect presentation only. Touch paths count actual entries.
                    parent = stack[-1][4]
                    parent.extend(e._replace(layout=(kind, option, start)) for e in children)
                    continue
                missing = [field for field in BLOCK_FIELDS[kind] if field not in fields]
                if missing:
                    raise ValueError("%s %s needs %s" % (kind.lower(), label, ", ".join(missing)))
                scope = fields.get("during_print", "always")
                if kind == "TOGGLE":
                    child = _compile(QuickEntry(kind, label, fields["on"], fields["off"], fields["state"],
                                                during_print=scope, keep_open=fields.get("keep_open", True)),
                                     templates, block_syntax=True)
                elif kind == "PICKER":
                    from .picker import Picker
                    child = _compile(QuickEntry(kind, label, fields["gcode"], during_print=scope,
                                                picker=Picker.from_config(fields, templates),
                                                keep_open=fields.get("keep_open", False)),
                                     templates, block_syntax=True)
                elif kind in ("COMMAND", "NUMBER"):
                    numeric = None
                    if kind == "NUMBER":
                        from .number import NumberField
                        numeric = NumberField.from_config(fields, templates)
                    child = _compile(QuickEntry("NUMBER" if numeric else "MACRO", label, fields["gcode"],
                                                during_print=scope, number=numeric,
                                                keep_open=fields.get("keep_open", False)), templates,
                                     block_syntax=True)
                elif kind == "LABEL":
                    if "value" in fields:
                        label += ": " + fields["value"]
                    child = _compile(QuickEntry(kind, label, during_print=scope), templates, block_syntax=True)
                else:
                    if not any(child.kind != "SEPARATOR" for child in children):
                        raise ValueError("menu %s must include an action" % label)
                    child = _compile(QuickEntry(kind, label, children=tuple(children), during_print=scope),
                                     templates, block_syntax=True)
                if "disabled_hint" in fields and "enabled_if" not in fields:
                    raise ValueError("disabled_hint requires enabled_if")
                if "enabled_if" in fields:
                    child = child._replace(enabled_if=templates.state(fields["enabled_if"]),
                                           disabled_hint=fields.get("disabled_hint", ""))
                _append(stack[-1][4], child, limit)
            elif line.upper() == "SEPARATOR":
                if kind != "MENU":
                    raise ValueError("separator belongs between menu items, not inside a row, wrap or control")
                children.append(QuickEntry("SEPARATOR", ""))
            elif line.upper() in CONTAINERS:
                if kind != "MENU":
                    raise ValueError("row/wrap belongs directly in a menu, not inside another block")
                stack.append((number, line.upper(), "", {}, []))
            elif kind not in ("MENU", *CONTAINERS) or (len(stack) > 1 and name in ("during_print", "keep_open")):
                allowed = BLOCK_FIELDS.get(kind, ()) + (("during_print",) if kind not in CONTAINERS else ())
                if kind in ("COMMAND", "TOGGLE", "NUMBER", "PICKER"):
                    allowed += ("keep_open", "enabled_if", "disabled_hint")
                    if kind == "NUMBER":
                        allowed += ("type", "min", "max", "decimals", "initial")
                    elif kind == "PICKER":
                        allowed += ("subtitle", "icon")
                elif kind == "LABEL":
                    allowed += ("value",)
                if not separator or name not in allowed or not value:
                    raise ValueError("%s fields are %s" % (kind.lower(), ", ".join(key + ":" for key in allowed)))
                if name in fields:
                    raise ValueError("duplicate %s field in %s %s" % (name, kind.lower(), label))
                if name == "during_print":
                    value = value.lower()
                    if value not in PRINT_SCOPES:
                        raise ValueError("during_print must be yes, no, or always")
                elif name == "keep_open":
                    value = value.lower()
                    if value not in ("yes", "no"):
                        raise ValueError("keep_open must be yes or no")
                    value = value == "yes"
                elif name == "disabled_hint":
                    value = _label(value)
                elif name in ("gcode", "on", "off"):
                    value = _command(value)
                fields[name] = value
            else:
                header = HEADER.fullmatch(line)
                if header is None:
                    raise ValueError('expected command "LABEL", toggle "LABEL", label "TEXT", menu "LABEL", number "LABEL", picker "LABEL", or end')
                name, new_label, value = header.groups()
                name, new_label = name.upper(), new_label.strip()
                if name == "COMMAND" and value is not None:
                    entry = _compile(QuickEntry("MACRO", new_label, _command(value)), templates, block_syntax=True)
                    _append(children, entry, limit)
                elif name == "LABEL" and value is not None:
                    if not value:
                        raise ValueError("label needs a value")
                    entry = _compile(QuickEntry(name, new_label + ": " + value), templates, block_syntax=True)
                    _append(children, entry, limit)
                elif value is not None:
                    raise ValueError("a %s header has no value; close its block with end" % name.lower())
                elif name == "MENU" and sum(frame[1] == "MENU" for frame in stack) > MAX_DEPTH:
                    raise ValueError("at most %d nested levels of menus are supported" % MAX_DEPTH)
                else:
                    stack.append((number, name, new_label, {}, []))
        except ValueError as exc:
            raise ValueError("%s, line %d: %s" % (option, number, exc)) from exc
    if len(stack) != 1:
        start, kind, label, _, _ = stack[-1]
        raise ValueError("%s, line %d: missing end for %s %s" % (option, start, kind.lower(), label))
    return entries


def _compile(entry, templates, *, block_syntax=False):
    try:
        label = entry.label
        label_template, label_fallback = None, ""
        if block_syntax:
            if not 1 <= len(label) <= 256 or not label.isprintable():
                raise ValueError("label source must contain 1–256 printable characters")
            label_template, fallback = templates.label(label)
            if label_template is None:
                label = _label(label)
            else:
                label_fallback = _label(fallback)
        return entry._replace(
            label=label, label_template=label_template, label_fallback=label_fallback,
            on_template=templates.command(entry.command, numeric=entry.kind == "NUMBER") if entry.command else None,
            off_template=templates.command(entry.off_command) if entry.off_command else None,
            state_template=templates.state(entry.state) if entry.state else None,
            children=entry.children if block_syntax else tuple(_compile(child, templates) for child in entry.children),
        )
    except ValueError as exc:
        raise ValueError("%s: %s" % (entry.label, exc)) from exc


def _lines(value, option):
    lines = [(number, line.strip()) for number, line in enumerate(value.splitlines(), 1) if line.strip()]
    if len(lines) > MAX_LINES:
        raise ValueError("%s supports up to %d nonblank lines" % (option, MAX_LINES))
    return lines


def _primary(value, templates):
    primary = _legacy(_lines(value, "quick_actions"), "quick_actions", append=False)
    if not primary:
        raise ValueError("quick_actions needs at least one action")
    return [_compile(entry, templates) for entry in primary]


def _with_append(primary, extra, templates):
    lines = _lines(extra, "quick_actions_append")
    blocks = lines and (lines[0][1].upper() in (*CONTAINERS, "SEPARATOR") or re.match(r'(?:command|toggle|label|menu|number|picker)\s+"', lines[0][1], re.IGNORECASE))
    if blocks:
        appended = _blocks(lines, templates)
    else:
        appended = [_compile(entry, templates) for entry in _legacy(lines, "quick_actions_append", append=True)]
    entries = primary + appended
    if not blocks and len(entries) > MAX_ACTIONS:
        raise ValueError("quick_actions needs at least one action, with up to %d total including appended entries"
                         % MAX_ACTIONS)
    keys = [(entry.kind, entry.label, entry.command) for entry in entries if entry.kind != "SEPARATOR"]
    if len(set(keys)) != len(keys):
        raise ValueError("quick_actions and quick_actions_append contain a duplicate action")
    return entries


def _group(group, items, condition, templates):
    lines = _lines(items, group)
    if not lines:
        raise ValueError("%s: items must not be empty" % group)
    try:
        when = templates.state(condition) if condition is not None else None
    except ValueError as exc:
        raise ValueError("%s, when: %s" % (group, exc)) from exc
    return [e._replace(condition=when) for e in _blocks(lines, templates, group)]


def parse_actions(value, extra="", macro_env=None, groups=()):
    """Strictly validate a supplied menu, without loading printer configuration."""
    templates = QuickTemplates(macro_env)
    entries = _with_append(_primary(value, templates), extra, templates)
    for group, items, condition in groups:
        entries.extend(_group(group, items, condition, templates))
    return tuple(entries)


def load_actions(config, macro_env=None, manifest=None):
    """An optional menu contribution must never prevent the printer from starting."""
    templates = QuickTemplates(macro_env)
    try:
        use_defaults = config.getboolean("quick_actions_defaults", True)
    except Exception as exc:
        # Consume the invalid optional value so Klipper's unused-option check
        # does not turn a recoverable Quick configuration error into a startup error.
        config.get("quick_actions_defaults", "yes")
        logging.warning("QUICK: [feather_screen] using default quick_actions_defaults: %s", exc)
        use_defaults = True
    fallback = DEFAULT_ACTIONS if use_defaults else None
    try:
        primary = config.get("quick_actions", fallback)
        entries = _primary(primary, templates) if primary is not None else []
    except Exception as exc:
        logging.warning("QUICK: [feather_screen] using fallback quick_actions: %s", exc)
        entries = _primary(fallback, templates) if fallback is not None else []
    try:
        entries = _with_append(entries, config.get("quick_actions_append", ""), templates)
    except Exception as exc:
        logging.warning("QUICK: [feather_screen] skipping quick_actions_append: %s", exc)
    groups = {}
    for source, name, fields in group_sources(config, manifest):
        try:
            if not re.fullmatch(r"feather_quick [A-Za-z0-9_.-]+", name):
                raise ValueError("expected [feather_quick <unique-id>]")
            unknown = fields.keys() - {"items", "when"}
            if unknown:
                raise ValueError("unknown options: %s (expected items and optional when)" % ", ".join(sorted(unknown)))
            if "items" not in fields:
                raise ValueError("missing required option: items")
            if name in groups:
                raise ValueError("duplicate Quick group")
            groups[name] = _group(name, fields["items"], fields.get("when"), templates)
        except Exception as exc:
            logging.warning("QUICK: skipping %s [%s]: %s", source, name, exc)
    for name in sorted(groups):
        entries.extend(groups[name])
    return tuple(entries)


def render_command(source, template, printer_status, **arguments):
    """A template may substitute arguments, never additional command lines."""
    if template is None:
        return source
    rendered = template.render(printer=printer_status, **arguments).strip()
    _command(rendered)
    if rendered.split(None, 1)[0] != source.split(None, 1)[0]:
        raise ValueError("command must keep its literal name")
    return rendered


def render_label(entry, printer_status):
    if entry.label_template is None:
        return entry.label
    try:
        return _label(entry.label_template.render(printer=printer_status))
    except Exception:
        return entry.label_fallback
