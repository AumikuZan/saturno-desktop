"""Lightweight Eww `.yuck` -> GTK4 interpreter for Turing OS desktop widgets.

Parses core Eww S-expressions (`defvar`, `defpoll`, `deflisten`, `defwidget`) and
builds native GTK4 widgets (`box`, `label`, `button`, `image`, `progress`, `scale`,
`overlay`, `eventbox`, `revealer`) directly inside Turing's 24x12 `DesktopWidgetsWindow`
without needing GTK3 or a separate Eww daemon.
"""

from __future__ import annotations

import operator
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk, Pango


# ---------------------------------------------------------------------------
# S-expression Tokenizer & Parser
# ---------------------------------------------------------------------------


@dataclass
class _Keyword:
    name: str


@dataclass
class _Sym:
    name: str


def _tokenize_yuck(src: str) -> list[Any]:
    tokens: list[Any] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch.isspace():
            i += 1
            continue
        if ch == ";":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if ch in "()[]{}":
            tokens.append(ch)
            i += 1
            continue
        if ch in ('"', "'", "`"):
            quote = ch
            i += 1
            buf: list[str] = []
            while i < n and src[i] != quote:
                if src[i] == "\\" and i + 1 < n:
                    nxt = src[i + 1]
                    buf.append({"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'"}.get(nxt, nxt))
                    i += 2
                else:
                    buf.append(src[i])
                    i += 1
            i += 1  # consume closing quote
            tokens.append(("STR", "".join(buf)))
            continue
        start = i
        while i < n and not src[i].isspace() and src[i] not in "()[]{};\"'`":
            i += 1
        word = src[start:i]
        if word.startswith(":") and len(word) > 1:
            tokens.append(_Keyword(word[1:]))
        elif word in ("true", "false"):
            tokens.append(word == "true")
        else:
            try:
                if "." in word:
                    tokens.append(float(word))
                else:
                    tokens.append(int(word))
            except ValueError:
                tokens.append(_Sym(word))
    return tokens


def _parse_tokens(tokens: list[Any]) -> list[Any]:
    pos = 0
    n = len(tokens)

    def _read() -> Any:
        nonlocal pos
        if pos >= n:
            return None
        tok = tokens[pos]
        pos += 1
        if tok == "(":
            lst: list[Any] = []
            while pos < n and tokens[pos] != ")":
                lst.append(_read())
            if pos < n and tokens[pos] == ")":
                pos += 1
            return lst
        if tok == "[":
            lst = []
            while pos < n and tokens[pos] != "]":
                lst.append(_read())
            if pos < n and tokens[pos] == "]":
                pos += 1
            return lst
        if tok == "{":
            # Keep raw expression inside `{ ... }`
            parts: list[str] = []
            depth = 1
            while pos < n and depth > 0:
                t = tokens[pos]
                pos += 1
                if t == "{":
                    depth += 1
                    parts.append("{")
                elif t == "}":
                    depth -= 1
                    if depth > 0:
                        parts.append("}")
                elif isinstance(t, tuple) and t[0] == "STR":
                    parts.append(repr(t[1]))
                elif isinstance(t, _Sym):
                    parts.append(t.name)
                elif isinstance(t, _Keyword):
                    parts.append(f":{t.name}")
                elif isinstance(t, bool):
                    parts.append("true" if t else "false")
                else:
                    parts.append(str(t))
            return ("EXPR", " ".join(parts).strip())
        return tok

    forms: list[Any] = []
    while pos < n:
        forms.append(_read())
    return forms


# ---------------------------------------------------------------------------
# Safe Expression Evaluator (no Python eval!)
# ---------------------------------------------------------------------------

_INTERP_RE = re.compile(r"\$\{([^}]+)\}")
_DURATION_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(ms|s|m|h)?\s*$", re.IGNORECASE)


def parse_eww_duration(raw: Any, default_sec: float = 5.0) -> float:
    if isinstance(raw, (int, float)):
        return max(0.5, float(raw))
    if isinstance(raw, tuple) and raw[0] == "STR":
        raw = raw[1]
    m = _DURATION_RE.match(str(raw or ""))
    if not m:
        return default_sec
    val = float(m.group(1))
    unit = (m.group(2) or "s").lower()
    mult = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}.get(unit, 1.0)
    return max(0.5, val * mult)


