#!/usr/bin/env python3
import threading
import time
import os
import csv
import json
import sys
import pwd
import subprocess
import shutil
import wave
import signal
from collections import deque
import tkinter as tk
from tkinter import filedialog, messagebox

import gpiod
import gpiod.line as line


# -------------------------------------------------
# Paths
# -------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IMAGE_PATH = os.path.join(BASE_DIR, "radiation.png")
SETTINGS_PATH = os.path.join(BASE_DIR, "settings.json")
ALARM_WAV_PATH = os.path.join(BASE_DIR, "alarm.wav")


class RadiationGUI:
    def __init__(self, gpio_chip="gpiochip0", gpio_line=21):
        self.gpio_chip = gpio_chip
        self.gpio_line = self.load_settings(default=gpio_line)
        self.coefficient = self.load_coefficient()

        self.default_resolution = self.load_resolution()
        self.display_mode = self.load_display_mode()
        self.start_at_boot = self.load_start_at_boot()
        self.alarm_threshold = self.load_alarm_threshold()
        self.alarm_enabled = self.load_alarm_enabled()

        self.settings_window = None

        self.root = tk.Tk()
        self.root.title("Radiation Monitor")
        self.root.configure(bg="black")

        self.fullscreen = (self.display_mode == "Fullscreen")
        self.windowed_geometry = self.default_resolution

        self.set_fullscreen(self.fullscreen)

        self.root.bind("<Escape>", self.toggle_fullscreen)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.total_dose_usv = 0.0
        self.last_update_time = time.time()

        # -----------------------------
        # Touch-friendly UI sizing
        # -----------------------------
        self.TOUCH_BTN_FONT = ("Helvetica", 14, "bold")
        self.TOUCH_LABEL_FONT = ("Helvetica", 10)
        self.TOUCH_VALUE_FONT = ("Helvetica", 20, "bold")
        self.TOUCH_SMALL_FONT = ("Helvetica", 11)

        self.TOUCH_BTN_PADX = 18
        self.TOUCH_BTN_PADY = 12
        self.TOUCH_BTN_WIDTH = 12   # characters

        self.TOUCH_FIELD_FONT = ("Helvetica", 13)
        self.TOUCH_MENU_WIDTH = 14  # characters
        self.TOUCH_ROW_PADY = 8

        # -----------------------------
        # Alarm state
        # -----------------------------
        self.alarm_active = False
        self.alarm_muted = False
        self._alarm_flash_state = False
        self._alarm_flash_job = None

        self._alarm_last_sound_time = 0.0
        self._alarm_sound_lock = threading.Lock()

        # Track ALL playback processes we start (so Mute/Exit can stop instantly)
        self._alarm_procs = []
        self._alarm_procs_lock = threading.Lock()

        # -----------------------------
        # Apply Start-at-Boot if enabled
        # -----------------------------
        if self.start_at_boot:
            # Best-effort; if it fails we don't block launching
            try:
                self._apply_start_at_boot(True)
            except Exception:
                pass

        # -----------------------------
        # Data
        # -----------------------------
        self.pulses = deque()
        self.lock = threading.Lock()
        self.running = True

        self.total_count = 0
        self.cpm_history = deque(maxlen=60)
        self.usv_history = deque(maxlen=60)
        self.last_minute = int(time.time() // 60)

        # -----------------------------
        # Root layout
        # -----------------------------
        self.root.columnconfigure(0, weight=1)
        self.root.columnconfigure(1, weight=3)
        self.root.columnconfigure(2, weight=1)
        self.root.rowconfigure(0, weight=1)

        # -----------------------------
        # LEFT – Image + Alarm + Buttons
        # -----------------------------
        self.left_frame = tk.Frame(self.root, bg="black")
        self.left_frame.grid(row=0, column=0, sticky="nsew", padx=5)

        self.left_frame.rowconfigure(0, weight=0)
        self.left_frame.rowconfigure(1, weight=1)
        self.left_frame.rowconfigure(2, weight=0)
        self.left_frame.rowconfigure(3, weight=0)
        self.left_frame.rowconfigure(4, weight=0)
        self.left_frame.columnconfigure(0, weight=1)

        self.image_label = tk.Label(self.left_frame, bg="black")
        self.image_label.grid(row=0, column=0, pady=(10, 0))
        self.load_image()

        # Alarm indicator area (center of left column)
        alarm_container = tk.Frame(self.left_frame, bg="black")
        alarm_container.grid(row=1, column=0, sticky="nsew")

        self.alarm_canvas = tk.Canvas(
            alarm_container,
            width=240,
            height=100,
            bg="black",
            highlightthickness=0
        )
        self.alarm_canvas.pack(expand=True)

        self._alarm_rect = self.alarm_canvas.create_rectangle(
            10, 22, 230, 78,
            fill="#404040",
            outline="#606060",
            width=2
        )
        self._alarm_text = self.alarm_canvas.create_text(
            120, 50,
            text="ALARM" if self.alarm_enabled else "ALARM DISABLED",
            fill="#707070",
            font=("Helvetica", 11, "bold")
        )

        # Mute/Unmute button (just above Export CSV)
        self.mute_button = tk.Button(
            self.left_frame,
            text="Mute",
            command=self.toggle_mute,
            font=self.TOUCH_BTN_FONT,
            bg="#202020",
            fg="white",
            activebackground="#404040",
            activeforeground="white",
            relief="raised",
            width=self.TOUCH_BTN_WIDTH,
            padx=self.TOUCH_BTN_PADX,
            pady=self.TOUCH_BTN_PADY
        )
        self.mute_button.grid(row=2, column=0, pady=(8, 8))

        self.export_button = tk.Button(
            self.left_frame,
            text="Export CSV",
            command=self.export_csv,
            font=self.TOUCH_BTN_FONT,
            bg="#202020",
            fg="white",
            activebackground="#404040",
            activeforeground="white",
            relief="raised",
            width=self.TOUCH_BTN_WIDTH,
            padx=self.TOUCH_BTN_PADX,
            pady=self.TOUCH_BTN_PADY
        )
        self.export_button.grid(row=3, column=0, pady=(8, 8))

        self.settings_button = tk.Button(
            self.left_frame,
            text="Settings",
            command=self.open_settings,
            font=self.TOUCH_BTN_FONT,
            bg="#202020",
            fg="white",
            activebackground="#404040",
            activeforeground="white",
            relief="raised",
            width=self.TOUCH_BTN_WIDTH,
            padx=self.TOUCH_BTN_PADX,
            pady=self.TOUCH_BTN_PADY
        )
        self.settings_button.grid(row=4, column=0, pady=(0, 14))

        # --- NEW: match alarm box width to the actual button pixel width ---
        self.root.after(50, self._match_alarm_box_to_buttons)

        # -----------------------------
        # CENTER – Graph
        # -----------------------------
        self.center_frame = tk.Frame(self.root, bg="black")
        self.center_frame.grid(row=0, column=1, sticky="nsew", padx=5)

        self.center_frame.rowconfigure(0, weight=1)
        self.center_frame.rowconfigure(1, weight=0)
        self.center_frame.columnconfigure(0, weight=1)

        self.graph = tk.Canvas(self.center_frame, bg="black", highlightthickness=0)
        self.graph.grid(row=0, column=0, sticky="nsew")
        self.graph.bind("<Configure>", lambda e: self.draw_graph())

        self.graph_label = tk.Label(
            self.center_frame,
            text="Rolling 60-minute window",
            fg="gray",
            bg="black",
            font=self.TOUCH_SMALL_FONT
        )
        self.graph_label.grid(row=1, column=0, pady=(6, 10))

        # -----------------------------
        # RIGHT – Counters
        # -----------------------------
        self.right_frame = tk.Frame(self.root, bg="black")
        self.right_frame.grid(row=0, column=2, sticky="nsew", padx=12)

        label_font = self.TOUCH_LABEL_FONT
        value_font = self.TOUCH_VALUE_FONT

        center_container = tk.Frame(self.right_frame, bg="black")
        center_container.pack(expand=True, fill="both")

        def counter(title):
            frame = tk.Frame(center_container, bg="black")
            tk.Label(frame, text=title, fg="white", bg="black", font=label_font).pack(anchor="w")
            val = tk.Label(frame, text="0", fg="white", bg="black", font=value_font)
            val.pack(anchor="w", pady=(4, 18))
            return frame, val

        tk.Frame(center_container, bg="black").pack(expand=True)

        f1, self.total_label = counter("Total Count")
        f2, self.cpm_label = counter("Counts Per Minute (CPM)")
        f3, self.usv_label = counter("µSv / hr")
        f4, self.mr_label = counter("mR / hr")
        f5, self.dose_label = counter("Total Dose (µSv)")

        for f in (f1, f2, f3, f4, f5):
            f.pack(fill="x", pady=6)

        tk.Frame(center_container, bg="black").pack(expand=True)

        # -----------------------------
        # GPIO
        # -----------------------------
        self._init_gpio(self.gpio_chip, self.gpio_line)
        self.update_ui()

    # ============================================================
    # NEW: Make alarm box match button pixel width
    # ============================================================
    def _match_alarm_box_to_buttons(self):
        # Ensure geometry is calculated
        self.root.update_idletasks()

        btn_w = self.export_button.winfo_width()
        if btn_w <= 1:
            return

        canvas_w = btn_w
        canvas_h = 90

        self.alarm_canvas.config(width=canvas_w, height=canvas_h)

        pad = 10
        top = 20
        bottom = canvas_h - 20

        self.alarm_canvas.coords(self._alarm_rect, pad, top, canvas_w - pad, bottom)
        self.alarm_canvas.coords(self._alarm_text, canvas_w // 2, canvas_h // 2)

    # ============================================================
    # Settings Load / Save
    # ============================================================
    def load_settings(self, default):
        if os.path.exists(SETTINGS_PATH):
            try:
                with open(SETTINGS_PATH, "r") as f:
                    data = json.load(f)
                    self.gpio_chip = data.get("gpio_chip", self.gpio_chip)
                    return data.get("gpio_line", default)
            except Exception:
                pass
        return default

    def load_coefficient(self):
        if os.path.exists(SETTINGS_PATH):
            try:
                with open(SETTINGS_PATH, "r") as f:
                    return json.load(f).get("coefficient", 0.00812)
            except Exception:
                pass
        return 0.00812

    def load_resolution(self):
        if os.path.exists(SETTINGS_PATH):
            try:
                with open(SETTINGS_PATH, "r") as f:
                    return json.load(f).get("default_resolution", "800x480")
            except Exception:
                pass
        return "800x480"

    def load_display_mode(self):
        if os.path.exists(SETTINGS_PATH):
            try:
                with open(SETTINGS_PATH, "r") as f:
                    return json.load(f).get("display_mode", "Windowed")
            except Exception:
                pass
        return "Windowed"

    def load_start_at_boot(self):
        if os.path.exists(SETTINGS_PATH):
            try:
                with open(SETTINGS_PATH, "r") as f:
                    val = json.load(f).get("start_at_boot", "Disabled")
                    return str(val).lower() in ("enabled", "true", "1", "yes")
            except Exception:
                pass
        return False

    def load_alarm_threshold(self):
        if os.path.exists(SETTINGS_PATH):
            try:
                with open(SETTINGS_PATH, "r") as f:
                    val = json.load(f).get("alarm_threshold", 0.0)
                    try:
                        return float(val)
                    except Exception:
                        return 0.0
            except Exception:
                pass
        return 0.0

    def load_alarm_enabled(self):
        if os.path.exists(SETTINGS_PATH):
            try:
                with open(SETTINGS_PATH, "r") as f:
                    val = json.load(f).get("alarm_enabled", "Enabled")
                    return str(val).lower() in ("enabled", "true", "1", "yes")
            except Exception:
                pass
        return True

    def save_settings(self, data):
        with open(SETTINGS_PATH, "w") as f:
            json.dump(data, f)

    # ============================================================
    # Start at Boot (Autostart)
    # ============================================================
    def _get_autostart_home(self) -> str:
        """
        If running via sudo, write the autostart file into the *original* user's home
        (so it runs in their desktop session), not /root.
        """
        if os.geteuid() == 0 and "SUDO_USER" in os.environ and os.environ["SUDO_USER"]:
            try:
                return pwd.getpwnam(os.environ["SUDO_USER"]).pw_dir
            except Exception:
                pass
        return os.path.expanduser("~")

    def _apply_start_at_boot(self, enable: bool):
        """
        Uses desktop autostart (works well on Raspberry Pi OS desktop / LXDE / LXQt).
        Creates/removes: ~/.config/autostart/RadiationMonitor.desktop
        """
        home_dir = self._get_autostart_home()
        autostart_dir = os.path.join(home_dir, ".config", "autostart")
        desktop_file = os.path.join(autostart_dir, "RadiationMonitor.desktop")

        if enable:
            os.makedirs(autostart_dir, exist_ok=True)

            script_path = os.path.abspath(__file__)
            exec_path = f'"{sys.executable}" "{script_path}"'

            content = (
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=Radiation Monitor\n"
                "Comment=Start Radiation Monitor at login\n"
                f"Exec={exec_path}\n"
                "Terminal=false\n"
                "X-GNOME-Autostart-enabled=true\n"
            )

            with open(desktop_file, "w") as f:
                f.write(content)
        else:
            if os.path.exists(desktop_file):
                os.remove(desktop_file)

    # ============================================================
    # Alarm
    # ============================================================
    def _cleanup_alarm_procs(self):
        with self._alarm_procs_lock:
            kept = []
            for p in self._alarm_procs:
                try:
                    if p.poll() is None:
                        kept.append(p)
                except Exception:
                    pass
            self._alarm_procs = kept

    def _kill_proc_group(self, proc, sig):
        try:
            pgid = os.getpgid(proc.pid)
            os.killpg(pgid, sig)
            return True
        except Exception:
            return False

    def _stop_alarm_sound(self):
        # Kill ALL started playback processes immediately (and their groups)
        with self._alarm_procs_lock:
            procs = list(self._alarm_procs)

        for p in procs:
            try:
                if p.poll() is None:
                    # Try to kill the entire process group first
                    killed_group = self._kill_proc_group(p, signal.SIGTERM)
                    if not killed_group:
                        try:
                            p.terminate()
                        except Exception:
                            pass

                    # Escalate if still alive
                    try:
                        p.wait(timeout=0.25)
                    except Exception:
                        killed_group = self._kill_proc_group(p, signal.SIGKILL)
                        if not killed_group:
                            try:
                                p.kill()
                            except Exception:
                                pass
            except Exception:
                pass

        with self._alarm_procs_lock:
            self._alarm_procs = []

    def toggle_mute(self):
        self.alarm_muted = not self.alarm_muted
        self.mute_button.config(text="Unmute" if self.alarm_muted else "Mute")

        # Instant mute: stop sound immediately
        if self.alarm_muted:
            self._stop_alarm_sound()

    def _refresh_alarm_label_text(self):
        self.alarm_canvas.itemconfig(
            self._alarm_text,
            text="ALARM" if self.alarm_enabled else "ALARM DISABLED"
        )

    def _set_alarm_visual(self, active: bool, flash_on: bool):
        if not self.alarm_enabled:
            self.alarm_canvas.itemconfig(self._alarm_rect, fill="#404040", outline="#606060")
            self.alarm_canvas.itemconfig(self._alarm_text, fill="#707070")
            self._refresh_alarm_label_text()
            return

        self._refresh_alarm_label_text()

        if not active:
            self.alarm_canvas.itemconfig(self._alarm_rect, fill="#404040", outline="#606060")
            self.alarm_canvas.itemconfig(self._alarm_text, fill="#707070")
            return

        if flash_on:
            self.alarm_canvas.itemconfig(self._alarm_rect, fill="#ff0000", outline="#ff6666")
            self.alarm_canvas.itemconfig(self._alarm_text, fill="white")
        else:
            self.alarm_canvas.itemconfig(self._alarm_rect, fill="#404040", outline="#606060")
            self.alarm_canvas.itemconfig(self._alarm_text, fill="#707070")

    def _alarm_sound_worker(self):
        try:
            if not os.path.exists(ALARM_WAV_PATH):
                return
            try:
                with wave.open(ALARM_WAV_PATH, "rb") as wf:
                    _ = wf.getparams()
            except Exception:
                return

            # Don’t stack multiple overlapping audio processes
            self._cleanup_alarm_procs()
            with self._alarm_procs_lock:
                for p in self._alarm_procs:
                    try:
                        if p.poll() is None:
                            return
                    except Exception:
                        pass

            # Prefer paplay first (since your aplay fails)
            attempts = []
            if shutil.which("paplay"):
                attempts.append(["paplay", ALARM_WAV_PATH])
            if shutil.which("aplay"):
                attempts.append(["aplay", "-q", ALARM_WAV_PATH])
                attempts.append(["aplay", "-q", "-D", "plughw:0,0", ALARM_WAV_PATH])
                attempts.append(["aplay", "-q", "-D", "plughw:1,0", ALARM_WAV_PATH])

            for cmd in attempts:
                if self.alarm_muted or (not self.alarm_active) or (not self.alarm_enabled):
                    return

                try:
                    # Start in a new process group so we can kill instantly (Linux)
                    p = subprocess.Popen(
                        cmd,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        preexec_fn=os.setsid
                    )
                    with self._alarm_procs_lock:
                        self._alarm_procs.append(p)

                    # If it exits immediately, try next backend
                    time.sleep(0.12)
                    if p.poll() is None:
                        return
                except Exception:
                    continue
        finally:
            try:
                self._alarm_sound_lock.release()
            except Exception:
                pass

    def _play_alarm_sound(self):
        if not self.alarm_enabled or self.alarm_muted:
            return

        now = time.time()
        if now - self._alarm_last_sound_time < 1.0:
            return
        self._alarm_last_sound_time = now

        if not self._alarm_sound_lock.acquire(blocking=False):
            return

        threading.Thread(target=self._alarm_sound_worker, daemon=True).start()

    def _alarm_flash_loop(self):
        if not self.alarm_active:
            self._alarm_flash_job = None
            self._alarm_flash_state = False
            self._set_alarm_visual(False, False)
            return

        self._alarm_flash_state = not self._alarm_flash_state
        self._set_alarm_visual(True, self._alarm_flash_state)

        self._play_alarm_sound()

        self._alarm_flash_job = self.root.after(400, self._alarm_flash_loop)

    def _update_alarm(self, usv_per_hr: float):
        if not self.alarm_enabled:
            if self.alarm_active:
                self.alarm_active = False
                if self._alarm_flash_job is not None:
                    try:
                        self.root.after_cancel(self._alarm_flash_job)
                    except Exception:
                        pass
                    self._alarm_flash_job = None
                self._alarm_flash_state = False
            self._stop_alarm_sound()
            self._set_alarm_visual(False, False)
            return

        threshold = float(self.alarm_threshold) if self.alarm_threshold else 0.0
        should_alarm = (threshold > 0.0) and (usv_per_hr >= threshold)

        if should_alarm and not self.alarm_active:
            self.alarm_active = True
            if self._alarm_flash_job is None:
                self._alarm_flash_loop()

        elif (not should_alarm) and self.alarm_active:
            self.alarm_active = False
            self._set_alarm_visual(False, False)
            if self._alarm_flash_job is not None:
                try:
                    self.root.after_cancel(self._alarm_flash_job)
                except Exception:
                    pass
                self._alarm_flash_job = None
            self._alarm_flash_state = False
            self._stop_alarm_sound()

    # ============================================================
    # Settings Dialog (STYLED TO MATCH ORIGINAL)
    # ============================================================
    def open_settings(self):
        if self.settings_window and self.settings_window.winfo_exists():
            self.settings_window.lift()
            self.settings_window.focus_force()
            return

        was_override = self.root.overrideredirect()
        try:
            was_fullscreen = bool(int(self.root.attributes("-fullscreen")))
        except Exception:
            was_fullscreen = self.fullscreen

        resolution_options = [
            "480x272", "480x320", "640x480", "800x480", "800x600", "1024x600", "1024x768",
            "1280x720", "1280x800", "1366x768", "1440x900",
            "1600x900", "1680x1050",
            "1920x1080", "1920x1200",
            "2560x1440", "3840x2160",
            "480x800", "600x1024", "720x1280", "800x1280"
        ]

        def build_dialog(win):
            container = tk.Frame(win, bg="black")
            container.pack(padx=22, pady=18)

            label_font = self.TOUCH_LABEL_FONT

            def styled_option_menu(parent, variable, values):
                om = tk.OptionMenu(parent, variable, *values)
                om.config(
                    bg="#202020",
                    fg="white",
                    highlightthickness=0,
                    width=self.TOUCH_MENU_WIDTH,
                    font=self.TOUCH_FIELD_FONT
                )
                om["menu"].config(bg="#202020", fg="white", font=self.TOUCH_FIELD_FONT)
                return om

            tk.Label(container, text="GPIO Chip:", fg="white", bg="black",
                     font=label_font).grid(row=0, column=0, sticky="w", padx=(0, 14), pady=self.TOUCH_ROW_PADY)
            chips = [c for c in os.listdir("/dev") if c.startswith("gpiochip")]
            chip_var = tk.StringVar(value=self.gpio_chip)
            styled_option_menu(container, chip_var, chips).grid(row=0, column=1, pady=self.TOUCH_ROW_PADY)

            tk.Label(container, text="GPIO Input Pin:", fg="white", bg="black",
                     font=label_font).grid(row=1, column=0, sticky="w", padx=(0, 14), pady=self.TOUCH_ROW_PADY)
            gpio_var = tk.IntVar(value=self.gpio_line)
            styled_option_menu(container, gpio_var, list(range(2, 28))).grid(row=1, column=1, pady=self.TOUCH_ROW_PADY)

            tk.Label(container, text="Tube Calibration Coefficient:", fg="white", bg="black",
                     font=label_font).grid(row=2, column=0, sticky="w", padx=(0, 14), pady=self.TOUCH_ROW_PADY)
            coef_var = tk.DoubleVar(value=self.coefficient)
            tk.Entry(
                container,
                textvariable=coef_var,
                width=16,
                bg="#202020",
                fg="white",
                font=self.TOUCH_FIELD_FONT,
                relief="sunken"
            ).grid(row=2, column=1, pady=self.TOUCH_ROW_PADY, sticky="w")

            tk.Label(container, text="Default Resolution:", fg="white", bg="black",
                     font=label_font).grid(row=3, column=0, sticky="w", padx=(0, 14), pady=self.TOUCH_ROW_PADY)
            res_var = tk.StringVar(value=self.windowed_geometry)
            styled_option_menu(container, res_var, resolution_options).grid(row=3, column=1, pady=self.TOUCH_ROW_PADY)

            tk.Label(container, text="Display Mode:", fg="white", bg="black",
                     font=label_font).grid(row=4, column=0, sticky="w", padx=(0, 14), pady=self.TOUCH_ROW_PADY)
            mode_var = tk.StringVar(value=self.display_mode)
            styled_option_menu(container, mode_var, ["Windowed", "Fullscreen"]).grid(row=4, column=1, pady=self.TOUCH_ROW_PADY)

            tk.Label(container, text="Start at Boot:", fg="white", bg="black",
                     font=label_font).grid(row=5, column=0, sticky="w", padx=(0, 14), pady=self.TOUCH_ROW_PADY)
            boot_var = tk.StringVar(value="Enabled" if self.start_at_boot else "Disabled")
            styled_option_menu(container, boot_var, ["Disabled", "Enabled"]).grid(row=5, column=1, pady=self.TOUCH_ROW_PADY)

            tk.Label(container, text="Alarm:", fg="white", bg="black",
                     font=label_font).grid(row=6, column=0, sticky="w", padx=(0, 14), pady=self.TOUCH_ROW_PADY)
            alarm_enabled_var = tk.StringVar(value="Enabled" if self.alarm_enabled else "Disabled")
            styled_option_menu(container, alarm_enabled_var, ["Enabled", "Disabled"]).grid(row=6, column=1, pady=self.TOUCH_ROW_PADY)

            tk.Label(container, text="Alarm Threshold (µSv/hr):", fg="white", bg="black",
                     font=label_font).grid(row=7, column=0, sticky="w", padx=(0, 14), pady=self.TOUCH_ROW_PADY)
            alarm_var = tk.StringVar(value=str(self.alarm_threshold if self.alarm_threshold else 0.0))
            tk.Entry(
                container,
                textvariable=alarm_var,
                width=16,
                bg="#202020",
                fg="white",
                font=self.TOUCH_FIELD_FONT,
                relief="sunken"
            ).grid(row=7, column=1, pady=self.TOUCH_ROW_PADY, sticky="w")

            return chip_var, gpio_var, coef_var, res_var, mode_var, boot_var, alarm_var, alarm_enabled_var

        if not was_fullscreen:
            win = self.settings_window = tk.Toplevel(self.root)
            win.title("Settings")
            win.configure(bg="black")
            win.resizable(False, False)

            win.transient(self.root)
            win.grab_set()
            win.attributes("-topmost", True)
            win.after(150, lambda: win.attributes("-topmost", False))
            win.lift()
            win.focus_force()

            chip_var, gpio_var, coef_var, res_var, mode_var, boot_var, alarm_var, alarm_enabled_var = build_dialog(win)

            def save():
                self.gpio_chip = chip_var.get()
                self.gpio_line = gpio_var.get()
                self.coefficient = coef_var.get()
                self.windowed_geometry = res_var.get()

                mode_choice = mode_var.get()
                self.display_mode = "Fullscreen" if mode_choice == "Fullscreen" else "Windowed"

                self.start_at_boot = (boot_var.get() == "Enabled")
                self.alarm_enabled = (alarm_enabled_var.get() == "Enabled")

                try:
                    self.alarm_threshold = float(alarm_var.get())
                    if self.alarm_threshold < 0:
                        self.alarm_threshold = 0.0
                except Exception:
                    self.alarm_threshold = 0.0

                self.save_settings({
                    "gpio_chip": self.gpio_chip,
                    "gpio_line": self.gpio_line,
                    "coefficient": self.coefficient,
                    "default_resolution": self.windowed_geometry,
                    "display_mode": self.display_mode,
                    "start_at_boot": "Enabled" if self.start_at_boot else "Disabled",
                    "alarm_threshold": self.alarm_threshold,
                    "alarm_enabled": "Enabled" if self.alarm_enabled else "Disabled"
                })

                try:
                    self._apply_start_at_boot(self.start_at_boot)
                except Exception:
                    messagebox.showwarning(
                        "Start at Boot",
                        "Could not update Start at Boot automatically.\n\n"
                        "If you're running a desktop session, this usually works.\n"
                        "Otherwise you may need a systemd service.",
                        parent=win
                    )

                self.set_fullscreen(self.display_mode == "Fullscreen")
                if self.display_mode == "Windowed":
                    self.root.geometry(self.windowed_geometry)

                if not self.alarm_enabled:
                    self._stop_alarm_sound()
                self._set_alarm_visual(self.alarm_active, self._alarm_flash_state)

                messagebox.showinfo("Settings Saved", "Settings Saved", parent=win)
                win.destroy()
                self.settings_window = None

            tk.Button(
                win,
                text="Save",
                command=save,
                bg="#202020",
                fg="white",
                width=self.TOUCH_BTN_WIDTH,
                font=self.TOUCH_BTN_FONT,
                padx=self.TOUCH_BTN_PADX,
                pady=self.TOUCH_BTN_PADY
            ).pack(pady=(12, 10))

            def on_close():
                self.settings_window = None
                win.destroy()

            win.protocol("WM_DELETE_WINDOW", on_close)
            return

        try:
            prev_geo = self.root.winfo_geometry()
        except Exception:
            prev_geo = None

        try:
            if was_fullscreen:
                self.root.attributes("-fullscreen", False)
            if was_override:
                self.root.overrideredirect(False)

            self.root.attributes("-topmost", False)
            self.root.update_idletasks()
            self.root.update()

            self.root.withdraw()
            self.root.update_idletasks()
            self.root.update()

            win = self.settings_window = tk.Toplevel(self.root)
            win.title("Settings")
            win.configure(bg="black")
            win.resizable(False, False)

            win.transient(self.root)
            win.grab_set()
            win.attributes("-topmost", True)

            win.update_idletasks()
            win.deiconify()
            win.lift()
            win.focus_force()

            chip_var, gpio_var, coef_var, res_var, mode_var, boot_var, alarm_var, alarm_enabled_var = build_dialog(win)

            def restore_root_to_previous_state():
                try:
                    self.root.deiconify()
                except Exception:
                    pass
                try:
                    if prev_geo:
                        self.root.geometry(prev_geo)
                except Exception:
                    pass
                try:
                    if was_fullscreen:
                        self.root.attributes("-fullscreen", True)
                    if was_override:
                        self.root.overrideredirect(True)
                except Exception:
                    pass
                try:
                    self.root.lift()
                    self.root.focus_force()
                    self.root.update_idletasks()
                except Exception:
                    pass

            def restore_root_after_save():
                try:
                    self.root.deiconify()
                except Exception:
                    pass
                try:
                    self.root.lift()
                    self.root.focus_force()
                    self.root.update_idletasks()
                except Exception:
                    pass

            def save():
                self.gpio_chip = chip_var.get()
                self.gpio_line = gpio_var.get()
                self.coefficient = coef_var.get()
                self.windowed_geometry = res_var.get()

                mode_choice = mode_var.get()
                self.display_mode = "Fullscreen" if mode_choice == "Fullscreen" else "Windowed"

                self.start_at_boot = (boot_var.get() == "Enabled")
                self.alarm_enabled = (alarm_enabled_var.get() == "Enabled")

                try:
                    self.alarm_threshold = float(alarm_var.get())
                    if self.alarm_threshold < 0:
                        self.alarm_threshold = 0.0
                except Exception:
                    self.alarm_threshold = 0.0

                self.save_settings({
                    "gpio_chip": self.gpio_chip,
                    "gpio_line": self.gpio_line,
                    "coefficient": self.coefficient,
                    "default_resolution": self.windowed_geometry,
                    "display_mode": self.display_mode,
                    "start_at_boot": "Enabled" if self.start_at_boot else "Disabled",
                    "alarm_threshold": self.alarm_threshold,
                    "alarm_enabled": "Enabled" if self.alarm_enabled else "Disabled"
                })

                try:
                    self._apply_start_at_boot(self.start_at_boot)
                except Exception:
                    messagebox.showwarning(
                        "Start at Boot",
                        "Could not update Start at Boot automatically.\n\n"
                        "If you're running a desktop session, this usually works.\n"
                        "Otherwise you may need a systemd service.",
                        parent=win
                    )

                restore_root_after_save()

                self.set_fullscreen(self.display_mode == "Fullscreen")
                if self.display_mode == "Windowed":
                    self.root.geometry(self.windowed_geometry)

                if not self.alarm_enabled:
                    self._stop_alarm_sound()
                self._set_alarm_visual(self.alarm_active, self._alarm_flash_state)

                messagebox.showinfo("Settings Saved", "Settings Saved", parent=win)
                win.destroy()
                self.settings_window = None

            tk.Button(
                win,
                text="Save",
                command=save,
                bg="#202020",
                fg="white",
                width=self.TOUCH_BTN_WIDTH,
                font=self.TOUCH_BTN_FONT,
                padx=self.TOUCH_BTN_PADX,
                pady=self.TOUCH_BTN_PADY
            ).pack(pady=(12, 10))

            def on_close():
                self.settings_window = None
                win.destroy()
                restore_root_to_previous_state()

            win.protocol("WM_DELETE_WINDOW", on_close)

        except Exception:
            try:
                self.root.deiconify()
            except Exception:
                pass
            raise

    def set_fullscreen(self, enable):
        self.fullscreen = enable
        if enable:
            self.root.overrideredirect(True)
            self.root.attributes("-fullscreen", True)
        else:
            self.root.attributes("-fullscreen", False)
            self.root.overrideredirect(False)
            self.root.geometry(self.windowed_geometry)

    def toggle_fullscreen(self, event=None):
        self.set_fullscreen(not self.fullscreen)

    # ============================================================
    # CSV Export
    # ============================================================
    def export_csv(self):
        was_override = self.root.overrideredirect()
        try:
            was_fullscreen = bool(int(self.root.attributes("-fullscreen")))
        except Exception:
            was_fullscreen = False

        try:
            prev_geo = self.root.winfo_geometry()
        except Exception:
            prev_geo = None

        dialog_parent = None
        try:
            if was_fullscreen:
                self.root.attributes("-fullscreen", False)
            if was_override:
                self.root.overrideredirect(False)

            self.root.attributes("-topmost", False)
            self.root.update_idletasks()
            self.root.update()

            self.root.withdraw()
            self.root.update_idletasks()
            self.root.update()

            dialog_parent = tk.Toplevel(self.root)
            dialog_parent.withdraw()
            dialog_parent.attributes("-topmost", True)
            dialog_parent.lift()
            dialog_parent.update_idletasks()
            dialog_parent.update()

            default_name = time.strftime("radiation_log_%Y%m%d_%H%M%S.csv")
            filepath = filedialog.asksaveasfilename(
                parent=dialog_parent,
                defaultextension=".csv",
                filetypes=[("CSV files", "*.csv")],
                initialfile=default_name,
                title="Save Radiation Data"
            )
        finally:
            try:
                if dialog_parent is not None and dialog_parent.winfo_exists():
                    dialog_parent.destroy()
            except Exception:
                pass

            try:
                self.root.deiconify()
            except Exception:
                pass

            try:
                if prev_geo and not was_fullscreen:
                    self.root.geometry(prev_geo)
            except Exception:
                pass

            try:
                if was_fullscreen:
                    self.root.attributes("-fullscreen", True)
                if was_override:
                    self.root.overrideredirect(True)
            except Exception:
                pass

            try:
                self.root.lift()
                self.root.focus_force()
                self.root.update_idletasks()
            except Exception:
                pass

        if not filepath:
            return

        base, ext = os.path.splitext(filepath)
        counter = 1
        final_path = filepath
        while os.path.exists(final_path):
            final_path = f"{base}_{counter}{ext}"
            counter += 1

        with self.lock:
            cpm = len(self.pulses)
            usv = cpm * self.coefficient
            mr = usv * 0.1
            total = self.total_count
            dose = self.total_dose_usv

        with open(final_path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                "Timestamp", "CPM", "uSv_per_hr",
                "mR_per_hr", "Total_Count", "Total_Dose_uSv"
            ])
            writer.writerow([
                time.strftime("%Y-%m-%d %H:%M:%S"),
                cpm, f"{usv:.4f}", f"{mr:.4f}",
                total, f"{dose:.4f}"
            ])

        messagebox.showinfo("Export Complete", f"CSV file saved:\n\n{final_path}", parent=self.root)

    # ============================================================
    # GPIO handling
    # ============================================================
    def _init_gpio(self, gpio_chip, gpio_line):
        self.gpio_chip = gpio_chip
        self.gpio_line = gpio_line
        self.gpio_running = True

        self.chip = gpiod.Chip(f"/dev/{gpio_chip}")
        self.settings = gpiod.LineSettings(
            direction=line.Direction.INPUT,
            edge_detection=line.Edge.RISING,
            bias=line.Bias.DISABLED
        )
        self.line = self.chip.request_lines(
            consumer="RadiationMonitor",
            config={gpio_line: self.settings}
        )
        self.gpio_thread = threading.Thread(target=self.gpio_loop, daemon=True)
        self.gpio_thread.start()

    def _reinit_gpio(self, new_chip, new_gpio):
        self.gpio_running = False
        try:
            self.line.release()
            self.chip.close()
        except Exception:
            pass
        time.sleep(0.1)
        self._init_gpio(new_chip, new_gpio)

    def gpio_loop(self):
        while self.gpio_running:
            try:
                if self.line.wait_edge_events(timeout=1.0):
                    for _ in self.line.read_edge_events():
                        with self.lock:
                            self.pulses.append(time.time())
                            self.total_count += 1
            except Exception:
                break

    # ============================================================
    # UI / Graph / Lifecycle
    # ============================================================
    def load_image(self):
        try:
            img = tk.PhotoImage(file=IMAGE_PATH)
            while img.width() > 180 or img.height() > 180:
                img = img.subsample(2, 2)
            self.image = img
            self.image_label.config(image=self.image)
        except Exception:
            self.image_label.config(
                text="Image\nNot Found",
                fg="gray",
                bg="black",
                font=("Helvetica", 12)
            )

    def draw_graph(self):
        self.graph.delete("all")
        w = self.graph.winfo_width()
        h = self.graph.winfo_height()
        if w < 200 or h < 200:
            return

        pl, pr, pt, pb = 50, 50, 20, 40
        grid_color = "#303030"

        self.graph.create_line(pl, pt, pl, h - pb, fill="white")
        self.graph.create_line(w - pr, pt, w - pr, h - pb, fill="white")
        self.graph.create_line(pl, h - pb, w - pr, h - pb, fill="white")

        for i in range(13):
            x = pl + (i / 12) * (w - pl - pr)
            self.graph.create_line(x, pt, x, h - pb, fill=grid_color, dash=(2, 4))
            self.graph.create_text(x, h - pb + 15, text=str(i * 5),
                                   fill="white", font=("Helvetica", 8))

        max_cpm = max(self.cpm_history) if self.cpm_history else 10
        max_cpm = max(max_cpm, 10)
        max_usv = max_cpm * self.coefficient

        for i in range(6):
            y = h - pb - (i / 5) * (h - pt - pb)
            self.graph.create_line(pl, y, w - pr, y, fill=grid_color, dash=(2, 4))
            self.graph.create_text(pl - 8, y, text=str(int(max_cpm * i / 5)),
                                   fill="lime", font=("Helvetica", 8), anchor="e")
            self.graph.create_text(w - pr + 8, y,
                                   text=f"{max_usv * i / 5:.2f}",
                                   fill="cyan", font=("Helvetica", 8), anchor="w")

        if len(self.usv_history) >= 2:
            pts = []
            for i, usv in enumerate(self.usv_history):
                x = pl + (i / 59) * (w - pl - pr)
                y = h - pb - (usv / max_usv) * (h - pt - pb)
                pts.extend((x, y))
            self.graph.create_line(pts, fill="cyan", width=2)

    def update_ui(self):
        now = time.time()
        elapsed = now - self.last_update_time
        self.last_update_time = now

        with self.lock:
            while self.pulses and self.pulses[0] < now - 60:
                self.pulses.popleft()
            cpm = len(self.pulses)
            total = self.total_count

        usv = cpm * self.coefficient
        mr = usv * 0.1
        self.total_dose_usv += usv * (elapsed / 3600.0)

        minute = int(now // 60)
        if minute != self.last_minute:
            self.cpm_history.append(cpm)
            self.usv_history.append(usv)
            self.last_minute = minute
            self.draw_graph()

        self.total_label.config(text=str(total))
        self.cpm_label.config(text=str(cpm))
        self.usv_label.config(text=f"{usv:.3f}")
        self.mr_label.config(text=f"{mr:.4f}")
        self.dose_label.config(text=f"{self.total_dose_usv:.3f}")

        self._update_alarm(usv)

        self.root.after(500, self.update_ui)

    def on_close(self):
        self.running = False
        try:
            self.line.release()
            self.chip.close()
        except Exception:
            pass

        try:
            if self._alarm_flash_job is not None:
                self.root.after_cancel(self._alarm_flash_job)
        except Exception:
            pass

        # Stop sound instantly on exit
        self._stop_alarm_sound()

        self.root.destroy()


def main():
    RadiationGUI().root.mainloop()


if __name__ == "__main__":
    main()

