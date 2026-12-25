## Klipper-style Jinja field templates with status reads only.
## Copyright (C) 2026, Alexander K <https://github.com/drA1ex>
## This file may be distributed under the terms of the GNU GPLv3 license

import math

from jinja2 import StrictUndefined, TemplateError, nodes
from jinja2.sandbox import ImmutableSandboxedEnvironment, SecurityError


class QuickStatus:
    """Borrow cached, JSON-like Klipper status only for this synchronous UI projection."""
    __slots__ = ("_printer", "_eventtime", "_values")

    def __init__(self, printer, eventtime):
        self._printer, self._eventtime, self._values = printer, eventtime, {}

    @staticmethod
    def _provides_status(obj):
        return callable(getattr(obj, "get_status", None))

    def __contains__(self, name):
        return self._provides_status(self._printer.lookup_object(str(name).strip(), None))

    def __getitem__(self, name):
        key = str(name).strip()
        if key not in self._values:
            obj = self._printer.lookup_object(key, None)
            if not self._provides_status(obj):
                raise KeyError(key)
            self._values[key] = obj.get_status(self._eventtime)
        return self._values[key]

    def __iter__(self):
        return (name for name, obj in self._printer.lookup_objects() if self._provides_status(obj))


def release_quick_status(status):
    # Keep lifecycle helpers out of the printer.<provider> namespace.
    if isinstance(status, QuickStatus):
        status._values.clear()


class _ReadOnlyEnvironment(ImmutableSandboxedEnvironment):
    # In particular don't expose GetStatusWrapper.printer or methods of a
    # status object. Jinja's item/attribute fallback still reads dict keys.
    intercepted_binops = frozenset(("*", "**"))

    def getattr(self, obj, attribute):
        # The root is a provider registry, not a Python attribute namespace.
        # Dotted and bracketed provider names must survive changes to our slots.
        if isinstance(obj, QuickStatus):
            return self.getitem(obj, attribute)
        return super().getattr(obj, attribute)

    def is_safe_attribute(self, obj, attr, value):
        return False

    def is_safe_callable(self, obj):
        return False

    def call_binop(self, context, operator, left, right):
        if operator == "**" or not all(isinstance(item, (bool, int, float)) for item in (left, right)):
            raise SecurityError("unbounded operators are not supported in Quick fields")
        return super().call_binop(context, operator, left, right)


def numeric_text(value):
    # Traditional G-code reads the E in 1e-5 as another axis. Keep the
    # input numeric inside Jinja; only change how its final result is printed.
    if not isinstance(value, float):
        return value
    if not math.isfinite(value):
        raise ValueError("number expression must be finite")
    text = str(value)
    if "e" in text:
        from decimal import Decimal
        return format(Decimal(text), "f")
    return text


class QuickTemplates:
    def __init__(self, macro_env):
        self.env = _ReadOnlyEnvironment(
            block_start_string=getattr(macro_env, "block_start_string", "{%"),
            block_end_string=getattr(macro_env, "block_end_string", "%}"),
            variable_start_string=getattr(macro_env, "variable_start_string", "{"),
            variable_end_string=getattr(macro_env, "variable_end_string", "}"),
            undefined=StrictUndefined,
        )
        self.env.globals.clear()
        self.number_env = None

    def _output(self, source):
        parsed = self.env.parse(source)
        if any(not isinstance(node, nodes.Output) for node in parsed.body):
            raise ValueError("use { expression } in fields, not Jinja blocks")
        return parsed

    def _has_expression(self, source):
        return any(delimiter in source for delimiter in (self.env.variable_start_string,
                                                         self.env.comment_start_string,
                                                         self.env.block_start_string))

    def command(self, source, *, numeric=False):
        if not self._has_expression(source):
            return None
        try:
            self._output(source)
            if numeric:
                if self.number_env is None:
                    self.number_env = self.env.overlay(finalize=numeric_text)
                return self.number_env.from_string(source)
            return self.env.from_string(source)
        except TemplateError as exc:
            raise ValueError("invalid command template: %s" % exc) from exc

    def label(self, source):
        if not self._has_expression(source):
            return None, source
        try:
            parsed = self._output(source)
            fallback = "".join(node.data if isinstance(node, nodes.TemplateData) else "?"
                               for output in parsed.body for node in output.nodes)
            return self.env.from_string(parsed), fallback
        except TemplateError as exc:
            raise ValueError("invalid label template: %s" % exc) from exc

    def state(self, source):
        if len(source) > 256:
            raise ValueError("state expression may contain up to 256 characters")
        start, end = self.env.variable_start_string, self.env.variable_end_string
        if source.startswith(start) and source.endswith(end):
            expression = source[len(start):-len(end)].strip()
        elif source in ("0", "1", "true", "false", "True", "False"):
            expression = source
        else:
            raise ValueError("state must be one { expression } or a boolean/0/1 literal")
        try:
            parsed = self._output(start + " " + expression + " " + end)
            if (len(parsed.body) != 1 or len(parsed.body[0].nodes) != 1
                    or isinstance(parsed.body[0].nodes[0], nodes.TemplateData)):
                raise ValueError("state must be one { expression }")
            return self.env.compile_expression(expression, undefined_to_none=False)
        except TemplateError as exc:
            raise ValueError("invalid state template: %s" % exc) from exc


def read_state(template, printer_status):
    try:
        value = template(printer=printer_status)
    except Exception:
        # Missing/malformed telemetry or a failed status provider is unknown.
        # This is an optional UI read on a periodic tick, not a G-code action.
        return None
    return bool(value) if type(value) in (bool, int, float) and value in (0, 1) else None