def _eval_simple_expr(expr: str, env: dict[str, Any]) -> Any:
    s = expr.strip()
    if not s:
        return ""
    if s in env:
        return env[s]
    if s in ("true", "True"):
        return True
    if s in ("false", "False"):
        return False
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    try:
        return float(s) if "." in s else int(s)
    except ValueError:
        pass

    # Ternary: cond ? a : b (top-level only)
    depth = 0
    q_idx = -1
    for idx, ch in enumerate(s):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "?" and depth == 0:
            q_idx = idx
            break
    if q_idx != -1:
        depth = 0
        c_idx = -1
        for idx in range(q_idx + 1, len(s)):
            ch = s[idx]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == ":" and depth == 0:
                c_idx = idx
                break
        if c_idx != -1:
            cond = _eval_simple_expr(s[:q_idx], env)
            return _eval_simple_expr(s[q_idx + 1 : c_idx] if cond else s[c_idx + 1 :], env)

    # Outer parens
    if s.startswith("(") and s.endswith(")"):
        return _eval_simple_expr(s[1:-1], env)

    # Logical & comparison operators
    for op_str, fn in (
        ("||", lambda a, b: bool(a) or bool(b)),
        ("&&", lambda a, b: bool(a) and bool(b)),
        ("==", operator.eq),
        ("!=", operator.ne),
        ("<=", lambda a, b: _to_num(a) <= _to_num(b)),
        (">=", lambda a, b: _to_num(a) >= _to_num(b)),
        ("<", lambda a, b: _to_num(a) < _to_num(b)),
        (">", lambda a, b: _to_num(a) > _to_num(b)),
    ):
        pos = s.find(op_str)
        if pos > 0:
            lhs = _eval_simple_expr(s[:pos], env)
            rhs = _eval_simple_expr(s[pos + len(op_str) :], env)
            try:
                return fn(lhs, rhs)
            except Exception:
                return False

    if s.startswith("!"):
        return not bool(_eval_simple_expr(s[1:], env))

    # Simple binary math (+, -, *, /)
    for op_str, fn in (
        ("+", lambda a, b: _to_num(a) + _to_num(b)),
        ("-", lambda a, b: _to_num(a) - _to_num(b)),
        ("*", lambda a, b: _to_num(a) * _to_num(b)),
        ("/", lambda a, b: _to_num(a) / _to_num(b) if _to_num(b) != 0 else 0.0),
    ):
        pos = s.rfind(op_str)
        if pos > 0:
            lhs = _eval_simple_expr(s[:pos], env)
            rhs = _eval_simple_expr(s[pos + 1 :], env)
            try:
                return fn(lhs, rhs)
            except Exception:
                return s

    # Common Eww helper: round(x, n)
    rm = re.match(r"^round\(([^,]+),\s*(\d+)\)$", s)
    if rm:
        return round(_to_num(_eval_simple_expr(rm.group(1), env)), int(rm.group(2)))

    return s


def _to_num(v: Any) -> float:
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip().rstrip("%"))
    except ValueError:
        return 0.0


def _eval_value(node: Any, env: dict[str, Any]) -> Any:
    if isinstance(node, tuple):
        kind, val = node
        if kind == "STR":
            return _INTERP_RE.sub(lambda m: str(_eval_simple_expr(m.group(1), env)), val)
        if kind == "EXPR":
            return _eval_simple_expr(val, env)
    if isinstance(node, _Sym):
        if node.name in env:
            return env[node.name]
        return node.name
    return node


def _split_props_and_children(args: list[Any]) -> tuple[dict[str, Any], list[Any]]:
    props: dict[str, Any] = {}
    children: list[Any] = []
    i = 0
    while i < len(args):
        item = args[i]
        if isinstance(item, _Keyword) and i + 1 < len(args):
            props[item.name] = args[i + 1]
            i += 2
        else:
            children.append(item)
            i += 1
    return props, children


# ---------------------------------------------------------------------------
# Parsed Yuck Program
# ---------------------------------------------------------------------------


@dataclass
class YuckProgram:
    vars: dict[str, Any] = field(default_factory=dict)
    polls: dict[str, dict[str, Any]] = field(default_factory=dict)
    listens: dict[str, dict[str, Any]] = field(default_factory=dict)
    widgets: dict[str, tuple[list[str], Any]] = field(default_factory=dict)
    entry_widget: str | None = None


