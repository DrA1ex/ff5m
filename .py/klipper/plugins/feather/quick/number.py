## Numeric Quick actions use Feather's standard keypad and bounds policy.
## This file may be distributed under the terms of the GNU GPLv3 license

from typing import NamedTuple

from ui.numeric_input import NumericInputSpec

from .templates import numeric_text


def _spec(mode, digits, bounds):
    spec = NumericInputSpec(mode, *bounds, max_length=14, fraction_digits=digits)
    # The decimal key writes 0. or -0., even if the config omitted zero.
    for text in bounds:
        if text is not None:
            spec.parse("0" + text if text.startswith(".") else
                       "-0" + text[1:] if text.startswith("-.") else text)
    return spec


def _bound_text(value):
    # A missing expression is *not* an omitted bound. Never coerce bool or text.
    if type(value) not in (int, float):
        raise ValueError("number bound must resolve to a number")
    if type(value) is float and value.is_integer():
        value = int(value)
    return str(numeric_text(value))


class NumberField(NamedTuple):
    spec: NumericInputSpec
    initial: str
    template: object
    bounds: tuple

    @classmethod
    def from_config(cls, fields, templates):
        kind = fields.get("type", "int").lower()
        if kind not in ("int", "float"):
            raise ValueError("number type must be int or float")
        digits = fields.get("decimals")
        if digits is not None and (kind != "float" or not digits.isascii()
                                   or len(digits) != 1 or not digits.isdigit() or int(digits) > 8):
            raise ValueError("decimals must be 0–8 and requires type: float")
        mode = "integer" if kind == "int" else "decimal"
        literal, dynamic = [], []
        for key in ("min", "max"):
            text = fields.get(key)
            expression = text is not None and text.startswith(templates.env.variable_start_string)
            # state() compiles one typed expression; boolean handling is separate.
            dynamic.append(templates.state(text) if expression else None)
            literal.append(None if expression else text)
        spec = _spec(mode, digits, literal)
        initial = fields.get("initial")
        if initial is None and not any(dynamic):
            initial = (literal[0] if spec.minimum is not None and spec.minimum > 0 else
                       literal[1] if spec.maximum is not None and spec.maximum < 0 else "0")
        template = None
        if initial is not None:
            if len(initial) > 256:
                raise ValueError("number initial may contain up to 256 characters")
            template = templates.command(initial, numeric=True)
            if template is None:
                spec.parse(initial)
        return cls(spec, initial, template, tuple(zip(literal, dynamic)) if any(dynamic) else ())

    def resolve(self, status):
        if not self.bounds:
            return self.spec
        texts = [literal if expr is None else _bound_text(expr(printer=status))
                 for literal, expr in self.bounds]
        return _spec(self.spec.mode, self.spec.fraction_digits, texts)

    def accepts(self, value, status):
        # The keypad already parsed the draft. Recheck its numeric value, not
        # str(float): spelling/precision (e.g. 1e-8) can change on conversion.
        if type(value) not in (int, float):
            return False
        try:
            spec = self.resolve(status)
            return ((spec.minimum is None or value >= spec.minimum)
                    and (spec.maximum is None or value <= spec.maximum))
        except Exception:
            return False

    def start(self, status, spec):
        if self.initial is None:
            value = (spec.minimum if spec.minimum is not None and spec.minimum > 0 else
                     spec.maximum if spec.maximum is not None and spec.maximum < 0 else 0)
            text = _bound_text(value)
        else:
            text = self.template.render(printer=status).strip() if self.template is not None else self.initial
        # parse accepts a locale comma; the keypad edits only a decimal point.
        text = text.replace(",", ".")
        spec.parse(text)
        return text


def edit_number(host, title, spec, initial, path, finish):
    from ui import PAGE_CHROME_CONTRACT, Rect, SCREEN_WIDTH, SCREEN_HEIGHT, bind
    from ui.header import WireAction
    from ff5m_ui.numeric_keypad import create_keypad_popup
    from ff5m_ui.screen import ScreenDialog
    from .page import NumberState
    actions = {token: WireAction("quick.key." + token) for token in
               (*"0123456789", "decimal", "sign", "backspace", "cancel", "confirm")}
    bounds = Rect(*PAGE_CHROME_CONTRACT.content_bounds(getattr(host.renderer, "screen_width", SCREEN_WIDTH),
                                                       getattr(host.renderer, "screen_height", SCREEN_HEIGHT)))
    subtitle = "WHOLE NUMBER" if spec.mode == "integer" else "DECIMAL"
    if spec.minimum is not None or spec.maximum is not None:
        subtitle += "   " + ("MIN %s" % spec.minimum if spec.minimum is not None else "") + (
            "   MAX %s" % spec.maximum if spec.maximum is not None else "")
    page = create_keypad_popup(title, bind(NumberState.DRAFT), actions, bounds, subtitle=subtitle,
                               spec=spec, confirm_label="OK")
    draft = initial
    page.state.update({NumberState.DRAFT: draft})

    def handle(wire):
        nonlocal draft
        token = wire.rsplit(".", 1)[-1]
        if token in ("back", "cancel", "confirm"):
            if token == "confirm" and not spec.is_valid(draft):
                return
            finish(spec.parse(draft) if token == "confirm" else None)
        else:
            changed = spec.apply(draft, token)
            if changed != draft:
                draft = changed
                host._ensure_screen_root().write_layer(host._current_dialog_instance(), {NumberState.DRAFT: draft})
    host._show_dialog(ScreenDialog.NUMERIC_INPUT, content={"page": page, "handle": handle, "quick_path": path})
