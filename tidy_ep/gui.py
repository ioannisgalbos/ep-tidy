"""tidy-ep app window (tkinter / ttk; nothing extra to install).

All decisions live in gui_model.AppController; this file only draws widgets and forwards clicks.
"""
from __future__ import annotations

import base64
import os
import queue
import threading
import time
import sys
import webbrowser

try:
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
except ImportError:   # pragma: no cover - depends on the Python build
    tk = None

from . import __version__, HOMEPAGE, COPYRIGHT, LICENSE, DESCRIPTION, CREDITS, ICON_CREDIT
from . import config as cfg
from .config import MODES, ARTWORK_NAMINGS
from .formats import FIELDS, PRESETS
from .gui_model import AppController, ChipRow, HELP_TEXT, LARGE_NOTE, SEPARATORS, GROUPS, layout_examples
from .metadata import PROVIDERS, TAG_FIELDS
from . import updates
from .updates import UPDATE_FREQUENCIES, FREQUENCY_LABELS

PAD = 6
RUN_BUSY_TEXT = "Finish or cancel the current organise run before updating."
ROW_HELP = {
    "hierarchy": "Folder levels inside your music folder (one folder per chip, left = top level).",
    "release": "Name of each release folder.",
    "track": "Name of each track file (the extension is kept).",
}
ROW_TITLE = {"hierarchy": "Folders", "release": "Release folder name", "track": "Track file name"}


# --------------------------------------------------------------------------- colours / appearance
#
# ttk widgets follow the system appearance, but classic tk widgets (tk.Text, tk.Label) and any colour we
# set ourselves do not. On macOS in Dark Mode the system text colour is white, so a tk.Text with a
# hardcoded light background ended up white-on-white, and dark grey hint text vanished on the dark
# window. So: detect whether the window background is dark or light, pick a matching palette, and always
# set background AND foreground together on every widget that gets a custom colour.

PALETTES = {
    "light": {
        "window": "#ececec",          # typical background, only used for contrast checks
        "muted": "#4d5159",           # secondary / helper text
        "warn": "#7a4d00",            # the "large collections take time" note
        "error": "#b00020",           # format problems
        "link": "#0a58ca",            # clickable links (About)
        "before_bg": "#f6f6f6", "before_fg": "#1d1d1f",
        "after_bg": "#eef6ee", "after_fg": "#14261a",
        "log_bg": "#ffffff", "log_fg": "#1d1d1f",
        "help_bg": "#ffffff", "help_fg": "#1d1d1f",
        "select_bg": "#2b6fd6", "select_fg": "#ffffff",
        "chip_bg": "#dde8f7", "chip_fg": "#112233",
        "sep_bg": "#e6e6e6", "sep_fg": "#444444",
        "sel_bg": "#2b6fd6", "sel_fg": "#ffffff",
    },
    "dark": {
        "window": "#2c2c2e",
        "muted": "#b8bcc6",
        "warn": "#f2b84b",
        "error": "#ff8a80",
        "link": "#6cb4ff",
        "before_bg": "#1e1f22", "before_fg": "#d6d8de",
        "after_bg": "#19261e", "after_fg": "#dcf5e4",
        "log_bg": "#1b1c1f", "log_fg": "#e2e4ea",
        "help_bg": "#1e1f22", "help_fg": "#e2e4ea",
        "select_bg": "#3d6fc4", "select_fg": "#ffffff",
        "chip_bg": "#34465f", "chip_fg": "#e6eefb",
        "sep_bg": "#3a3a3c", "sep_fg": "#c8cbd3",
        "sel_bg": "#1d4ed8", "sel_fg": "#ffffff",
    },
}

# (background key, foreground key) pairs that must stay readable in both palettes
SURFACE_PAIRS = (("window", "muted"), ("window", "warn"), ("window", "error"), ("window", "link"),
                 ("before_bg", "before_fg"), ("after_bg", "after_fg"), ("log_bg", "log_fg"),
                 ("help_bg", "help_fg"), ("select_bg", "select_fg"),
                 ("chip_bg", "chip_fg"), ("sep_bg", "sep_fg"), ("sel_bg", "sel_fg"))


def parse_hex(color: str):
    """'#rgb' / '#rrggbb' -> (r, g, b) floats in 0..1."""
    c = color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))


def luminance(rgb) -> float:
    """Relative luminance (WCAG) of an (r, g, b) triple in 0..1."""
    def lin(v):
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: str, b: str) -> float:
    la, lb = sorted((luminance(parse_hex(a)), luminance(parse_hex(b))), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def is_dark_color(rgb) -> bool:
    return luminance(rgb) < 0.35


def macos_dark_mode():
    """True/False from the macOS global appearance, or None when it cannot be read."""
    if sys.platform != "darwin":
        return None
    try:
        import subprocess
        out = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"], capture_output=True,
                             text=True, timeout=2)
        return "dark" in out.stdout.lower()   # the key is missing (exit 1) in Light Mode
    except Exception:
        return None


def detect_theme(root) -> str:
    """'dark' or 'light', from the actual background colour ttk draws the window with."""
    candidates = []
    try:
        candidates.append(ttk.Style(root).lookup("TFrame", "background"))
    except Exception:
        pass
    try:
        candidates.append(root.cget("background"))
    except Exception:
        pass
    for col in candidates:
        if not col:
            continue
        try:
            r, g, b = root.winfo_rgb(col)          # resolves names and macOS system colours
        except Exception:
            continue
        return "dark" if is_dark_color((r / 65535, g / 65535, b / 65535)) else "light"
    dark = macos_dark_mode()
    return "dark" if dark else "light"


def palette_for(theme: str) -> dict:
    return dict(PALETTES["dark" if theme == "dark" else "light"])


