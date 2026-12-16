"""Polished animated desktop shell for the PluralEyes → EDIUS converter.

The conversion core remains Python; the interface uses only Tk's native
Canvas/PhotoImage widgets so the Windows build stays self-contained.
"""
from __future__ import annotations

import math
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

from syncforge.exporters.ezp import export_ezp
from syncforge.importers.pluraleyes import read_pluraleyes


# EDIUS charcoal + PluralEyes orange + the custom logo's cyan glow.
BG = "#090D12"
SURFACE = "#111820"
SURFACE_2 = "#17212B"
SURFACE_3 = "#202B36"
BORDER = "#27333F"
TEXT = "#F2F6FA"
MUTED = "#9BA8B5"
SUBTLE = "#667582"
ORANGE = "#FF8A3D"
ORANGE_LIGHT = "#FFB05E"
CYAN = "#20D6D0"
CYAN_DARK = "#087F84"
PINK = "#C94F9F"
YELLOW = "#FFD34E"
GREEN = "#32D69A"
RED = "#FF6B72"
FONT = "Segoe UI"


def resource_path(relative: str) -> Path:
    """Resolve bundled assets both in source and in a PyInstaller one-file app."""
    bundle = getattr(sys, "_MEIPASS", None)
    root = Path(bundle) if bundle else Path(__file__).resolve().parents[2]
    return root / relative


def _mix_color(left: str, right: str, amount: float) -> str:
    a = tuple(int(left[i:i + 2], 16) for i in (1, 3, 5))
    b = tuple(int(right[i:i + 2], 16) for i in (1, 3, 5))
    v = tuple(round(x + (y - x) * amount) for x, y in zip(a, b))
    return "#%02X%02X%02X" % v