def parse_yuck_file(path: Path) -> YuckProgram:
    src = path.read_text(encoding="utf-8", errors="ignore")
    forms = _parse_tokens(_tokenize_yuck(src))
    prog = YuckProgram()
    for form in forms:
        if not isinstance(form, list) or not form or not isinstance(form[0], _Sym):
            continue
        head = form[0].name
        rest = form[1:]
        if head == "defvar" and len(rest) >= 2 and isinstance(rest[0], _Sym):
            v = rest[1]
            prog.vars[rest[0].name] = v[1] if isinstance(v, tuple) and v[0] == "STR" else v
        elif head == "defpoll" and len(rest) >= 2 and isinstance(rest[0], _Sym):
            name = rest[0].name
            props, cmd_nodes = _split_props_and_children(rest[1:])
            cmd = _eval_value(cmd_nodes[0], {}) if cmd_nodes else ""
            initial = _eval_value(props.get("initial"), {}) if "initial" in props else ""
            interval = parse_eww_duration(props.get("interval", "10s"), 10.0)
            prog.polls[name] = {"cmd": str(cmd), "interval": interval, "initial": initial}
            prog.vars.setdefault(name, initial)
        elif head == "deflisten" and len(rest) >= 2 and isinstance(rest[0], _Sym):
            name = rest[0].name
            props, cmd_nodes = _split_props_and_children(rest[1:])
            cmd = _eval_value(cmd_nodes[0], {}) if cmd_nodes else ""
            initial = _eval_value(props.get("initial"), {}) if "initial" in props else ""
            prog.listens[name] = {"cmd": str(cmd), "initial": initial}
            prog.vars.setdefault(name, initial)
        elif head == "defwidget" and len(rest) >= 3 and isinstance(rest[0], _Sym):
            name = rest[0].name
            params = [p.name for p in rest[1] if isinstance(p, _Sym)] if isinstance(rest[1], list) else []
            body = rest[2]
            prog.widgets[name] = (params, body)
            if prog.entry_widget is None:
                prog.entry_widget = name
    return prog


def _align_from_str(val: Any) -> Gtk.Align:
    s = str(val or "").strip().lower()
    return {
        "start": Gtk.Align.START,
        "end": Gtk.Align.END,
        "center": Gtk.Align.CENTER,
        "fill": Gtk.Align.FILL,
        "baseline": Gtk.Align.BASELINE,
    }.get(s, Gtk.Align.FILL)


# ---------------------------------------------------------------------------
# Runtime GTK4 Host for a `.yuck` Program
# ---------------------------------------------------------------------------