class ChipEditor(ttk.Frame):
    """A row of chips with move / swap / remove / add controls and a raw text field."""

    def __init__(self, master, row: ChipRow, on_change, palette=None):
        super().__init__(master)
        self.row = row
        self.on_change = on_change
        self.pal = palette or palette_for("light")
        ttk.Label(self, text=ROW_HELP[row.kind], style="Muted.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        self.chips = ttk.Frame(self)
        self.chips.grid(row=1, column=0, columnspan=2, sticky="we", pady=(2, 2))
        bar = ttk.Frame(self)
        bar.grid(row=2, column=0, sticky="w")
        self.b_left = ttk.Button(bar, text="\u25c0", width=3, command=lambda: self._do(self.row.move(-1)))
        self.b_right = ttk.Button(bar, text="\u25b6", width=3, command=lambda: self._do(self.row.move(1)))
        self.b_swap = ttk.Button(bar, text="Swap", width=6, command=lambda: self._do(self.row.swap()))
        self.b_del = ttk.Button(bar, text="\u2715", width=3, command=lambda: self._do(self.row.remove()))
        for i, b in enumerate((self.b_left, self.b_right, self.b_swap, self.b_del)):
            b.grid(row=0, column=i, padx=(0, 2))
        add = ttk.Menubutton(bar, text="+ Add")
        menu = tk.Menu(add, tearoff=False)
        for f in row.allowed:
            menu.add_command(label="%-8s  %s" % (f, FIELDS[f]), command=lambda f=f: self._do(self.row.add_field(f)))
        if row.kind != "hierarchy":
            menu.add_separator()
            for sep, label in SEPARATORS:
                menu.add_command(label="separator: " + label, command=lambda s=sep: self._do(self.row.add_separator(s)))
            menu.add_separator()
            for tpl, label in GROUPS:
                menu.add_command(label="group: " + label, command=lambda t=tpl: self._do(self.row.add_group(t)))
        add["menu"] = menu
        add.grid(row=0, column=4, padx=(6, 0))
        ttk.Label(bar, text="  click = select, shift-click two chips = Swap", style="Muted.TLabel").grid(row=0, column=5)
        self.var = tk.StringVar(value=row.template())
        ent = ttk.Entry(self, textvariable=self.var)
        ent.grid(row=3, column=0, columnspan=2, sticky="we", pady=(3, 0))
        ent.bind("<Return>", self._typed)
        ent.bind("<FocusOut>", self._typed)
        # live example of what this format produces (or the format problem, in the error colour)
        self.example = ttk.Label(self, text="", style="Muted.TLabel", wraplength=520)
        self.example.grid(row=4, column=0, columnspan=2, sticky="w", pady=(1, 0))
        self.err = self.example   # kept for compatibility
        self.lowercase = False
        self.var.trace_add("write", lambda *a: self.show_example())
        self.columnconfigure(0, weight=1)
        self.refresh()

    def show_example(self, lowercase=None):
        """Update the example line from whatever is in the text box right now (even before Return/FocusOut)."""
        if lowercase is not None:
            self.lowercase = lowercase
        try:
            typed = self.var.get()
            tpl = {k: typed for k in ("hierarchy", "release", "track")}
            for k in tpl:
                if k != self.row.kind:
                    tpl[k] = "<track>" if k == "track" else "<release>"   # other rows are not shown here
            text, is_err = layout_examples(tpl["hierarchy"], tpl["release"], tpl["track"], self.lowercase)[self.row.kind]
        except Exception as e:   # never let a half-typed format break the window
            text, is_err = "cannot show an example (%s)" % e, True
        self.example.configure(text=text, style="Error.TLabel" if is_err else "Muted.TLabel")

    def _typed(self, _evt=None):
        if self.var.get() != self.row.template():
            self.row.set_template(self.var.get())
            self.refresh()
            self.on_change()

    def _do(self, changed):
        self.refresh()
        if changed:
            self.on_change()

    def _click(self, i, event):
        self.row.select(i, add=bool(event.state & 0x0001))
        self.refresh()

    def refresh(self):
        for w in self.chips.winfo_children():
            w.destroy()
        labels = self.row.labels()
        if not labels:
            ttk.Label(self.chips, text="(none: everything in one folder)" if self.row.kind == "hierarchy" else "(empty)",
                      style="Muted.TLabel").pack(side="left")
        for i, lab in enumerate(labels):
            if self.row.kind == "hierarchy" and i:
                ttk.Label(self.chips, text="/").pack(side="left")
            sel = i in self.row.selected
            tok = self.row.tokens[i]
            # tk.Label (not ttk): the macOS ttk theme ignores custom chip backgrounds, tk honours bg and fg.
            kind = "sel" if sel else ("sep" if tok.kind == "text" else "chip")
            w = tk.Label(self.chips, text=" %s " % lab, cursor="hand2", padx=4 if kind == "sep" else 6, pady=2,
                         relief="ridge", borderwidth=1, highlightthickness=0,
                         background=self.pal[kind + "_bg"], foreground=self.pal[kind + "_fg"])
            w.pack(side="left", padx=1)
            w.bind("<Button-1>", lambda e, i=i: self._click(i, e))
        if self.var.get() != self.row.template():
            self.var.set(self.row.template())
        self.show_example()
        one = len(self.row.selected) == 1
        for b, ok in ((self.b_left, one), (self.b_right, one), (self.b_swap, len(self.row.selected) == 2),
                      (self.b_del, bool(self.row.selected))):
            b.state(["!disabled"] if ok else ["disabled"])

    def apply_palette(self, pal):
        self.pal = pal
        self.refresh()


class App:
    def __init__(self, root, controller: AppController):
        self.root = root
        self.c = controller
        s = self.c.s
        root.title("tidy-ep %s - music collection organiser" % __version__)
        root.minsize(980, 680)
        self.theme = detect_theme(root)
        self.pal = palette_for(self.theme)
        self._styles()
        outer = ttk.Frame(root, padding=PAD * 2)
        outer.pack(fill="both", expand=True)
        head = ttk.Frame(outer)
        head.pack(fill="x")
        ttk.Label(head, text="tidy-ep", style="Title.TLabel").pack(side="left")
        ttk.Label(head, text="   1. pick folders  \u2192  2. choose a layout  \u2192  3. (optional) metadata  \u2192  4. Dry Run, then Organise",
                  style="Muted.TLabel").pack(side="left")
        ttk.Button(head, text="How it works", command=self.show_help).pack(side="right")
        self.b_about = ttk.Button(head, text="About", command=self.show_about)
        self.b_about.pack(side="right", padx=(0, PAD))
        self._about = None
        self._macos_menubar = None   # the macOS menu bar, shared by every window (None elsewhere)
        if sys.platform == "darwin":
            self._setup_macos_menu()
        else:
            self._setup_help_menu()

        self._outer = outer
        self._update_banner = None
        self._update_banner_result = None
        self._update_dialog = None
        self._auto_check_id = None
        self._closed = False
        self._update_results = queue.Queue()   # results from the background update-check thread
        body = ttk.Panedwindow(outer, orient="horizontal")
        self._body = body
        body.pack(fill="both", expand=True, pady=(PAD, 0))
        left = ttk.Notebook(body)
        right = ttk.Frame(body)
        body.add(left, weight=3)
        body.add(right, weight=2)

        # ---------------------------------------------------------- 1 folders
        tab = ttk.Frame(left, padding=PAD * 2)
        left.add(tab, text=" 1  Folders ")
        self.v_source = tk.StringVar(value=s.source)
        self.v_target = tk.StringVar(value=s.target)
        self.v_mode = tk.StringVar(value=s.mode)
        self.v_skip = tk.StringVar(value=", ".join(s.skip))
        ttk.Label(tab, text="Music folder to organise").grid(row=0, column=0, sticky="w")
        ttk.Entry(tab, textvariable=self.v_source).grid(row=1, column=0, sticky="we")
        ttk.Button(tab, text="Choose\u2026", command=lambda: self.pick(self.v_source)).grid(row=1, column=1, padx=(PAD, 0))
        ttk.Label(tab, text="What should happen?").grid(row=2, column=0, sticky="w", pady=(PAD * 2, 0))
        for i, (k, label) in enumerate(MODES.items()):
            ttk.Radiobutton(tab, text=label, value=k, variable=self.v_mode, command=self.changed).grid(row=3 + i, column=0, sticky="w")
        ttk.Label(tab, text="Target folder (for copy / move)").grid(row=6, column=0, sticky="w", pady=(PAD, 0))
        self.e_target = ttk.Entry(tab, textvariable=self.v_target)
        self.e_target.grid(row=7, column=0, sticky="we")
        self.b_target = ttk.Button(tab, text="Choose\u2026", command=lambda: self.pick(self.v_target))
        self.b_target.grid(row=7, column=1, padx=(PAD, 0))
        ttk.Label(tab, text="Leave these folders alone (comma separated names)").grid(row=8, column=0, sticky="w", pady=(PAD * 2, 0))
        ttk.Entry(tab, textvariable=self.v_skip).grid(row=9, column=0, sticky="we")
        self.v_tags = tk.BooleanVar(value=s.write_tags)
        self.v_junk = tk.BooleanVar(value=s.clean_junk)
        self.v_essential = tk.BooleanVar(value=s.keep_only_essential)
        self.v_artnaming = tk.StringVar(value=s.artwork_naming if s.artwork_naming in ARTWORK_NAMINGS else "release")
        ttk.Checkbutton(tab, text="Write tags to the files (artist, release, label, catno, year, genre)", variable=self.v_tags,
                        command=self.changed).grid(row=10, column=0, sticky="w", pady=(PAD * 2, 0))
        ttk.Checkbutton(tab, text="Clear out junk files (.DS_Store, Thumbs.db ...) into the undo stash", variable=self.v_junk,
                        command=self.changed).grid(row=11, column=0, sticky="w")
        ttk.Checkbutton(tab, text="Remove extra non-audio files (keep only audio, release images, and info .txt)",
                        variable=self.v_essential, command=self.changed).grid(row=12, column=0, columnspan=2, sticky="w")
        ttk.Label(tab, text=".pdf, .nfo, .cue, .m3u ... go to the undo stash (copy mode: simply not copied), never deleted.",
                  style="Muted.TLabel", wraplength=480).grid(row=13, column=0, columnspan=2, sticky="w", padx=(24, 0))
        ttk.Label(tab, text="Artwork and info file names").grid(row=14, column=0, sticky="w", pady=(PAD * 2, 0))
        art_labels = {"release": "Like the release folder  (<release> front.jpg, <release> back.jpg, <release> info.txt)",
                      "short": "Short player names  (cover.jpg, back.jpg, artwork-02.jpg, info.txt)"}
        for i, k in enumerate(ARTWORK_NAMINGS):
            ttk.Radiobutton(tab, text=art_labels[k], value=k, variable=self.v_artnaming,
                            command=self.changed).grid(row=15 + i, column=0, columnspan=2, sticky="w")
        ttk.Label(tab, text="Copy is the safest choice for a first try: your originals stay exactly as they are.",
                  style="Muted.TLabel", wraplength=480).grid(row=18, column=0, columnspan=2, sticky="w", pady=(PAD * 2, 0))
        tab.columnconfigure(0, weight=1)
        for v in (self.v_source, self.v_target, self.v_skip):
            v.trace_add("write", lambda *a: self.changed())

        # ---------------------------------------------------------- 2 layout
        tab = ttk.Frame(left, padding=PAD * 2)
        left.add(tab, text=" 2  Layout ")
        top = ttk.Frame(tab)
        top.pack(fill="x")
        ttk.Label(top, text="Start from a preset:").pack(side="left")
        self.preset_names = {p.name: k for k, p in PRESETS.items()}
        self.v_preset = tk.StringVar(value=PRESETS[s.preset].name if s.preset in PRESETS else "Custom")
        cb = ttk.Combobox(top, textvariable=self.v_preset, values=list(self.preset_names), state="readonly", width=32)
        cb.pack(side="left", padx=PAD)
        cb.bind("<<ComboboxSelected>>", self.preset_chosen)
        self.v_lower = tk.BooleanVar(value=s.lowercase)
        ttk.Checkbutton(top, text="all lowercase", variable=self.v_lower, command=self.changed).pack(side="left", padx=PAD)
        self.editors = {}
        for kind in ("hierarchy", "release", "track"):
            lf = ttk.LabelFrame(tab, text=ROW_TITLE[kind], padding=PAD)
            lf.pack(fill="x", pady=(PAD, 0))
            ed = ChipEditor(lf, self.c.rows[kind], self.changed, self.pal)
            ed.pack(fill="x")
            self.editors[kind] = ed
        ttk.Label(tab, text="Empty fields disappear cleanly (no empty [ ] or dangling dashes). A folder level with no value "
                            "becomes e.g. 'unknown label'.", style="Muted.TLabel", wraplength=520).pack(anchor="w", pady=(PAD, 0))

        # ---------------------------------------------------------- 3 metadata
        tab = ttk.Frame(left, padding=PAD * 2)
        left.add(tab, text=" 3  Metadata ")
        self.v_meta = tk.BooleanVar(value=s.metadata_enabled)
        ttk.Checkbutton(tab, text="Look releases up online (Discogs / MusicBrainz)", variable=self.v_meta,
                        command=self.changed, style="Big.TCheckbutton").grid(row=0, column=0, columnspan=3, sticky="w")
        self.meta_widgets = []
        def add(w, **grid):
            w.grid(**grid)
            self.meta_widgets.append(w)
            return w
        add(ttk.Label(tab, text="Source"), row=1, column=0, sticky="w", pady=(PAD, 0))
        self.prov_names = {v: k for k, v in PROVIDERS.items()}
        self.v_prov = tk.StringVar(value=PROVIDERS.get(s.provider, PROVIDERS["both"]))
        pc = add(ttk.Combobox(tab, textvariable=self.v_prov, values=list(self.prov_names), state="readonly", width=36),
                 row=1, column=1, columnspan=2, sticky="w", pady=(PAD, 0))
        pc.bind("<<ComboboxSelected>>", lambda e: self.changed())
        add(ttk.Label(tab, text="Discogs token"), row=2, column=0, sticky="w")
        self.v_token = tk.StringVar(value=s.discogs_token)
        add(ttk.Entry(tab, textvariable=self.v_token, show="\u2022", width=38), row=2, column=1, sticky="w")
        add(ttk.Button(tab, text="Get one", command=lambda: webbrowser.open("https://www.discogs.com/settings/developers")),
            row=2, column=2, sticky="w", padx=(PAD, 0))
        add(ttk.Label(tab, text="Optional. MusicBrainz works without one. The token is stored only on this Mac "
                                "(readable by you alone).", style="Muted.TLabel", wraplength=480),
            row=3, column=0, columnspan=3, sticky="w")
        self.v_token.trace_add("write", lambda *a: self.changed())
        self.v_acoustid = tk.BooleanVar(value=s.acoustid_enabled)
        add(ttk.Checkbutton(tab, text="AcoustID audio fingerprinting - identify untagged/missing-detail tracks by "
                                     "audio fingerprint (AcoustID)", variable=self.v_acoustid, command=self.changed),
            row=4, column=0, columnspan=3, sticky="w", pady=(PAD, 0))
        add(ttk.Label(tab, text="Your own AcoustID API key (optional)"), row=5, column=0, sticky="w", padx=(24, 0))
        self.v_ackey = tk.StringVar(value=s.acoustid_api_key)
        self.e_ackey = add(ttk.Entry(tab, textvariable=self.v_ackey, show="\u2022", width=38), row=5, column=1, sticky="w")
        add(ttk.Button(tab, text="Get one", command=lambda: webbrowser.open("https://acoustid.org/new-application")),
            row=5, column=2, sticky="w", padx=(PAD, 0))
        self.v_ackey.trace_add("write", lambda *a: self.changed())
        self.v_fpcalc = tk.StringVar(value="")
        self.l_fpcalc = add(ttk.Label(tab, textvariable=self.v_fpcalc, style="Muted.TLabel", wraplength=480),
                            row=6, column=0, columnspan=3, sticky="w", padx=(24, 0))
        add(ttk.Label(tab, text="Used only as a fallback when the lookup above finds nothing, or when names and tags "
                                "are missing or generic (e.g. 'Track 01'). AcoustID answers with a MusicBrainz release, "
                                "so it also works when the source is Discogs only. tidy-ep includes a built-in AcoustID "
                                "application key, so once fpcalc is installed you only need to tick the box. Leave the "
                                "key field empty to use it, or enter your own key from acoustid.org/new-application.",
                      style="Muted.TLabel", wraplength=480), row=7, column=0, columnspan=3, sticky="w", padx=(24, 0))
        self.refresh_fpcalc_status()
        add(ttk.Label(tab, text="What to fetch", style="Bold.TLabel"), row=8, column=0, sticky="w", pady=(PAD * 2, 0))
        self.v_ftags = tk.BooleanVar(value=s.fetch_tags)
        add(ttk.Checkbutton(tab, text="Release tags - fill in what is missing:", variable=self.v_ftags, command=self.changed),
            row=9, column=0, columnspan=3, sticky="w")
        ff = add(ttk.Frame(tab), row=10, column=0, columnspan=3, sticky="w", padx=(24, 0))
        self.v_fields = {}
        for i, f in enumerate(TAG_FIELDS):
            v = tk.BooleanVar(value=f in s.tag_fields)
            self.v_fields[f] = v
            cbx = ttk.Checkbutton(ff, text=f, variable=v, command=self.changed)
            cbx.grid(row=0, column=i, padx=(0, PAD))
            self.meta_widgets.append(cbx)
        self.v_over = tk.BooleanVar(value=s.overwrite_tags)
        add(ttk.Checkbutton(tab, text="Also replace existing tags when the match is almost certain", variable=self.v_over,
                            command=self.changed), row=11, column=0, columnspan=3, sticky="w", padx=(24, 0))
        self.v_cover = tk.BooleanVar(value=s.fetch_cover)
        add(ttk.Checkbutton(tab, text="Release artwork - download the front cover when a release has none", variable=self.v_cover,
                            command=self.changed), row=12, column=0, columnspan=3, sticky="w", pady=(PAD, 0))
        self.v_imgs = tk.BooleanVar(value=s.extra_images)
        add(ttk.Checkbutton(tab, text="Extra images too (back cover, labels ...) when the release has no artwork yet", variable=self.v_imgs,
                            command=self.changed), row=13, column=0, columnspan=3, sticky="w", padx=(24, 0))
        self.v_info = tk.BooleanVar(value=s.write_info)
        add(ttk.Checkbutton(tab, text="Release info file - write an info .txt (label, catno, year, genre, tracklist, link)",
                            variable=self.v_info, command=self.changed), row=14, column=0, columnspan=3, sticky="w", pady=(PAD, 0))
        add(ttk.Label(tab, text="Matches are scored; a doubtful match is ignored rather than written. Results are cached, "
                                "so the real run after a Dry Run does not look everything up again. Online lookups are "
                                "limited to about one per second, which is what makes big collections slow.",
                      style="Muted.TLabel", wraplength=480), row=15, column=0, columnspan=3, sticky="w", pady=(PAD * 2, 0))

        # ---------------------------------------------------------- preview
        pf = ttk.LabelFrame(right, text="Preview (example releases)", padding=PAD)
        pf.pack(fill="both", expand=True)
        ttk.Label(pf, text="Before").pack(anchor="w")
        self.t_before = tk.Text(pf, height=12, wrap="none", font=self.mono, relief="flat", padx=4, pady=4)
        self.t_before.pack(fill="x")
        ttk.Label(pf, text="After").pack(anchor="w", pady=(PAD, 0))
        self.t_after = tk.Text(pf, height=18, wrap="none", font=self.mono, relief="flat", padx=4, pady=4)
        self.t_after.pack(fill="both", expand=True)

        # ---------------------------------------------------------- run bar
        runf = ttk.Frame(outer)
        runf.pack(fill="x", pady=(PAD, 0))
        ttk.Label(runf, text=LARGE_NOTE, style="Warn.TLabel", wraplength=940).pack(anchor="w")
        bar = ttk.Frame(outer)
        bar.pack(fill="x", pady=(PAD, 0))
        self.b_dry = ttk.Button(bar, text="Preview (Dry Run)", command=lambda: self.start(True), style="Accent.TButton")
        self.b_run = ttk.Button(bar, text="Organise now", command=lambda: self.start(False))
        self.b_cancel = ttk.Button(bar, text="Cancel", command=self.cancel)
        self.b_undo = ttk.Button(bar, text="Undo last run", command=self.undo)
        for b in (self.b_dry, self.b_run, self.b_cancel, self.b_undo):
            b.pack(side="left", padx=(0, PAD))
        self.v_status = tk.StringVar(value="Ready. Start with a Dry Run.")
        ttk.Label(bar, textvariable=self.v_status).pack(side="left", padx=PAD)
        self.pb = ttk.Progressbar(outer, mode="determinate")
        self.pb.pack(fill="x", pady=(PAD, 0))
        lf = ttk.Frame(outer)
        lf.pack(fill="both", expand=False, pady=(PAD, 0))
        self.t_log = tk.Text(lf, height=10, wrap="none", font=self.mono)
        sb = ttk.Scrollbar(lf, command=self.t_log.yview)
        self.t_log.configure(yscrollcommand=sb.set)
        self.t_log.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        self.apply_palette()
        self._after_ids = []
        self.c.listeners.append(self.refresh_preview)
        self.changed()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Destroy>", self._cancel_timers, add="+")
        self._after_ids.append(self.root.after(100, self.poll))
        self._after_ids.append(self.root.after(2000, self.watch_theme))

    # ------------------------------------------------------------------ helpers
    def _styles(self):
        st = ttk.Style(self.root)
        self.mono = ("Menlo", 11) if sys.platform == "darwin" else ("DejaVu Sans Mono", 9)
        st.configure("Title.TLabel", font=("Helvetica", 18, "bold"))
        st.configure("Bold.TLabel", font=("Helvetica", 12, "bold"))
        st.configure("AboutTitle.TLabel", font=("Helvetica", 22, "bold"))
        st.configure("AboutSmall.TLabel", font=("Helvetica", 10))

    def apply_palette(self):
        """Colour every custom surface for the current appearance, always background AND foreground."""
        p = self.pal
        st = ttk.Style(self.root)
        st.configure("Muted.TLabel", foreground=p["muted"])
        st.configure("AboutSmall.TLabel", foreground=p["muted"])
        st.configure("Warn.TLabel", foreground=p["warn"])
        st.configure("Error.TLabel", foreground=p["error"])
        st.configure("Link.TLabel", foreground=p["link"], font=("Helvetica", 12, "underline"))
        for t, kind in ((self.t_before, "before"), (self.t_after, "after"), (self.t_log, "log")):
            bg, fg = p[kind + "_bg"], p[kind + "_fg"]
            t.configure(background=bg, foreground=fg, insertbackground=fg,
                        selectbackground=p["select_bg"], selectforeground=p["select_fg"],
                        inactiveselectbackground=p["select_bg"])
            try:
                # a disabled tk.Text draws its text in disabledforeground on some Tk builds
                t.configure(disabledforeground=fg)
            except tk.TclError:
                pass
        for ed in self.editors.values():
            ed.apply_palette(p)

    def watch_theme(self):
        """Follow Light/Dark Mode switches while the window is open."""
        try:
            theme = detect_theme(self.root)
            if theme != self.theme:
                self.theme, self.pal = theme, palette_for(theme)
                self.apply_palette()
            self._after_ids.append(self.root.after(2000, self.watch_theme))
        except tk.TclError:
            pass   # window is gone

    def pick(self, var):
        d = filedialog.askdirectory(initialdir=os.path.expanduser(var.get() or "~"), mustexist=False)
        if d:
            var.set(d)

    def collect(self):
        s = self.c.s
        s.source = self.v_source.get().strip()
        s.target = self.v_target.get().strip()
        s.mode = self.v_mode.get()
        s.skip = [x.strip() for x in self.v_skip.get().split(",") if x.strip()]
        s.write_tags = self.v_tags.get()
        s.clean_junk = self.v_junk.get()
        s.keep_only_essential = self.v_essential.get()
        s.artwork_naming = self.v_artnaming.get()
        s.lowercase = self.v_lower.get()
        s.metadata_enabled = self.v_meta.get()
        s.provider = self.prov_names.get(self.v_prov.get(), "both")
        s.discogs_token = self.v_token.get().strip()
        s.acoustid_enabled = self.v_acoustid.get()
        s.acoustid_api_key = self.v_ackey.get().strip()
        s.fetch_tags = self.v_ftags.get()
        s.tag_fields = [f for f, v in self.v_fields.items() if v.get()]
        s.overwrite_tags = self.v_over.get()
        s.fetch_cover = self.v_cover.get()
        s.extra_images = self.v_imgs.get()
        s.write_info = self.v_info.get()

    def refresh_fpcalc_status(self):
        """Subtle hint under the AcoustID key: is Chromaprint's fpcalc installed?"""
        from . import acoustid
        try:
            found = acoustid.find_fpcalc()
        except Exception:
            found = None
        if found:
            self.v_fpcalc.set("fpcalc ready (%s)" % found)
        else:
            self.v_fpcalc.set("fpcalc not found \u2014 install with brew install chromaprint (macOS) or "
                              "sudo apt install libchromaprint-tools (Linux)")

    def changed(self):
        self.collect()
        st = ["!disabled"] if self.v_mode.get() != "inplace" else ["disabled"]
        self.e_target.state(st)
        self.b_target.state(st)
        for w in self.meta_widgets:
            try:
                w.state(["!disabled"] if self.v_meta.get() else ["disabled"])
            except (AttributeError, tk.TclError):
                pass
        self.v_preset.set(PRESETS[self.c.s.preset].name if self.c.s.preset in PRESETS else "Custom")
        self.refresh_preview()

    def refresh_preview(self):
        before, after = self.c.preview()
        for t, txt in ((self.t_before, before), (self.t_after, after)):
            t.configure(state="normal")
            t.delete("1.0", "end")
            t.insert("1.0", txt)
            t.configure(state="disabled")
        lc = bool(self.c.s.lowercase)
        for ed in self.editors.values():
            ed.show_example(lc)
        self.set_running(self.c.running)

    def preset_chosen(self, _e=None):
        key = self.preset_names.get(self.v_preset.get())
        if key:
            self.c.apply_preset(key)
            for ed in self.editors.values():
                ed.refresh()
            self.changed()

    def set_running(self, running):
        for b in (self.b_dry, self.b_run, self.b_undo):
            b.state(["disabled"] if running else ["!disabled"])
        self.b_cancel.state(["!disabled"] if running else ["disabled"])

    def log(self, line):
        self.t_log.insert("end", line + "\n")
        self.t_log.see("end")

    # ------------------------------------------------------------------ actions
    def start(self, dry):
        for ed in self.editors.values():
            ed._typed()
        self.collect()
        probs = self.c.problems()
        if probs:
            messagebox.showwarning("tidy-ep", "Please fix this first:\n\n" + "\n".join(probs))
            return
        if not dry:
            s = self.c.s
            what = {"inplace": "rename and rearrange the music inside\n%s" % s.source,
                    "copy": "copy the music from\n%s\ninto\n%s\n(your originals stay untouched)" % (s.source, s.target),
                    "move": "MOVE the music from\n%s\ninto\n%s" % (s.source, s.target)}[s.mode]
            if not messagebox.askyesno("Organise now?", "tidy-ep will %s.\n\nDid you check the Dry Run first? "
                                       "Every change is recorded, so you can undo it afterwards.\n\nContinue?" % what):
                return
        self.t_log.delete("1.0", "end")
        self.pb.configure(value=0, maximum=1)
        if self.c.start(dry):
            self.v_status.set("Dry run: looking for releases ..." if dry else "Working: looking for releases ...")
            self.set_running(True)

    def cancel(self):
        self.c.cancel()
        self.v_status.set("Cancelling - finishing the current release first ...")

    def undo(self):
        if not messagebox.askyesno("Undo last run?", "Put the files of the last real run back where they were?\n"
                                   "(Tag changes are not undone.)"):
            return
        self.t_log.delete("1.0", "end")
        self.c.undo_last()

    def _toplevel(self):
        """A new window that keeps the same macOS menu bar as the main window."""
        w = tk.Toplevel(self.root)
        if self._macos_menubar is not None:
            try:
                w.configure(menu=self._macos_menubar)
            except tk.TclError:
                pass
        return w

    def show_help(self):
        w = self._toplevel()
        w.title("How tidy-ep works")
        p = self.pal
        try:
            w.configure(background=ttk.Style(self.root).lookup("TFrame", "background"))
        except tk.TclError:
            pass
        t = tk.Text(w, width=96, height=30, wrap="word", padx=12, pady=12, relief="flat",
                    background=p["help_bg"], foreground=p["help_fg"], insertbackground=p["help_fg"],
                    selectbackground=p["select_bg"], selectforeground=p["select_fg"])
        try:
            t.configure(disabledforeground=p["help_fg"])
        except tk.TclError:
            pass
        t.insert("1.0", HELP_TEXT)
        t.configure(state="disabled")
        t.pack(fill="both", expand=True)
        ttk.Button(w, text="Close", command=w.destroy).pack(pady=PAD)

    def _setup_macos_menu(self):
        """The macOS menu bar: tidy-ep (About), File, Edit, Window and Help.

        Aqua Tk's built-in app menu calls Cocoa's standard About panel directly, unless the app defines
        the tkAboutDialog command or puts a menu named "apple" on the menubar; we do both, and macOS keeps
        Services, Hide and Quit below our item. The "window" menu is filled by macOS (Minimize, Zoom,
        Bring All to Front, open windows). Every Toplevel gets the same menubar (see _toplevel), so the
        menu bar does not change when About or How it works is in front. Only called on macOS."""
        try:
            self.root.createcommand("tkAboutDialog", self.show_about)
        except tk.TclError:
            pass
        try:
            menubar = tk.Menu(self.root, tearoff=False)
            apple = tk.Menu(menubar, name="apple", tearoff=False)
            apple.add_command(label="About tidy-ep", command=self.show_about)
            apple.add_command(label="Check for Updates\u2026", command=self.show_update_check)
            menubar.add_cascade(menu=apple)

            file_menu = tk.Menu(menubar, name="file", tearoff=False)
            file_menu.add_command(label="Choose Music Folder\u2026", command=lambda: self.pick(self.v_source))
            file_menu.add_command(label="Choose Target Folder\u2026", command=lambda: self.pick(self.v_target))
            file_menu.add_separator()
            file_menu.add_command(label="Preview (Dry Run)", command=lambda: self.start(True))
            file_menu.add_command(label="Organise Now", command=lambda: self.start(False))
            file_menu.add_command(label="Undo Last Run", command=self.undo)
            file_menu.add_separator()
            file_menu.add_command(label="Close Window", accelerator="Command-W", command=self.close_focused_window)
            menubar.add_cascade(label="File", menu=file_menu)

            edit = tk.Menu(menubar, name="edit", tearoff=False)
            for label, event, key in (("Cut", "<<Cut>>", "X"), ("Copy", "<<Copy>>", "C"),
                                      ("Paste", "<<Paste>>", "V"), ("Select All", "<<SelectAll>>", "A")):
                if label == "Select All":
                    edit.add_separator()
                edit.add_command(label=label, accelerator="Command-" + key,
                                 command=lambda e=event: self._edit_event(e))
            menubar.add_cascade(label="Edit", menu=edit)

            window = tk.Menu(menubar, name="window", tearoff=False)
            menubar.add_cascade(label="Window", menu=window)

            help_menu = tk.Menu(menubar, name="help", tearoff=False)
            help_menu.add_command(label="How tidy-ep Works", command=self.show_help)
            help_menu.add_command(label="tidy-ep on GitHub", command=self.open_homepage)
            menubar.add_cascade(label="Help", menu=help_menu)

            self.root.config(menu=menubar)
            self._macos_menubar = menubar
            self._macos_menus = dict(apple=apple, file=file_menu, edit=edit, window=window, help=help_menu)
        except tk.TclError:
            pass

    def _focused_toplevel(self):
        try:
            w = self.root.focus_get()
        except (KeyError, tk.TclError):
            w = None
        return w.winfo_toplevel() if w is not None else self.root

    def _edit_event(self, event):
        """Cut / Copy / Paste / Select All from the menu bar act on the focused text field."""
        try:
            w = self.root.focus_get()
        except (KeyError, tk.TclError):
            w = None
        if w is not None:
            try:
                w.event_generate(event)
            except tk.TclError:
                pass

    def close_focused_window(self):
        """File > Close Window: closes About / How it works, or the main window (asking if a run is going)."""
        top = self._focused_toplevel()
        if top is self.root or str(top) == str(self.root):
            self.close()
        else:
            try:
                top.destroy()
            except tk.TclError:
                pass

    def show_about(self):
        """The About tidy-ep panel (also the macOS menu item tidy-ep > About tidy-ep)."""
        if self._about is not None:
            try:
                if self._about.winfo_exists():
                    self._about.deiconify()
                    self._about.lift()
                    self._about.focus_force()
                    return self._about
            except tk.TclError:
                pass
        w = self._toplevel()
        self._about = w
        w.title("About tidy-ep")
        w.resizable(False, False)
        try:
            w.transient(self.root)
        except tk.TclError:
            pass
        try:
            w.configure(background=ttk.Style(self.root).lookup("TFrame", "background") or self.pal["window"])
        except tk.TclError:
            pass
        f = ttk.Frame(w, padding=(36, 28, 36, 20))
        f.pack(fill="both", expand=True)
        self._about_icon = None
        try:
            from .macapp import icon_png
            self._about_icon = tk.PhotoImage(master=w, data=base64.b64encode(icon_png(128)).decode("ascii"))
            ttk.Label(f, image=self._about_icon).pack()
        except Exception:   # a Tk without PNG support: the text is enough
            pass
        ttk.Label(f, text="tidy-ep", style="AboutTitle.TLabel").pack(pady=(12, 0))
        ttk.Label(f, text="Version %s" % __version__, style="Muted.TLabel").pack(pady=(2, 0))
        ttk.Label(f, text=DESCRIPTION, wraplength=340, justify="center").pack(pady=(14, 0))
        self.about_link = ttk.Label(f, text=HOMEPAGE.replace("https://", ""), style="Link.TLabel", cursor="hand2")
        self.about_link.pack(pady=(12, 0))
        self.about_link.bind("<Button-1>", lambda e: self.open_homepage())
        ttk.Label(f, text=CREDITS, style="Muted.TLabel", wraplength=340, justify="center").pack(pady=(12, 0))
        ttk.Separator(f, orient="horizontal").pack(fill="x", pady=(16, 10))
        ttk.Label(f, text="%s\n%s" % (COPYRIGHT.replace("Copyright ", ""), LICENSE), style="Muted.TLabel",
                  justify="center").pack()
        ttk.Label(f, text=ICON_CREDIT, style="AboutSmall.TLabel", justify="center").pack(pady=(8, 0))
        ttk.Separator(f, orient="horizontal").pack(fill="x", pady=(14, 10))
        upd = ttk.Frame(f)
        upd.pack()
        about_freq = self._frequency_row(upd)
        about_freq.pack(side="left")
        self.about_freq_combo = about_freq.freq_combo
        self.about_check_now = ttk.Button(upd, text="Check now", command=self.show_update_check)
        self.about_check_now.pack(side="left", padx=(PAD, 0))
        close = ttk.Button(f, text="Close", command=w.destroy, default="active")
        close.pack(pady=(16, 0))
        w.bind("<Escape>", lambda e: w.destroy())
        w.bind("<Return>", lambda e: w.destroy())
        try:
            w.update_idletasks()
            x = self.root.winfo_rootx() + (self.root.winfo_width() - w.winfo_reqwidth()) // 2
            y = self.root.winfo_rooty() + max(40, (self.root.winfo_height() - w.winfo_reqheight()) // 3)
            w.geometry("+%d+%d" % (max(0, x), max(0, y)))
            close.focus_set()
        except tk.TclError:
            pass
        return w


    # ------------------------------------------------------------------ updates
    def _setup_help_menu(self):
        """Outside macOS there is no app menu, so 'Check for Updates...' goes into a Help menu."""
        try:
            menubar = tk.Menu(self.root, tearoff=False)
            help_menu = tk.Menu(menubar, name="help", tearoff=False)
            help_menu.add_command(label="How tidy-ep Works", command=self.show_help)
            help_menu.add_command(label="Check for Updates\u2026", command=self.show_update_check)
            help_menu.add_command(label="tidy-ep on GitHub", command=self.open_homepage)
            menubar.add_cascade(label="Help", menu=help_menu)
            self.root.config(menu=menubar)
        except tk.TclError:
            pass

    def schedule_auto_update_check(self, delay_ms: int = 1500):
        """Called by main() only: check GitHub in the background shortly after the window opens,
        if the chosen frequency says a check is due. Headless tests build App() directly and never
        schedule it, so they never touch the internet. Set TIDY_EP_NO_UPDATE_CHECK=1 to disable."""
        if os.environ.get("TIDY_EP_NO_UPDATE_CHECK"):
            return None
        s = self.c.s
        if not updates.should_check_for_updates(s.update_check_frequency, s.last_update_check):
            return None
        try:
            self._auto_check_id = self.root.after(delay_ms, self._maybe_auto_check_updates)
        except tk.TclError:
            self._auto_check_id = None
        return self._auto_check_id

    def _maybe_auto_check_updates(self):
        self._auto_check_id = None
        if self._closed:
            return
        s = self.c.s
        if not updates.should_check_for_updates(s.update_check_frequency, s.last_update_check):
            return
        self._run_update_check_async(self._auto_check_done)

    def _run_update_check_async(self, callback):
        """Run check_for_updates() in a daemon thread; deliver the result on the Tk main thread."""
        def work():
            try:
                res = updates.check_for_updates(__version__)
            except Exception:   # pragma: no cover - check_for_updates never raises, belt and braces
                res = updates.UpdateCheckResult(status="error", current_version=__version__,
                                                message="The update check failed unexpectedly.")
            # Tk is not thread-safe: hand the result to the main thread through a queue, which
            # poll() (every 100 ms) drains. Calling root.after() from a thread is not reliable.
            self._update_results.put((callback, res))
        t = threading.Thread(target=work, name="tidy-ep-update-check", daemon=True)
        t.start()
        return t

    def _remember_check(self, res):
        if res.reached_github:
            self.c.s.last_update_check = time.time()
            self.c.save()

    def _auto_check_done(self, res):
        if self._closed:
            return
        try:
            if not self.root.winfo_exists():
                return
        except tk.TclError:
            return
        self._remember_check(res)
        if res.status == "update_available":
            self.show_update_banner(res)
        if self._update_dialog is not None:
            self._show_update_result(res)

    def show_update_banner(self, res):
        """A slim, non-modal bar under the header: 'Update available ...' with View update / Dismiss."""
        self.hide_update_banner()
        p = self.pal
        bar = tk.Frame(self._outer, background=p["chip_bg"], padx=PAD * 2, pady=PAD)
        tk.Label(bar, text="Update available: tidy-ep %s is out (you have %s)." % (res.latest_version, __version__),
                 background=p["chip_bg"], foreground=p["chip_fg"]).pack(side="left")
        ttk.Button(bar, text="Dismiss", command=self.hide_update_banner).pack(side="right")
        ttk.Button(bar, text="View update", command=lambda: self.show_update_check(res)).pack(side="right", padx=(0, PAD))
        bar.pack(fill="x", pady=(PAD, 0), before=self._body)
        self._update_banner = bar
        self._update_banner_result = res
        return bar

    def hide_update_banner(self):
        if self._update_banner is not None:
            try:
                self._update_banner.destroy()
            except tk.TclError:
                pass
            self._update_banner = None

    def set_update_frequency(self, value):
        freq = updates.normalize_frequency(value)
        if freq != self.c.s.update_check_frequency:
            self.c.s.update_check_frequency = freq
            self.c.save()
        for var in getattr(self, "_freq_vars", []):
            try:
                if var.get() != FREQUENCY_LABELS[freq]:
                    var.set(FREQUENCY_LABELS[freq])
            except tk.TclError:
                pass
        return freq

    def _frequency_row(self, parent):
        """'Check for updates automatically: [Weekly v]' - saved to the settings as soon as it changes."""
        row = ttk.Frame(parent)
        ttk.Label(row, text="Check for updates automatically:").pack(side="left")
        var = tk.StringVar(value=FREQUENCY_LABELS[updates.normalize_frequency(self.c.s.update_check_frequency)])
        cb = ttk.Combobox(row, textvariable=var, values=[FREQUENCY_LABELS[f] for f in UPDATE_FREQUENCIES],
                          state="readonly", width=9)
        cb.pack(side="left", padx=(PAD, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self.set_update_frequency(var.get()))
        if not hasattr(self, "_freq_vars"):
            self._freq_vars = []
        self._freq_vars.append(var)
        row.freq_var, row.freq_combo = var, cb
        return row

    def show_update_check(self, result=None):
        """The 'Check for Updates' window (tidy-ep > Check for Updates..., About, or the banner)."""
        if self._update_dialog is not None:
            try:
                if self._update_dialog.winfo_exists():
                    self._update_dialog.deiconify()
                    self._update_dialog.lift()
                    if result is not None:
                        self._show_update_result(result)
                    if self._installing or self._update_installed:
                        self._show_install_state()
                    return self._update_dialog
            except tk.TclError:
                pass
        w = self._toplevel()
        self._update_dialog = w
        w.title("Check for Updates")
        w.resizable(False, False)
        try:
            w.transient(self.root)
        except tk.TclError:
            pass
        try:
            w.configure(background=ttk.Style(self.root).lookup("TFrame", "background") or self.pal["window"])
        except tk.TclError:
            pass
        p = self.pal
        f = ttk.Frame(w, padding=(28, 22, 28, 18))
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="tidy-ep updates", style="Bold.TLabel").pack(anchor="w")
        ttk.Label(f, text="Installed version: %s" % __version__, style="Muted.TLabel").pack(anchor="w", pady=(2, 0))
        self.update_status = ttk.Label(f, text="Checking\u2026", wraplength=440, justify="left")
        self.update_status.pack(anchor="w", pady=(12, 0))
        self.update_details = ttk.Frame(f)
        self.update_details.pack(fill="x")
        self._installing = False
        self._update_installed = False
        self._update_result = None
        self.update_now_button = None
        self.update_restart_button = None
        ttk.Separator(f, orient="horizontal").pack(fill="x", pady=(16, 10))
        freq_row = self._frequency_row(f)
        freq_row.pack(anchor="w")
        self.update_freq_combo = freq_row.freq_combo
        btns = ttk.Frame(f)
        btns.pack(fill="x", pady=(16, 0))
        self.update_check_again = ttk.Button(btns, text="Check again", command=self._start_manual_check)
        self.update_check_again.pack(side="left")
        close = ttk.Button(btns, text="Close", command=w.destroy, default="active")
        close.pack(side="right")
        self.update_close_button = close
        w.protocol("WM_DELETE_WINDOW", self._close_update_dialog)
        w.bind("<Escape>", lambda e: self._close_update_dialog())

        def gone(e):
            if e.widget is w:
                self._update_dialog = None
        w.bind("<Destroy>", gone, add="+")
        try:
            w.update_idletasks()
            x = self.root.winfo_rootx() + (self.root.winfo_width() - w.winfo_reqwidth()) // 2
            y = self.root.winfo_rooty() + max(40, (self.root.winfo_height() - w.winfo_reqheight()) // 3)
            w.geometry("+%d+%d" % (max(0, x), max(0, y)))
            close.focus_set()
        except tk.TclError:
            pass
        if self._installing or self._update_installed:
            if self._update_result is not None:
                self._show_update_result(self._update_result)
            self._show_install_state()
        elif result is not None:
            self._show_update_result(result)
        else:
            self._start_manual_check()
        return w

    def _close_update_dialog(self):
        if self._installing:
            return   # let the installer finish; the window can be closed afterwards
        w = self._update_dialog
        if w is not None:
            try:
                w.destroy()
            except tk.TclError:
                pass

    def _start_manual_check(self):
        w = self._update_dialog
        if w is None or self._installing or self._update_installed:
            return
        try:
            self.update_status.configure(text="Checking\u2026")
            for c in self.update_details.winfo_children():
                c.destroy()
            self.update_check_again.state(["disabled"])
        except tk.TclError:
            return
        self._run_update_check_async(self._manual_check_done)

    def _manual_check_done(self, res):
        self._remember_check(res)
        if res.status == "update_available":
            self.show_update_banner(res)
        self._show_update_result(res)

    def _show_update_result(self, res):
        w = self._update_dialog
        if w is None:
            return
        try:
            if not w.winfo_exists():
                return
            self.update_check_again.state(["!disabled"])
            for c in self.update_details.winfo_children():
                c.destroy()
            if res.status == "update_available":
                text = "Update available: tidy-ep %s (you have %s)." % (res.latest_version, res.current_version)
            elif res.status == "up_to_date":
                text = "You're up to date (version %s)." % res.current_version
            elif res.status == "no_releases":
                text = "No releases have been published yet."
            else:
                text = res.message or "Could not check for updates."
            self.update_status.configure(text=text)
            self._update_result = res
            if res.status != "update_available":
                return
            if self._installing or self._update_installed:
                # re-opened while installing / after installing: keep that state
                pass
            d = self.update_details
            p = self.pal
            notes = (res.release_notes or "").strip()
            if notes:
                if len(notes) > 1200:
                    notes = notes[:1200].rstrip() + "\n\u2026"
                lines = min(10, max(3, notes.count("\n") + 1))
                ttk.Label(d, text="Release notes", style="Muted.TLabel").pack(anchor="w", pady=(10, 2))
                t = tk.Text(d, width=60, height=lines, wrap="word", relief="flat", padx=6, pady=4,
                            background=p["help_bg"], foreground=p["help_fg"], insertbackground=p["help_fg"],
                            selectbackground=p["select_bg"], selectforeground=p["select_fg"])
                try:
                    t.configure(disabledforeground=p["help_fg"])
                except tk.TclError:
                    pass
                t.insert("1.0", notes)
                t.configure(state="disabled")
                t.pack(fill="x")
                self.update_notes = t
            actions = ttk.Frame(d)
            actions.pack(anchor="w", pady=(12, 0))
            frozen = updates.is_frozen_app()
            self.update_now_button = None
            if not frozen:
                # installed by install.sh: one-click update runs the installer again
                self.update_now_button = ttk.Button(actions, text="Update Now", command=self.start_self_update,
                                                    style="Accent.TButton")
                self.update_now_button.pack(side="left", padx=(0, PAD))
            # installed from the .dmg: the release page (with the new .dmg) is the primary action
            self.update_open_button = ttk.Button(actions, text="Open Release Page",
                                                 command=lambda: self.open_release_page(res.release_url),
                                                 **({"style": "Accent.TButton"} if frozen else {}))
            self.update_open_button.pack(side="left")
            self.update_install_note = ttk.Label(d, text=updates.DMG_UPDATE_NOTE if frozen else "",
                                                 style="Muted.TLabel", wraplength=520, justify="left")
            self.update_install_note.pack(anchor="w", pady=(6, 0) if frozen else 0)
            ttk.Label(d, text="Or update from Terminal:", style="Muted.TLabel").pack(anchor="w", pady=(10, 2))
            cmd = ttk.Frame(d)
            cmd.pack(fill="x")
            e = ttk.Entry(cmd, font=self.mono, width=len(updates.UPDATE_COMMAND) + 1)
            e.insert(0, updates.UPDATE_COMMAND)
            e.configure(state="readonly")
            e.pack(side="left", fill="x", expand=True)
            self.update_command_entry = e
            self.update_copy_button = ttk.Button(cmd, text="Copy command", command=self.copy_update_command)
            self.update_copy_button.pack(side="left", padx=(PAD, 0))
            if self.c.running and self.update_now_button is not None:
                self.update_now_button.state(["disabled"])
                self.update_install_note.configure(text=RUN_BUSY_TEXT)
        except tk.TclError:
            pass


    # ------------------------------------------------------------------ one-click update
    def _close_update_dialog_allowed(self):
        try:
            self.update_close_button.state(["disabled"] if self._installing else ["!disabled"])
        except (AttributeError, tk.TclError):
            pass

    def start_self_update(self):
        """Update Now: download and run install.sh in the background."""
        if self._installing or self._update_installed or updates.is_frozen_app():
            return
        if self.c.running:
            try:
                self.update_now_button.state(["disabled"])
                self.update_install_note.configure(text=RUN_BUSY_TEXT)
            except (AttributeError, tk.TclError):
                pass
            return
        self._installing = True
        self._install_lines = []
        try:
            self.update_status.configure(text="Downloading and installing update\u2026")
            self.update_now_button.state(["disabled"])
            self.update_check_again.state(["disabled"])
            self.update_install_note.configure(text="This usually takes less than a minute. Please keep tidy-ep open.")
        except (AttributeError, tk.TclError):
            pass
        self._close_update_dialog_allowed()

        def work():
            def on_line(line):
                self._update_results.put((self._install_progress, line))
            try:
                res = updates.run_self_update(on_line=on_line)
            except Exception as e:   # pragma: no cover - run_self_update never raises
                res = updates.UpdateInstallResult(False, "The update failed unexpectedly (%s)." % e, returncode=-1)
            self._update_results.put((self._install_done, res))
        threading.Thread(target=work, name="tidy-ep-self-update", daemon=True).start()

    def _install_progress(self, line):
        line = (line or "").strip()
        if not line:
            return
        self._install_lines.append(line)
        if self._update_dialog is None or not self._installing:
            return
        try:
            self.update_install_note.configure(text=line[:160])
        except (AttributeError, tk.TclError):
            pass

    def _install_done(self, res):
        self._installing = False
        self._update_installed = bool(res.ok)
        self._install_result = res
        self._close_update_dialog_allowed()
        self._show_install_state()

    def _show_install_state(self):
        """Status + buttons after (or during) a one-click update."""
        w = self._update_dialog
        if w is None:
            return
        try:
            if not w.winfo_exists():
                return
            if self._installing:
                self.update_status.configure(text="Downloading and installing update\u2026")
                self.update_check_again.state(["disabled"])
                if self.update_now_button is not None and self.update_now_button.winfo_exists():
                    self.update_now_button.state(["disabled"])
                return
            res = self._install_result
            if res.ok:
                self.update_status.configure(text="Update installed! Restart tidy-ep to use the new version.")
                self.update_check_again.state(["disabled"])
                if self.update_now_button is not None and self.update_now_button.winfo_exists():
                    self.update_now_button.pack_forget()
                # put it where Update Now was, next to Open Release Page
                if self.update_open_button is not None and self.update_open_button.winfo_exists():
                    self.update_restart_button = ttk.Button(self.update_open_button.master, text="Restart tidy-ep",
                                                            command=self.restart_after_update, style="Accent.TButton")
                    self.update_restart_button.pack(side="left", before=self.update_open_button, padx=(0, PAD))
                else:
                    self.update_restart_button = ttk.Button(w, text="Restart tidy-ep", command=self.restart_after_update,
                                                            style="Accent.TButton")
                    self.update_restart_button.pack(pady=(10, 0))
                self.update_install_note.configure(text="")
                self.hide_update_banner()
            else:
                self.update_status.configure(text="The update could not be installed.")
                self.update_check_again.state(["!disabled"])
                tail = [ln for ln in (res.output or "").splitlines() if ln.strip()][-6:]
                msg = res.message
                if tail:
                    msg += "\n" + "\n".join(ln[:160] for ln in tail)
                msg += "\nYou can also update by running the Terminal command below."
                if self.update_now_button is not None and self.update_now_button.winfo_exists():
                    self.update_now_button.state(["disabled"] if self.c.running else ["!disabled"])
                try:
                    self.update_install_note.configure(text=msg, style="Error.TLabel")
                except tk.TclError:
                    pass
        except (AttributeError, tk.TclError):
            pass

    def restart_after_update(self):
        """Restart tidy-ep: start a fresh copy, then quit this one (saving settings as usual)."""
        if self.c.running:
            messagebox.showinfo("tidy-ep", RUN_BUSY_TEXT.replace("updating", "restarting"))
            return
        if not updates.relaunch_app():
            messagebox.showinfo("tidy-ep", "Please quit tidy-ep and open it again to use the new version.")
            return
        self.close()

    def copy_update_command(self):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(updates.UPDATE_COMMAND)
            self.update_copy_button.configure(text="Copied")
        except tk.TclError:
            pass

    def open_release_page(self, url=""):
        try:
            webbrowser.open(url or updates.RELEASES_PAGE_URL)
        except Exception:
            pass

    def open_homepage(self):
        try:
            webbrowser.open(HOMEPAGE)
        except Exception:
            pass

    def _drain_update_results(self):
        while True:
            try:
                callback, res = self._update_results.get_nowait()
            except queue.Empty:
                return
            if self._closed:
                continue
            try:
                callback(res)
            except tk.TclError:
                pass

    def poll(self):
        self._drain_update_results()
        for ev in self.c.drain():
            kind = ev[0]
            if kind == "log":
                self.log(ev[1])
            elif kind == "progress":
                done, total, label = ev[1], ev[2], ev[3]
                self.pb.configure(maximum=max(total, 1), value=done)
                self.v_status.set(self.c.eta_text(done, total) + (("  \u00b7  " + label[:60]) if label and done < total else ""))
            elif kind == "done":
                res = ev[1]
                st = res.stats
                self.v_status.set("%s: %d to change, %d already in place, %d failed%s" % (
                    "Cancelled" if res.cancelled else "Done", st["changed"], st["unchanged"], st["failed"],
                    "" if not res.undo_file else "  \u00b7  undo available"))
                self.set_running(False)
            elif kind == "error":
                self.set_running(False)
                self.v_status.set("Stopped")
                messagebox.showerror("tidy-ep", ev[1])
            elif kind == "undone":
                self.v_status.set("Undo finished" if ev[1] == 0 else "Undo finished with problems - see the log")
        try:
            self._after_ids.append(self.root.after(100, self.poll))
        except tk.TclError:
            pass

    def _cancel_timers(self, event):
        if event.widget is not self.root:
            return
        for i in self._after_ids:
            try:
                self.root.after_cancel(i)
            except tk.TclError:
                pass
        self._after_ids = []

    def close(self):
        if self._auto_check_id is not None:
            try:
                self.root.after_cancel(self._auto_check_id)
            except tk.TclError:
                pass
            self._auto_check_id = None
        self._closed = True
        if self.c.running and not messagebox.askyesno("Quit?", "A run is still going. Stop after the current release and quit?"):
            return
        self.c.cancel()
        self.collect()
        self.c.save()
        self.root.destroy()


def main(argv=None) -> int:
    if tk is None:
        print("tidy-ep: this Python has no tkinter. On macOS: brew install python-tk  (or use the python.org installer),\n"
              "then run ./install.sh again. The command line works without it: tidy-ep --help", file=sys.stderr)
        return 1
    from . import macos_identity
    # macOS: rename the bundle before Tk/AppKit builds the menu bar, otherwise it says "Python"
    macos_identity.set_bundle_name()
    try:
        root = tk.Tk(baseName=macos_identity.APP_NAME, className=macos_identity.APP_NAME)
    except tk.TclError as e:
        print("tidy-ep: cannot open a window (%s). The command line works without one: tidy-ep --help" % e, file=sys.stderr)
        return 1
    app = App(root, AppController())
    app.schedule_auto_update_check()
    # macOS: bold app menu "tidy-ep" + vinyl icon in the Dock (no-op elsewhere)
    macos_identity.apply_after_tk(root)
    try:
        root.after(300, lambda: macos_identity.apply_after_tk(None))   # in case Tk rebuilds its menu late
    except tk.TclError:
        pass
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