def _rounded_points(x1: float, y1: float, x2: float, y2: float, radius: float):
    r = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    corners = (
        (x1 + r, y1 + r, 180),
        (x2 - r, y1 + r, 270),
        (x2 - r, y2 - r, 0),
        (x1 + r, y2 - r, 90),
    )
    points = []
    for cx, cy, start in corners:
        for step in range(9):
            angle = math.radians(start + step * 11.25)
            points.extend((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return points


def rounded_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
                 radius: float, **kwargs):
    return canvas.create_polygon(
        _rounded_points(x1, y1, x2, y2, radius),
        smooth=True, splinesteps=8, **kwargs
    )


def draw_progress(canvas: tk.Canvas, value: float, *, track: str = "#26333F",
                  start: str = CYAN, end: str = ORANGE) -> None:
    """Paint a small, rounded, two-colour progress indicator on a Canvas."""
    canvas.delete("all")
    width = max(10, canvas.winfo_width())
    height = max(8, canvas.winfo_height())
    pad = 2
    rounded_rect(canvas, pad, pad, width - pad, height - pad,
                 (height - pad * 2) / 2, fill=track, outline="")
    value = max(0.0, min(1.0, value))
    inner_h = max(2, height - pad * 2 - 4)
    cap = max(2, inner_h / 2)
    left = pad + cap
    right = left + max(0, width - 2 * pad - 2 * cap) * value
    if right <= left:
        return
    top = pad + 2
    bottom = top + inner_h
    span = right - left
    strips = max(1, min(48, int(span / 5) + 1))
    for i in range(strips):
        x_a = left + span * i / strips
        x_b = left + span * (i + 1) / strips + 1
        color = _mix_color(start, end, i / max(1, strips - 1))
        canvas.create_rectangle(x_a, top, x_b, bottom, fill=color, outline="")
    canvas.create_oval(left - cap, top, left + cap, bottom, fill=start, outline="")
    if span > inner_h * 0.7:
        canvas.create_oval(right - cap, top, right + cap, bottom, fill=end, outline="")
    if value > 0.03:
        canvas.create_oval(right - 3, top - 2, right + 3, bottom + 2,
                           fill="#FFF2D7", outline="")


class ModernButton(tk.Canvas):
    """A small Canvas button with rounded corners, hover and press states."""

    def __init__(self, master, text: str, command, *, variant: str = "secondary",
                 width: int = 148, height: int = 46, font_size: int = 10,
                 **kwargs):
        bg = kwargs.pop("bg", master.cget("bg"))
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2", **kwargs)
        self.text = text
        self.command = command
        self.variant = variant
        self.font_size = font_size
        self.enabled = True
        self.hover = False
        self.pressed = False
        self.bind("<Configure>", lambda _event: self.redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.redraw()

    def set_enabled(self, value: bool) -> None:
        self.enabled = value
        self.configure(cursor="hand2" if value else "arrow")
        self.redraw()

    def _on_enter(self, _event=None):
        if self.enabled:
            self.hover = True
            self.redraw()

    def _on_leave(self, _event=None):
        self.hover = False
        self.pressed = False
        self.redraw()

    def _on_press(self, event=None):
        if self.enabled and event is not None:
            self.pressed = True
            self.redraw()

    def _on_release(self, event=None):
        if not self.enabled:
            return
        activate = event is not None and 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        was_pressed = self.pressed
        self.pressed = False
        self.redraw()
        if activate and was_pressed and self.command:
            self.after(35, self.command)

    def redraw(self):
        self.delete("all")
        width = max(10, self.winfo_width())
        height = max(10, self.winfo_height())
        inset_y = 4 if self.pressed else 2
        if not self.enabled:
            fill = "#29333C"
            foreground = "#71808D"
            outline = ""
        elif self.variant == "primary":
            fill = ORANGE_LIGHT if self.hover else ORANGE
            foreground = "#1B1714"
            outline = ""
        elif self.variant == "quiet":
            fill = SURFACE_2 if self.hover else SURFACE
            foreground = TEXT if self.hover else MUTED
            outline = BORDER
        elif self.variant == "cyan":
            fill = CYAN if self.hover else "#17BDBB"
            foreground = "#071414"
            outline = ""
        else:
            fill = SURFACE_3 if self.hover else SURFACE_2
            foreground = TEXT
            outline = BORDER
        rounded_rect(self, 2, inset_y, width - 2, height - 2, 13,
                     fill=fill, outline=outline, width=1)
        text_y = height / 2 + (1 if self.pressed else 0)
        self.create_text(width / 2, text_y, text=self.text, fill=foreground,
                         font=(FONT, self.font_size, "bold"))
        if self.variant == "primary" and self.enabled:
            self.create_text(width - 26, text_y, text="→", fill=foreground,
                             font=(FONT, self.font_size + 2, "bold"))


class App(tk.Tk):
    SPLASH_SECONDS = 3.0

    def __init__(self):
        super().__init__()
        self.title("SyncForge | PluralEyes to EDIUS")
        self.geometry("1180x880")
        self.minsize(1000, 800)
        self.configure(bg=BG)
        try:
            self.tk.call("tk", "scaling", 1.0)
        except tk.TclError:
            pass
        try:
            self.icon_img = tk.PhotoImage(file=str(resource_path("assets/mamad-logo-small.png")))
            self.iconphoto(True, self.icon_img)
        except tk.TclError:
            self.icon_img = None
        self.withdraw()

        self.input_path = tk.StringVar()
        self.output_path = tk.StringVar()
        self.events: queue.Queue = queue.Queue()
        self.busy = False
        self.current_output: Path | None = None
        self.progress_value = 0.0
        self.progress_target = 0.0
        self.progress_animation_running = False
        self.spinner_angle = 0
        self.flow_phase = 0.0
        self.logo_frames: list[tk.PhotoImage] = []
        self.logo_frames_ready = False

        self._load_static_assets()
        self._build_main()
        self._build_splash()
        self.after(35, self._load_animated_logo)
        self.after(50, self._poll_events)
        self.after(32, self._splash_tick)
        self.after(60, self._animate_flow)
        self.protocol("WM_DELETE_WINDOW", self.destroy)

    def _load_static_assets(self):
        self.main_logo = tk.PhotoImage(file=str(resource_path("assets/mamad-logo-small.png")))
        self.main_logo = self.main_logo.subsample(2, 2)
        self.pluraleyes_logo = tk.PhotoImage(file=str(resource_path("assets/brand-pluraleeyes.png")))
        self.pluraleyes_logo = self.pluraleyes_logo.subsample(2, 2)
        self.edius_logo = tk.PhotoImage(file=str(resource_path("assets/brand-edius.png")))
        self.edius_logo = self.edius_logo.subsample(2, 2)

    def _build_main(self):
        self.root_body = tk.Frame(self, bg=BG, padx=34, pady=20)
        self.root_body.pack(fill="both", expand=True)
        self.root_body.grid_columnconfigure(0, weight=1)

        self._build_header(self.root_body)
        self._build_hero(self.root_body)
        self._build_file_panel(self.root_body)
        self._build_features(self.root_body)
        self._build_action_area(self.root_body)
        self._build_footer(self.root_body)

    def _build_header(self, parent):
        header = tk.Frame(parent, bg=BG, height=64)
        header.pack(fill="x", pady=(0, 16))
        header.pack_propagate(False)

        brand = tk.Frame(header, bg=BG)
        brand.pack(side="left", fill="y")
        tk.Label(brand, image=self.main_logo, bg=BG).pack(side="left", padx=(0, 12))
        title_box = tk.Frame(brand, bg=BG)
        title_box.pack(side="left", anchor="center")
        tk.Label(title_box, text="SYNCFORGE", bg=BG, fg=TEXT,
                 font=(FONT, 17, "bold")).pack(anchor="w")
        tk.Label(title_box, text="DESKTOP  •  PLURALEYES → EDIUS",
                 bg=BG, fg=MUTED, font=(FONT, 8, "bold")).pack(anchor="w", pady=(1, 0))

        right = tk.Frame(header, bg=BG)
        right.pack(side="right", fill="y")
        self.ready_pill = tk.Frame(right, bg="#142723", padx=12, pady=7)
        self.ready_pill.pack(side="left", padx=(0, 10), pady=10)
        self.ready_dot = tk.Canvas(self.ready_pill, width=10, height=10,
                                   bg="#142723", highlightthickness=0)
        self.ready_dot.pack(side="left", padx=(0, 7))
        self.ready_dot.create_oval(1, 1, 9, 9, fill=GREEN, outline="")
        self.ready_text = tk.Label(self.ready_pill, text="READY  •  آماده",
                                   bg="#142723", fg="#BDEED9",
                                   font=(FONT, 8, "bold"))
        self.ready_text.pack(side="left")
        self.help_button = ModernButton(right, "HELP  ?", self._show_help,
                                        variant="quiet", width=96, height=40,
                                        font_size=8, bg=BG)
        self.help_button.pack(side="left", pady=11)

    def _build_hero(self, parent):
        hero = tk.Frame(parent, bg=SURFACE, highlightbackground=BORDER,
                        highlightthickness=1, padx=24, pady=20)
        hero.pack(fill="x", pady=(0, 14))
        hero.grid_columnconfigure(0, weight=1)
        hero.grid_columnconfigure(1, minsize=400)

        left = tk.Frame(hero, bg=SURFACE)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 18))
        tk.Label(left, text="THE COMPLETE TIMELINE BRIDGE",
                 bg=SURFACE, fg=CYAN, font=(FONT, 8, "bold")).pack(anchor="w", pady=(0, 8))
        tk.Label(left, text="PluralEyes  →  EDIUS",
                 bg=SURFACE, fg=TEXT, font=(FONT, 25, "bold")).pack(anchor="w")
        tk.Label(left, text="Keep every clip where the edit belongs.",
                 bg=SURFACE, fg="#D5DEE6", font=(FONT, 12, "bold")).pack(anchor="w", pady=(3, 8))
        tk.Label(left,
                 text="Synced clips, unsynced sections and timeline gaps stay in place.\n"
                      "کلیپ‌های سینک‌نشده و فاصله‌های تایم‌لاین هم حفظ می‌شوند.",
                 bg=SURFACE, fg=MUTED, justify="left", anchor="w",
                 font=(FONT, 9), wraplength=540).pack(anchor="w")
        tags = tk.Frame(left, bg=SURFACE)
        tags.pack(anchor="w", pady=(14, 0))
        for text, color in (("TIMELINE-ACCURATE", CYAN), ("STEREO-PAIR AWARE", ORANGE)):
            chip = tk.Frame(tags, bg=SURFACE_2, padx=9, pady=5)
            chip.pack(side="left", padx=(0, 8))
            tk.Label(chip, text="●", bg=SURFACE_2, fg=color,
                     font=(FONT, 7)).pack(side="left", padx=(0, 5))
            tk.Label(chip, text=text, bg=SURFACE_2, fg="#CFD8E0",
                     font=(FONT, 7, "bold")).pack(side="left")

        self.flow_canvas = tk.Canvas(hero, width=400, height=148,
                                     bg=SURFACE, highlightthickness=0)
        self.flow_canvas.grid(row=0, column=1, sticky="e")
        self._draw_flow_panel()

    def _draw_flow_panel(self):
        c = self.flow_canvas
        c.delete("all")
        rounded_rect(c, 8, 15, 146, 112, 16, fill="#F8F9FA", outline="")
        rounded_rect(c, 254, 15, 392, 112, 16, fill="#050607", outline="#303840")
        c.create_image(77, 63, image=self.pluraleyes_logo)
        c.create_image(323, 63, image=self.edius_logo)
        c.create_line(157, 59, 243, 59, fill="#34424E", width=3, capstyle="round")
        c.create_oval(153, 55, 161, 63, fill=ORANGE, outline="")
        c.create_oval(239, 55, 247, 63, fill=CYAN, outline="")
        self.flow_dot = c.create_oval(190, 52, 204, 66, fill=YELLOW,
                                      outline="#FFF0A8", width=1)
        c.create_text(77, 130, text="PLURALEYES  •  XML", fill=MUTED,
                      font=(FONT, 8, "bold"))
        c.create_text(323, 130, text="EDIUS  •  EZP", fill=MUTED,
                      font=(FONT, 8, "bold"))
        c.create_text(200, 92, text="SYNCFORGE", fill="#BBC6CF",
                      font=(FONT, 7, "bold"))

    def _build_file_panel(self, parent):
        panel = tk.Frame(parent, bg=SURFACE, highlightbackground=BORDER,
                         highlightthickness=1, padx=22, pady=17)
        panel.pack(fill="x", pady=(0, 13))
        top = tk.Frame(panel, bg=SURFACE)
        top.pack(fill="x", pady=(0, 12))
        tk.Label(top, text="PROJECT SETUP", bg=SURFACE, fg=TEXT,
                 font=(FONT, 11, "bold")).pack(side="left")
        tk.Label(top, text="Choose an XML source and where to save the EDIUS project",
                 bg=SURFACE, fg=MUTED, font=(FONT, 8)).pack(side="right")

        self.input_hint = tk.StringVar(value="No XML selected  •  فایل PluralEyes را انتخاب کن")
        self.output_hint = tk.StringVar(value="Output will be saved as an .ezp project")
        self.input_entry, self.input_browse_button = self._file_row(
            panel, "01", "PLURALEYES XML", self.input_path,
            "Browse XML", self.choose_input, ORANGE,
        )
        tk.Label(panel, textvariable=self.input_hint, bg=SURFACE, fg=SUBTLE,
                 font=(FONT, 8)).pack(anchor="w", padx=(49, 0), pady=(3, 7))
        self.output_entry, self.output_browse_button = self._file_row(
            panel, "02", "EDIUS PROJECT  •  .EZP", self.output_path,
            "Save as", self.choose_output, CYAN,
        )
        tk.Label(panel, textvariable=self.output_hint, bg=SURFACE, fg=SUBTLE,
                 font=(FONT, 8)).pack(anchor="w", padx=(49, 0), pady=(3, 0))

    def _file_row(self, parent, number, title, variable, browse_text, browse_cmd, accent):
        wrap = tk.Frame(parent, bg=SURFACE)
        wrap.pack(fill="x", pady=(0, 1))
        left = tk.Frame(wrap, bg=SURFACE)
        left.pack(side="left", fill="y", padx=(0, 12))
        num = tk.Canvas(left, width=34, height=34, bg=SURFACE, highlightthickness=0)
        num.pack(side="left")
        num.create_oval(3, 3, 31, 31, fill=SURFACE_2, outline=BORDER)
        num.create_text(17, 17, text=number, fill=accent, font=(FONT, 8, "bold"))
        tk.Label(left, text=title, bg=SURFACE, fg="#D4DDE5",
                 font=(FONT, 8, "bold")).pack(side="left", padx=(8, 0))

        entry = tk.Entry(wrap, textvariable=variable, bg="#0B1117", fg=TEXT,
                         insertbackground=CYAN, selectbackground="#1F7378",
                         relief="flat", bd=0, highlightthickness=1,
                         highlightbackground=BORDER, highlightcolor=CYAN,
                         font=(FONT, 9), readonlybackground="#0B1117")
        entry.pack(side="left", fill="x", expand=True, padx=(12, 10), ipady=11, ipadx=10)
        button = ModernButton(wrap, browse_text, browse_cmd, variant="secondary",
                              width=112, height=42, font_size=8, bg=SURFACE)
        button.pack(side="right")
        return entry, button

    def _build_features(self, parent):
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=(0, 13))
        cards = [
            ("GAPS PRESERVED", "Timeline gaps are not compacted", CYAN, "01"),
            ("UNSYNCED CLIPS", "Unmatched camera clips stay put", ORANGE, "02"),
            ("STEREO PAIRS", "Paired mono channels become stereo", PINK, "03"),
        ]
        self.feature_cards = []
        for col, (title, body, accent, number) in enumerate(cards):
            card = tk.Frame(row, bg=SURFACE, highlightbackground=BORDER,
                            highlightthickness=1, padx=13, pady=10)
            card.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 8, 0))
            row.grid_columnconfigure(col, weight=1, uniform="features")
            self.feature_cards.append(card)
            tk.Label(card, text=number, bg=SURFACE, fg=accent,
                     font=(FONT, 8, "bold")).pack(side="left", padx=(0, 10))
            text = tk.Frame(card, bg=SURFACE)
            text.pack(side="left", fill="x", expand=True)
            tk.Label(text, text=title, bg=SURFACE, fg=TEXT,
                     font=(FONT, 8, "bold")).pack(anchor="w")
            tk.Label(text, text=body, bg=SURFACE, fg=MUTED,
                     font=(FONT, 8)).pack(anchor="w", pady=(2, 0))

    def _build_action_area(self, parent):
        action = tk.Frame(parent, bg=BG)
        action.pack(fill="x", pady=(0, 13))
        action.grid_columnconfigure(0, weight=1)
        left = tk.Frame(action, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 24))
        status_row = tk.Frame(left, bg=BG)
        status_row.pack(fill="x", pady=(1, 8))
        self.spinner = tk.Canvas(status_row, width=18, height=18,
                                 bg=BG, highlightthickness=0)
        self.spinner.pack(side="left", padx=(0, 8))
        self.spinner_arc = self.spinner.create_arc(2, 2, 16, 16, start=30,
                                                   extent=280, style="arc",
                                                   outline=CYAN, width=2,
                                                   state="hidden")
        self.status_label = tk.Label(status_row,
                                     text="Ready to build  •  فایل‌ها را انتخاب کن",
                                     bg=BG, fg="#D4DDE5", font=(FONT, 9, "bold"))
        self.status_label.pack(side="left", anchor="w")
        self.progress_canvas = tk.Canvas(left, height=16, bg=BG,
                                         highlightthickness=0)
        self.progress_canvas.pack(fill="x")
        self.progress_canvas.bind("<Configure>", lambda _e: self._render_progress())
        self.progress_note = tk.Label(left,
                                      text="59.94 fps  ·  1920×1080  ·  48 kHz  ·  Windows media paths",
                                      bg=BG, fg=SUBTLE, font=(FONT, 8))
        self.progress_note.pack(anchor="w", pady=(5, 0))
        self._render_progress()

        self.convert_button = ModernButton(action, "BUILD EDIUS PROJECT",
                                           self.start, variant="primary",
                                           width=236, height=56, font_size=10, bg=BG)
        self.convert_button.grid(row=0, column=1, sticky="e")

        self.result_banner = tk.Frame(parent, bg="#10241F",
                                      highlightbackground="#1D5A4B",
                                      highlightthickness=1, padx=15, pady=12)
        result_left = tk.Frame(self.result_banner, bg="#10241F")
        result_left.pack(side="left", fill="x", expand=True)
        tk.Label(result_left, text="PROJECT BUILT  ✓", bg="#10241F", fg=GREEN,
                 font=(FONT, 9, "bold")).pack(anchor="w")
        self.result_summary = tk.Label(result_left, text="", bg="#10241F", fg=TEXT,
                                       font=(FONT, 8), wraplength=610, justify="left")
        self.result_summary.pack(anchor="w", pady=(3, 0))
        result_buttons = tk.Frame(self.result_banner, bg="#10241F")
        result_buttons.pack(side="right", padx=(10, 0))
        self.open_folder_button = ModernButton(result_buttons, "OPEN FOLDER",
                                               self.open_output_folder,
                                               variant="secondary", width=114,
                                               height=38, font_size=7,
                                               bg="#10241F")
        self.open_folder_button.pack(side="left", padx=(0, 6))
        self.report_button = ModernButton(result_buttons, "VIEW NOTES",
                                          self.open_conversion_notes,
                                          variant="quiet", width=106,
                                          height=38, font_size=7,
                                          bg="#10241F")
        self.report_button.pack(side="left")

    def _build_footer(self, parent):
        footer = tk.Frame(parent, bg=BG, height=48)
        footer.pack(fill="x", side="bottom")
        footer.pack_propagate(False)
        tk.Frame(footer, bg=BORDER, height=1).pack(fill="x", pady=(0, 8))
        left = tk.Label(footer, text="SYNCFORGE BETA  •  PLURALEYES → EDIUS 9",
                        bg=BG, fg=SUBTLE, font=(FONT, 7, "bold"))
        left.pack(side="left", anchor="w")
        right = tk.Frame(footer, bg=BG)
        right.pack(side="right", anchor="e")
        tk.Label(right, text="ساخته شده توسط محمد ایرانی",
                 bg=BG, fg="#C9D1D9", font=(FONT, 8, "bold"),
                 justify="right", anchor="e").pack(side="right", padx=(8, 0))
        tk.Label(right, text="09305058213", bg=BG, fg=ORANGE_LIGHT,
                 font=(FONT, 8, "bold")).pack(side="right", padx=(8, 0))
        tk.Label(right, text="•", bg=BG, fg=CYAN,
                 font=(FONT, 10, "bold")).pack(side="right")

    def _build_splash(self):
        self.splash = tk.Toplevel(self)
        self.splash.overrideredirect(True)
        self.splash.configure(bg=BG)
        try:
            self.splash.attributes("-topmost", True)
        except tk.TclError:
            pass
        width, height = 620, 690
        x = max(0, (self.winfo_screenwidth() - width) // 2)
        y = max(0, (self.winfo_screenheight() - height) // 2)
        self.splash.geometry(f"{width}x{height}+{x}+{y}")
        self.splash_canvas = tk.Canvas(self.splash, width=width, height=height,
                                       bg=BG, highlightthickness=0)
        self.splash_canvas.pack(fill="both", expand=True)
        c = self.splash_canvas
        rounded_rect(c, 9, 9, width - 9, height - 9, 26,
                     fill=SURFACE, outline="#20303D", width=1)
        # Abstract colourful facets echoing the EDIUS X poster, kept subtle.
        facets = [
            ([11, 60, 84, 33, 42, 122], "#1A6670"),
            ([11, 136, 102, 92, 49, 174], "#1D4B73"),
            ([12, 218, 95, 172, 47, 272], "#60406A"),
            ([611, 67, 548, 34, 587, 127], "#704224"),
            ([612, 177, 529, 131, 582, 241], "#235F63"),
            ([612, 269, 533, 229, 592, 323], "#704168"),
        ]
        for points, color in facets:
            c.create_polygon(*points, fill=color, outline="")
        c.create_oval(214, 93, 406, 285, outline="#1A3039", width=2)
        c.create_oval(226, 105, 394, 273, outline="#1A272D", width=1)
        c.create_text(width / 2, 49, text="SYNCFORGE  •  DESKTOP",
                      fill="#AFC0CC", font=(FONT, 9, "bold"))
        c.create_text(width / 2, 78, text="A BETTER WAY TO MOVE A SYNCED TIMELINE",
                      fill=CYAN, font=(FONT, 7, "bold"))
        try:
            self.splash_logo_image = tk.PhotoImage(
                master=self, file=str(resource_path("assets/mamad-logo-splash.gif")),
                format="gif -index 0"
            )
        except tk.TclError:
            self.splash_logo_image = self.main_logo
        self.splash_logo_item = c.create_image(width / 2, 190,
                                               image=self.splash_logo_image)
        c.create_text(width / 2, 340, text="SYNCFORGE",
                      fill=TEXT, font=(FONT, 27, "bold"))
        c.create_text(width / 2, 370, text="PLURALEYES  →  EDIUS",
                      fill=ORANGE_LIGHT, font=(FONT, 10, "bold"))
        c.create_text(width / 2, 397,
                      text="Preparing your timeline workspace  •  آماده‌سازی",
                      fill=MUTED, font=(FONT, 8))

        # The source brands slide toward each other as the progress completes.
        rounded_rect(c, 91, 421, 250, 505, 11, fill="#F8F9FA", outline="")
        rounded_rect(c, 370, 421, 529, 505, 11, fill="#050607", outline="#303840")
        self.splash_left_brand = c.create_image(170, 463, image=self.pluraleyes_logo)
        self.splash_right_brand = c.create_image(450, 463, image=self.edius_logo)
        c.create_line(258, 462, 362, 462, fill="#31424D", width=3, capstyle="round")
        self.splash_flow_dot = c.create_oval(298, 457, 312, 471,
                                             fill=YELLOW, outline="#FFF0A8")
        c.create_text(170, 517, text="PLURALEYES XML", fill=MUTED,
                      font=(FONT, 7, "bold"))
        c.create_text(450, 517, text="EDIUS EZP", fill=MUTED,
                      font=(FONT, 7, "bold"))

        self.splash_progress = tk.Canvas(self.splash, width=430, height=18,
                                         bg=SURFACE, highlightthickness=0)
        c.create_window(width / 2, 556, window=self.splash_progress,
                        width=430, height=18)
        self._render_splash_progress(0)
        self.splash_percent = c.create_text(width / 2, 583, text="0%",
                                            fill="#D6E1E7", font=(FONT, 9, "bold"))
        self.splash_status = c.create_text(width / 2, 607, text="LOADING INTERFACE",
                                           fill=SUBTLE, font=(FONT, 7, "bold"))
        c.create_line(145, 637, 475, 637, fill="#293641", width=1)
        c.create_text(width / 2, 655,
                      text="ساخته شده توسط محمد ایرانی  •  09305058213",
                      fill="#C7D1D8", font=(FONT, 8, "bold"))
        self.splash_start = time.perf_counter()
        self.logo_frames_ready = False
        self.splash.update_idletasks()

    def _load_animated_logo(self):
        path = resource_path("assets/mamad-logo-splash.gif")
        frames = []
        # The bundled intro asset is a three-second, 60-frame GIF. If a Tk
        # build lacks indexed-GIF support, fall back cleanly to the PNG logo.
        for index in range(60):
            try:
                frame = tk.PhotoImage(master=self, file=str(path),
                                      format=f"gif -index {index}")
            except tk.TclError:
                break
            frames.append(frame)
        if frames:
            self.logo_frames = frames
            self.splash_logo_image = frames[0]
            self.splash_canvas.itemconfigure(self.splash_logo_item,
                                             image=self.splash_logo_image)
        else:
            self.logo_frames = [self.splash_logo_image]
        self.logo_frames_ready = True

    def _render_splash_progress(self, value):
        draw_progress(self.splash_progress, value,
                      track="#26343D", start=CYAN, end=ORANGE)

    def _splash_tick(self):
        if not self.splash.winfo_exists():
            return
        elapsed = max(0.0, time.perf_counter() - self.splash_start)
        progress = min(1.0, elapsed / self.SPLASH_SECONDS)
        ease = 1 - (1 - progress) ** 3
        if self.logo_frames:
            index = min(len(self.logo_frames) - 1,
                        int(progress * max(0, len(self.logo_frames) - 1)))
            if self.splash_logo_image is not self.logo_frames[index]:
                self.splash_logo_image = self.logo_frames[index]
                self.splash_canvas.itemconfigure(self.splash_logo_item,
                                                 image=self.splash_logo_image)
        self._render_splash_progress(progress)
        self.splash_canvas.itemconfigure(self.splash_percent,
                                         text=f"{round(progress * 100):d}%")
        if progress < 0.34:
            status = "LOADING BRAND ASSETS"
        elif progress < 0.68:
            status = "PREPARING TIMELINE ENGINE"
        elif progress < 1:
            status = "ALMOST READY"
        else:
            status = "READY"
        self.splash_canvas.itemconfigure(self.splash_status, text=status)
        self.splash_canvas.coords(self.splash_left_brand,
                                  170 - (1 - ease) * 22, 463)
        self.splash_canvas.coords(self.splash_right_brand,
                                  450 + (1 - ease) * 22, 463)
        dot_x = 258 + ((elapsed * 95) % 104)
        self.splash_canvas.coords(self.splash_flow_dot,
                                  dot_x - 7, 455, dot_x + 7, 469)
        if progress >= 1.0 and self.logo_frames_ready:
            self.after(80, self._finish_splash)
            return
        self.after(28, self._splash_tick)

    def _finish_splash(self):
        if not self.splash.winfo_exists():
            return
        try:
            self.splash.destroy()
        except tk.TclError:
            pass
        try:
            self.attributes("-alpha", 0.0)
            self._alpha_supported = True
        except tk.TclError:
            self._alpha_supported = False
        self.deiconify()
        self.lift()
        if self._alpha_supported:
            self._fade_main(0.0)
        else:
            self.focus_force()

    def _fade_main(self, value):
        value = min(1.0, value + 0.12)
        try:
            self.attributes("-alpha", value)
        except tk.TclError:
            self.focus_force()
            return
        if value < 1:
            self.after(18, lambda: self._fade_main(value))
        else:
            self.focus_force()

    def _animate_flow(self):
        if not self.winfo_exists():
            return
        self.flow_phase = (self.flow_phase + 0.025) % 1.0
        x = 158 + self.flow_phase * 84
        try:
            self.flow_canvas.coords(self.flow_dot, x - 5, 54, x + 5, 64)
        except tk.TclError:
            return
        self.after(45, self._animate_flow)

    def _render_progress(self):
        if hasattr(self, "progress_canvas"):
            draw_progress(self.progress_canvas, self.progress_value,
                          track="#25323D", start=CYAN, end=ORANGE)

    def _set_progress(self, value):
        self.progress_target = max(0.0, min(1.0, value))
        if not self.progress_animation_running:
            self.progress_animation_running = True
            self._animate_progress()

    def _animate_progress(self):
        diff = self.progress_target - self.progress_value
        if abs(diff) < 0.005:
            self.progress_value = self.progress_target
            self._render_progress()
            self.progress_animation_running = False
            return
        self.progress_value += diff * 0.24
        self._render_progress()
        self.after(16, self._animate_progress)

    def _spin(self):
        if not self.busy:
            self.spinner.itemconfigure(self.spinner_arc, state="hidden")
            return
        self.spinner.itemconfigure(self.spinner_arc, state="normal",
                                   start=self.spinner_angle)
        self.spinner_angle = (self.spinner_angle + 24) % 360
        self.after(40, self._spin)

    def choose_input(self):
        path = filedialog.askopenfilename(
            parent=self, title="Select PluralEyes XML",
            filetypes=[("PluralEyes XML", "*.xml"), ("All files", "*.*")]
        )
        if not path:
            return
        self.input_path.set(path)
        p = Path(path)
        try:
            size = self._format_size(p.stat().st_size)
        except OSError:
            size = "XML"
        self.input_hint.set(f"SOURCE READY  •  {p.name}  •  {size}")
        if not self.output_path.get().strip():
            self.output_path.set(str(p.with_name(p.stem + "_EDIUS.ezp")))
            self.output_hint.set("Suggested output path  •  review or change before building")
        if hasattr(self, "result_banner"):
            self.result_banner.pack_forget()
        self._set_status("XML selected — choose an output location, then build.", CYAN)

    def choose_output(self):
        initial = self.output_path.get().strip()
        initial_dir = str(Path(initial).parent) if initial else None
        initial_file = Path(initial).name if initial else "Synced_Sequence.ezp"
        path = filedialog.asksaveasfilename(
            parent=self, title="Save EDIUS project", defaultextension=".ezp",
            initialdir=initial_dir, initialfile=initial_file,
            filetypes=[("EDIUS project", "*.ezp")]
        )
        if path:
            self.output_path.set(path)
            self.output_hint.set(f"OUTPUT  •  {Path(path).name}")

    @staticmethod
    def _format_size(value: int) -> str:
        if value < 1024 * 1024:
            return f"{value / 1024:.0f} KB"
        return f"{value / (1024 * 1024):.1f} MB"

    def _set_status(self, text: str, color=MUTED):
        self.status_label.configure(text=text, fg=color)

    def start(self):
        if self.busy:
            return
        source = self.input_path.get().strip()
        destination = self.output_path.get().strip()
        if not source:
            self._show_dialog("XML required", "Choose a PluralEyes XML file first.", "warning")
            return
        if not destination:
            self._show_dialog("Output required", "Choose where to save the EDIUS project.", "warning")
            return
        src = Path(source)
        out = Path(destination)
        if not src.is_file():
            self._show_dialog("XML not found", f"The selected XML file does not exist:\n{src}", "error")
            return
        try:
            if src.resolve() == out.resolve():
                self._show_dialog("Choose a different output",
                                  "The XML input and EZP output must be different files.", "warning")
                return
        except OSError:
            pass
        if out.suffix.lower() != ".ezp":
            self._show_dialog("Invalid output type", "The EDIUS project must use the .ezp extension.", "warning")
            return
        if out.exists() and not self._show_dialog(
                "Replace existing project?",
                f"This file already exists:\n{out}\n\nReplace it with the new project?",
                "warning", yes_no=True):
            return

        self.busy = True
        self.convert_button.set_enabled(False)
        self.help_button.set_enabled(False)
        self.input_entry.configure(state="disabled")
        self.output_entry.configure(state="disabled")
        self.input_browse_button.set_enabled(False)
        self.output_browse_button.set_enabled(False)
        self._set_progress(0.04)
        self._set_status("Reading the PluralEyes timeline…", CYAN)
        self.ready_text.configure(text="WORKING  •  در حال تبدیل", fg="#FFE0C7")
        self.ready_pill.configure(bg="#38271C")
        self.ready_dot.configure(bg="#38271C")
        self.ready_dot.delete("all")
        self.ready_dot.create_oval(1, 1, 9, 9, fill=ORANGE, outline="")
        self._spin()
        self.result_banner.pack_forget()
        thread = threading.Thread(target=self._work, args=(src, out), daemon=True)
        thread.start()

    def _work(self, source: Path, destination: Path):
        try:
            self.events.put(("progress", 0.18, "Parsing XML and checking supported features…"))
            result = read_pluraleyes(source)
            self.events.put(("progress", 0.46, "Mapping every track and preserving timeline gaps…"))
            destination.parent.mkdir(parents=True, exist_ok=True)
            self.events.put(("progress", 0.66, "Writing the EDIUS project structure…"))
            report = export_ezp(result.timeline, destination)
            self.events.put(("progress", 0.9, "Saving conversion notes…"))
            notes_path = Path(str(destination) + ".conversion.txt")
            notes_path.write_text(
                "SyncForge conversion notes\n\n" + "\n".join(result.warnings)
                + "\n\n" + report.text(), encoding="utf-8"
            )
            count = sum(len(track.clips) for track in result.timeline.tracks)
            details = {
                "output": str(destination),
                "notes": str(notes_path),
                "tracks": len(result.timeline.tracks),
                "clips": count,
                "warnings": result.warnings,
            }
            self.events.put(("done", details))
        except Exception as exc:  # report to the UI thread, never swallow the failure
            self.events.put(("error", str(exc)))

    def _poll_events(self):
        if not self.winfo_exists():
            return
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "progress":
                    _, value, message = event
                    self._set_progress(value)
                    self._set_status(message, CYAN)
                elif kind == "done":
                    self._conversion_done(event[1])
                elif kind == "error":
                    self._conversion_failed(event[1])
        except queue.Empty:
            pass
        self.after(60, self._poll_events)

    def _conversion_done(self, data):
        self.busy = False
        self.current_output = Path(data["output"])
        self.convert_button.set_enabled(True)
        self.help_button.set_enabled(True)
        self.input_entry.configure(state="normal")
        self.output_entry.configure(state="normal")
        self.input_browse_button.set_enabled(True)
        self.output_browse_button.set_enabled(True)
        self._set_progress(1.0)
        self._set_status("Project created. Review it in EDIUS before editing.", GREEN)
        self.ready_text.configure(text="COMPLETE  •  آماده", fg="#BDEED9")
        self.ready_pill.configure(bg="#142723")
        self.ready_dot.configure(bg="#142723")
        self.ready_dot.delete("all")
        self.ready_dot.create_oval(1, 1, 9, 9, fill=GREEN, outline="")
        self.result_summary.configure(
            text=f"{data['clips']} timeline clips  •  {data['tracks']} tracks  •  {self.current_output.name}"
        )
        self.result_banner.pack(fill="x", pady=(0, 8))
        warnings = data.get("warnings", [])
        if warnings:
            short = warnings[0]
            self.progress_note.configure(text=short, fg=ORANGE_LIGHT)
        else:
            self.progress_note.configure(
                text="Conversion notes and structural report saved beside the project.", fg=SUBTLE
            )

    def _conversion_failed(self, message):
        self.busy = False
        self.convert_button.set_enabled(True)
        self.help_button.set_enabled(True)
        self.input_entry.configure(state="normal")
        self.output_entry.configure(state="normal")
        self.input_browse_button.set_enabled(True)
        self.output_browse_button.set_enabled(True)
        self._set_status("Conversion could not be completed. See the details.", RED)
        self.ready_text.configure(text="ATTENTION  •  بررسی", fg="#FFD1D3")
        self.ready_pill.configure(bg="#392124")
        self.ready_dot.configure(bg="#392124")
        self.ready_dot.delete("all")
        self.ready_dot.create_oval(1, 1, 9, 9, fill=RED, outline="")
        self._show_dialog("Conversion failed", message, "error")

    def open_output_folder(self):
        if not self.current_output:
            return
        folder = str(self.current_output.parent)
        self._open_path(folder)

    def open_conversion_notes(self):
        if not self.current_output:
            return
        notes = Path(str(self.current_output) + ".conversion.txt")
        if notes.is_file():
            self._open_path(str(notes))

    @staticmethod
    def _open_path(path: str):
        try:
            if os.name == "nt":
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as exc:
            raise RuntimeError(f"Could not open {path}: {exc}") from exc

    def _show_help(self):
        self._show_dialog(
            "About SyncForge",
            "SyncForge converts a supported PluralEyes XML timeline into an EDIUS EZP project.\n\n"
            "The converter preserves clip positions, gaps and unmatched camera sections; it does not perform new synchronization.\n\n"
            "Current beta: 59.94 fps NTSC, 1920×1080, 48 kHz, Windows media paths, up to three video tracks and four paired stereo groups. Effects, transitions and independent mono tracks are not supported.\n\n"
            "Always check relinking, stereo routing and one-frame trim notes in EDIUS.\n\n"
            "ساخته شده توسط محمد ایرانی  •  09305058213",
            "info"
        )

    def _show_dialog(self, title: str, message: str, kind: str = "info",
                     yes_no: bool = False):
        window = tk.Toplevel(self)
        window.title(title)
        window.configure(bg=SURFACE)
        window.resizable(False, False)
        window.transient(self)
        try:
            window.grab_set()
        except tk.TclError:
            pass
        width = 500
        height = 260 if yes_no else 245
        x = self.winfo_rootx() + max(0, (self.winfo_width() - width) // 2)
        y = self.winfo_rooty() + max(0, (self.winfo_height() - height) // 2)
        window.geometry(f"{width}x{height}+{x}+{y}")
        result = {"value": False}

        accent = RED if kind == "error" else ORANGE if kind == "warning" else CYAN
        header = tk.Frame(window, bg=SURFACE, padx=22, pady=18)
        header.pack(fill="both", expand=True)
        icon = tk.Canvas(header, width=36, height=36, bg=SURFACE,
                         highlightthickness=0)
        icon.pack(side="left", anchor="n", padx=(0, 12))
        icon.create_oval(2, 2, 34, 34, fill=SURFACE_2, outline=accent)
        icon.create_text(18, 18, text="!" if kind != "info" else "i",
                         fill=accent, font=(FONT, 14, "bold"))
        text_col = tk.Frame(header, bg=SURFACE)
        text_col.pack(side="left", fill="both", expand=True)
        tk.Label(text_col, text=title, bg=SURFACE, fg=TEXT,
                 font=(FONT, 12, "bold")).pack(anchor="w", pady=(1, 8))
        tk.Label(text_col, text=message, bg=SURFACE, fg=MUTED,
                 font=(FONT, 9), justify="left", anchor="w",
                 wraplength=398).pack(anchor="w", fill="x")
        buttons = tk.Frame(window, bg=SURFACE, padx=22, pady=12)
        buttons.pack(fill="x")
        answer = lambda value: (result.update(value=value), window.destroy())
        if yes_no:
            ModernButton(buttons, "CANCEL", lambda: answer(False),
                         variant="quiet", width=106, height=40,
                         font_size=8, bg=SURFACE).pack(side="right", padx=(8, 0))
            ModernButton(buttons, "REPLACE", lambda: answer(True),
                         variant="primary", width=120, height=40,
                         font_size=8, bg=SURFACE).pack(side="right")
        else:
            ModernButton(buttons, "GOT IT", lambda: answer(True),
                         variant="primary", width=110, height=40,
                         font_size=8, bg=SURFACE).pack(side="right")
        window.bind("<Escape>", lambda _e: answer(False))
        self.wait_window(window)
        return result["value"]


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