class YuckWidgetHost(Gtk.Box):
    """Instantiates and reactively updates a parsed `YuckProgram` using native GTK4."""

    def __init__(
        self,
        yuck_path: Path,
        entry_widget: str | None = None,
        pack_dir: Path | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self._pack_dir = (pack_dir or yuck_path.parent).resolve()
        self._prog = parse_yuck_file(yuck_path)
        self._env: dict[str, Any] = dict(self._prog.vars)
        self._bindings: list[Callable[[], None]] = []
        self._poll_timers: list[int] = []
        self._listen_procs: list[subprocess.Popen[str]] = []
        self._destroyed = False

        root_name = entry_widget or self._prog.entry_widget
        if root_name and root_name in self._prog.widgets:
            _params, body = self._prog.widgets[root_name]
            root_w = self._build_node(body)
            if root_w is not None:
                self.append(root_w)
        else:
            lbl = Gtk.Label(label=f"Sin defwidget en {yuck_path.name}")
            self.append(lbl)

        self._refresh_bindings()
        self._start_polls()
        self._start_listens()

    def _run_shell_bg(self, cmd: str, on_done: Callable[[str], None] | None = None) -> None:
        def _work() -> None:
            try:
                res = subprocess.run(
                    ["sh", "-c", cmd],
                    cwd=str(self._pack_dir),
                    capture_output=True,
                    text=True,
                    timeout=8.0,
                    check=False,
                )
                out = (res.stdout or "").strip()
            except Exception:
                out = ""
            if on_done is not None and not self._destroyed:
                GLib.idle_add(lambda: (on_done(out), False)[1])

        threading.Thread(target=_work, daemon=True).start()

    def _start_polls(self) -> None:
        for name, info in self._prog.polls.items():
            cmd = info["cmd"]
            interval_ms = max(500, int(info["interval"] * 1000))

            def _fire(var_name: str = name, command: str = cmd) -> bool:
                if self._destroyed:
                    return False

                def _apply(out: str) -> None:
                    if not self._destroyed and out != "":
                        self._env[var_name] = out
                        self._refresh_bindings()

                self._run_shell_bg(command, _apply)
                return True

            _fire()
            tid = GLib.timeout_add(interval_ms, _fire)
            self._poll_timers.append(tid)

    def _start_listens(self) -> None:
        for name, info in self._prog.listens.items():
            cmd = info["cmd"]

            def _reader(var_name: str = name, command: str = cmd) -> None:
                try:
                    proc = subprocess.Popen(
                        ["sh", "-c", command],
                        cwd=str(self._pack_dir),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        text=True,
                    )
                    self._listen_procs.append(proc)
                    assert proc.stdout is not None
                    for line in proc.stdout:
                        if self._destroyed:
                            break
                        val = line.rstrip("\n")
                        GLib.idle_add(lambda v=val, vn=var_name: self._set_var(vn, v))
                except Exception:
                    pass

            threading.Thread(target=_reader, daemon=True).start()

    def _set_var(self, name: str, val: Any) -> bool:
        if not self._destroyed:
            self._env[name] = val
            self._refresh_bindings()
        return False

    def _refresh_bindings(self) -> None:
        for fn in self._bindings:
            try:
                fn()
            except Exception:
                pass

    def _apply_common_props(self, w: Gtk.Widget, props: dict[str, Any]) -> None:
        if "class" in props:
            def _sync_cls(widget: Gtk.Widget = w, node: Any = props["class"]) -> None:
                txt = str(_eval_value(node, self._env) or "")
                for c in txt.split():
                    widget.add_css_class(c)
            self._bindings.append(_sync_cls)
            _sync_cls()
        if "halign" in props:
            w.set_halign(_align_from_str(_eval_value(props["halign"], self._env)))
        if "valign" in props:
            w.set_valign(_align_from_str(_eval_value(props["valign"], self._env)))
        if "hexpand" in props:
            w.set_hexpand(bool(_eval_value(props["hexpand"], self._env)))
        if "vexpand" in props:
            w.set_vexpand(bool(_eval_value(props["vexpand"], self._env)))
        if "tooltip" in props:
            self._bindings.append(lambda widget=w, node=props["tooltip"]: widget.set_tooltip_text(str(_eval_value(node, self._env))))
        if "visible" in props:
            self._bindings.append(lambda widget=w, node=props["visible"]: widget.set_visible(bool(_eval_value(node, self._env))))
        if "width" in props or "height" in props:
            rw = int(_to_num(_eval_value(props.get("width", -1), self._env))) if "width" in props else -1
            rh = int(_to_num(_eval_value(props.get("height", -1), self._env))) if "height" in props else -1
            w.set_size_request(rw, rh)

    def _build_node(self, node: Any, depth: int = 0) -> Gtk.Widget | None:
        if depth > 16 or not isinstance(node, list) or not node or not isinstance(node[0], _Sym):
            return None
        tag = node[0].name
        props, children = _split_props_and_children(node[1:])

        # Support calling another defwidget inside the same file
        if tag in self._prog.widgets and tag not in ("box", "label", "button", "image", "progress", "scale", "overlay", "eventbox", "revealer"):
            _params, body = self._prog.widgets[tag]
            return self._build_node(body, depth + 1)

        if tag == "box":
            orient_raw = str(_eval_value(props.get("orientation", "h"), self._env)).lower()
            orient = Gtk.Orientation.VERTICAL if orient_raw.startswith("v") else Gtk.Orientation.HORIZONTAL
            spacing = int(_to_num(_eval_value(props.get("spacing", 0), self._env))) if "spacing" in props else 0
            box = Gtk.Box(orientation=orient, spacing=spacing)
            if "space-evenly" in props:
                box.set_homogeneous(bool(_eval_value(props["space-evenly"], self._env)))
            self._apply_common_props(box, props)
            for ch in children:
                cw = self._build_node(ch, depth + 1)
                if cw is not None:
                    box.append(cw)
            return box

        if tag == "label":
            lbl = Gtk.Label(xalign=float(_to_num(_eval_value(props.get("xalign", 0.5), self._env))))
            if "wrap" in props:
                lbl.set_wrap(bool(_eval_value(props["wrap"], self._env)))
            if "truncate" in props and bool(_eval_value(props["truncate"], self._env)):
                lbl.set_ellipsize(Pango.EllipsizeMode.END)
            if "limit-width" in props:
                lbl.set_max_width_chars(max(1, int(_to_num(_eval_value(props["limit-width"], self._env)))))
                lbl.set_ellipsize(Pango.EllipsizeMode.END)
            text_node = props.get("text")
            if text_node is not None:
                self._bindings.append(lambda widget=lbl, n=text_node: widget.set_label(str(_eval_value(n, self._env))))
            self._apply_common_props(lbl, props)
            return lbl

        if tag == "button":
            btn = Gtk.Button()
            btn.set_can_focus(False)
            if children:
                first = children[0]
                if isinstance(first, tuple) and first[0] == "STR":
                    btn.set_label(str(_eval_value(first, self._env)))
                else:
                    cw = self._build_node(first, depth + 1)
                    if cw is not None:
                        btn.set_child(cw)
            if "onclick" in props:
                cmd_node = props["onclick"]
                btn.connect("clicked", lambda *_a, cn=cmd_node: self._run_shell_bg(str(_eval_value(cn, self._env))))
            self._apply_common_props(btn, props)
            return btn

        if tag == "eventbox":
            inner = self._build_node(children[0], depth + 1) if children else Gtk.Box()
            if inner is None:
                inner = Gtk.Box()
            if "onclick" in props:
                cmd_node = props["onclick"]
                click = Gtk.GestureClick()
                click.connect("released", lambda *_a, cn=cmd_node: self._run_shell_bg(str(_eval_value(cn, self._env))))
                inner.add_controller(click)
            self._apply_common_props(inner, props)
            return inner

        if tag == "overlay":
            ov = Gtk.Overlay()
            if children:
                base_w = self._build_node(children[0], depth + 1)
                if base_w is not None:
                    ov.set_child(base_w)
                for ch in children[1:]:
                    cw = self._build_node(ch, depth + 1)
                    if cw is not None:
                        ov.add_overlay(cw)
            self._apply_common_props(ov, props)
            return ov

        if tag == "revealer":
            rev = Gtk.Revealer()
            if children:
                cw = self._build_node(children[0], depth + 1)
                if cw is not None:
                    rev.set_child(cw)
            if "reveal" in props:
                rnode = props["reveal"]
                self._bindings.append(lambda widget=rev, n=rnode: widget.set_reveal_child(bool(_eval_value(n, self._env))))
            self._apply_common_props(rev, props)
            return rev

        if tag in ("progress", "circular-progress"):
            bar = Gtk.ProgressBar()
            if "value" in props:
                vnode = props["value"]
                self._bindings.append(
                    lambda widget=bar, n=vnode: widget.set_fraction(max(0.0, min(1.0, _to_num(_eval_value(n, self._env)) / 100.0)))
                )
            self._apply_common_props(bar, props)
            return bar

        if tag == "scale":
            mn = _to_num(_eval_value(props.get("min", 0), self._env))
            mx = _to_num(_eval_value(props.get("max", 100), self._env))
            val = _to_num(_eval_value(props.get("value", mn), self._env))
            sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, mn, max(mn + 1, mx), 1)
            sc.set_draw_value(False)
            sc.set_value(val)
            if "onchange" in props:
                cn = props["onchange"]
                sc.connect(
                    "value-changed",
                    lambda w, node=cn: self._run_shell_bg(str(_eval_value(node, self._env)).replace("{}", f"{w.get_value():.0f}")),
                )
            self._apply_common_props(sc, props)
            return sc

        if tag == "image":
            img = Gtk.Image()
            if "icon" in props:
                img.set_from_icon_name(str(_eval_value(props["icon"], self._env)))
            elif "path" in props:
                raw_p = str(_eval_value(props["path"], self._env))
                p = Path(raw_p)
                if not p.is_absolute():
                    p = (self._pack_dir / p).resolve()
                if p.is_file():
                    img.set_from_file(str(p))
            sz = int(_to_num(_eval_value(props.get("image-width", props.get("image-height", 32)), self._env)))
            if sz > 0:
                img.set_pixel_size(sz)
            self._apply_common_props(img, props)
            return img

        # Graceful fallback for unknown widgets
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for ch in children:
            cw = self._build_node(ch, depth + 1)
            if cw is not None:
                box.append(cw)
        return box

    def destroy_host(self) -> None:
        self._destroyed = True
        for tid in self._poll_timers:
            try:
                GLib.source_remove(tid)
            except Exception:
                pass
        self._poll_timers.clear()
        for proc in self._listen_procs:
            try:
                proc.terminate()
            except Exception:
                pass
        self._listen_procs.clear()
