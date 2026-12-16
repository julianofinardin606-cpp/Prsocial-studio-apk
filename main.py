from __future__ import annotations

import queue
import threading
from datetime import datetime
from typing import List, Optional

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput

from bot_core import (
    MAX_LINKED_ACCOUNTS,
    AccountConfig,
    DashboardStats,
    load_saved_config,
    run_bot_worker,
    save_config,
)

Window.clearcolor = (0.06, 0.08, 0.12, 1)


class CardBox(BoxLayout):
    def __init__(self, bg_color=(0.11, 0.14, 0.20, 1), border_color=(0.20, 0.26, 0.36, 1), radius=12, **kwargs):
        super().__init__(**kwargs)
        self._bg_color = bg_color
        self._border_color = border_color
        self._radius = radius
        with self.canvas.before:
            self._border_c = Color(*self._border_color)
            self._border_rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(self._radius)])
            self._bg_c = Color(*self._bg_color)
            self._bg_rect = RoundedRectangle(
                pos=(self.x + dp(1), self.y + dp(1)),
                size=(max(0, self.width - dp(2)), max(0, self.height - dp(2))),
                radius=[dp(max(1, self._radius - 1))],
            )
        self.bind(pos=self._update_canvas, size=self._update_canvas)

    def set_border_color(self, color) -> None:
        self._border_color = color
        self._border_c.rgba = color

    def _update_canvas(self, *_args) -> None:
        self._border_rect.pos = self.pos
        self._border_rect.size = self.size
        self._bg_rect.pos = (self.x + dp(1), self.y + dp(1))
        self._bg_rect.size = (max(0, self.width - dp(2)), max(0, self.height - dp(2)))


class TopAnimatedBanner(CardBox):
    """Bandeau supérieur avec barre lumineuse animée et texte d'état vivant."""

    def __init__(self, **kwargs):
        super().__init__(
            orientation="vertical",
            size_hint_y=None,
            height=dp(62),
            padding=[0, 0, 0, dp(4)],
            spacing=0,
            bg_color=(0.09, 0.12, 0.18, 1),
            border_color=(0.24, 0.56, 0.96, 1),
            radius=12,
            **kwargs,
        )
        self._progress = 0.0
        self._direction = 1.0
        self._accent_rgba = (0.20, 0.82, 0.88, 1)

        self.anim_track = BoxLayout(size_hint_y=None, height=dp(5))
        with self.anim_track.canvas:
            Color(0.14, 0.19, 0.28, 1)
            self._track_rect = Rectangle(pos=self.anim_track.pos, size=self.anim_track.size)
            self._glow_color = Color(*self._accent_rgba)
            self._glow_rect = RoundedRectangle(
                pos=self.anim_track.pos,
                size=(dp(90), dp(5)),
                radius=[dp(2.5)],
            )
        self.anim_track.bind(pos=self._sync_track, size=self._sync_track)

        self.content_row = BoxLayout(orientation="horizontal", padding=[dp(14), dp(4)], spacing=dp(8))
        self.lbl_pulse = Label(
            text="◆",
            font_size="14sp",
            size_hint_x=None,
            width=dp(22),
            color=self._accent_rgba,
        )
        self.lbl_brand = Label(
            text="PR.SOCIAL STUDIO  [b]• MULTI-COMPTE (MAX 500)[/b]",
            markup=True,
            font_size="15sp",
            color=(0.94, 0.96, 1.0, 1),
            halign="left",
            valign="middle",
        )
        self.lbl_brand.bind(size=lambda inst, val: setattr(inst, "text_size", val))

        self.lbl_status_badge = Label(
            text="PRÊT",
            font_size="12sp",
            bold=True,
            size_hint_x=None,
            width=dp(115),
            color=(0.18, 0.85, 0.62, 1),
        )

        self.content_row.add_widget(self.lbl_pulse)
        self.content_row.add_widget(self.lbl_brand)
        self.content_row.add_widget(self.lbl_status_badge)

        self.add_widget(self.anim_track)
        self.add_widget(self.content_row)

        Clock.schedule_interval(self._step_animation, 1 / 30)

    def set_theme_accent(self, rgba, badge_text: str) -> None:
        self._accent_rgba = rgba
        self._glow_color.rgba = rgba
        self.lbl_pulse.color = rgba
        self.lbl_status_badge.text = badge_text.upper()
        self.lbl_status_badge.color = rgba
        self.set_border_color(rgba)

    def _sync_track(self, *_args) -> None:
        self._track_rect.pos = self.anim_track.pos
        self._track_rect.size = self.anim_track.size
        self._update_glow_pos()

    def _update_glow_pos(self) -> None:
        bar_w = min(dp(110), max(dp(40), self.anim_track.width * 0.24))
        travel = max(0.0, self.anim_track.width - bar_w)
        x_pos = self.anim_track.x + travel * self._progress
        self._glow_rect.pos = (x_pos, self.anim_track.y)
        self._glow_rect.size = (bar_w, self.anim_track.height)

    def _step_animation(self, dt: float) -> None:
        speed = 0.75 if self.lbl_status_badge.text == "ACTIF" else 0.35
        self._progress += self._direction * speed * dt
        if self._progress >= 1.0:
            self._progress = 1.0
            self._direction = -1.0
        elif self._progress <= 0.0:
            self._progress = 0.0
            self._direction = 1.0

        pulse_alpha = 0.45 + 0.55 * abs((self._progress * 2.0) - 1.0)
        r, g, b, _ = self._accent_rgba
        self.lbl_pulse.color = (r, g, b, pulse_alpha)
        self._update_glow_pos()


class StatTile(CardBox):
    def __init__(self, title: str, initial_value: str, accent_color=(0.16, 0.78, 0.56, 1), **kwargs):
        super().__init__(
            orientation="vertical",
            padding=[dp(10), dp(8)],
            spacing=dp(2),
            bg_color=(0.12, 0.16, 0.23, 1),
            border_color=accent_color,
            radius=10,
            **kwargs,
        )
        self.lbl_title = Label(
            text=title.upper(),
            font_size="11sp",
            bold=True,
            color=(0.65, 0.72, 0.82, 1),
            halign="left",
            valign="middle",
        )
        self.lbl_title.bind(size=lambda inst, val: setattr(inst, "text_size", val))

        self.lbl_value = Label(
            text=initial_value,
            font_size="15sp",
            bold=True,
            color=accent_color,
            halign="left",
            valign="middle",
        )
        self.lbl_value.bind(size=lambda inst, val: setattr(inst, "text_size", val))

        self.add_widget(self.lbl_title)
        self.add_widget(self.lbl_value)

    def set_value(self, value: str) -> None:
        self.lbl_value.text = value


class PrSocialApp(App):
    title = "PR.SOCIAL Studio — Jusqu'à 500 Comptes"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.stop_event = threading.Event()
        self.worker_thread: Optional[threading.Thread] = None
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.stats_queue: queue.Queue[DashboardStats] = queue.Queue()
        self.accounts: List[AccountConfig] = []

    def build(self):
        saved_token, saved_accounts = load_saved_config()
        self.accounts = saved_accounts

        root = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))

        self.header = TopAnimatedBanner()
        root.add_widget(self.header)

        dash_grid = GridLayout(cols=4, rows=2, spacing=dp(8), size_hint_y=None, height=dp(136))
        self.tile_pace = StatTile("Rythme (15/H)", "L:0/15 · F:0/15", (1.0, 0.52, 0.18, 1))
        self.tile_stream = StatTile("Flux Moteur", "PRÊT", (0.12, 0.92, 0.85, 1))
        self.tile_tasks = StatTile("Tâches faites", "0", (0.32, 0.68, 0.98, 1))
        self.tile_accounts = StatTile(
            "Comptes liés",
            f"{len(self.accounts)}/{MAX_LINKED_ACCOUNTS}",
            (0.72, 0.45, 0.98, 1),
        )
        self.tile_likes = StatTile("Likes (15/h)", "0", (0.95, 0.38, 0.56, 1))
        self.tile_follows = StatTile("Follows (15/h)", "0", (0.20, 0.82, 0.88, 1))
        self.tile_mode = StatTile("Limite comptes", "500 MAX", (0.55, 0.82, 0.30, 1))
        self.tile_state = StatTile("État moteur", "Inactif", (0.75, 0.80, 0.88, 1))

        for tile in (
            self.tile_pace,
            self.tile_stream,
            self.tile_tasks,
            self.tile_accounts,
            self.tile_likes,
            self.tile_follows,
            self.tile_mode,
            self.tile_state,
        ):
            dash_grid.add_widget(tile)
        root.add_widget(dash_grid)

        key_card = CardBox(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(52),
            padding=[dp(10), dp(6)],
            spacing=dp(8),
        )
        key_card.add_widget(
            Label(
                text="Clé PR.SOCIAL :",
                size_hint_x=None,
                width=dp(120),
                font_size="13sp",
                bold=True,
                color=(0.85, 0.90, 0.96, 1),
            )
        )
        self.input_token = TextInput(
            text=saved_token,
            hint_text="Entre ta clé / token PR.SOCIAL ici...",
            password=True,
            multiline=False,
            background_color=(0.07, 0.09, 0.14, 1),
            foreground_color=(1, 1, 1, 1),
            cursor_color=(0.20, 0.82, 0.88, 1),
        )
        btn_toggle_token = Button(
            text="Voir/Masquer",
            size_hint_x=None,
            width=dp(105),
            background_normal="",
            background_color=(0.18, 0.24, 0.34, 1),
        )
        btn_toggle_token.bind(on_release=self._toggle_token_visibility)
        key_card.add_widget(self.input_token)
        key_card.add_widget(btn_toggle_token)
        root.add_widget(key_card)

        add_card = CardBox(
            orientation="vertical",
            size_hint_y=None,
            height=dp(96),
            padding=[dp(10), dp(8)],
            spacing=dp(6),
        )
        top_row = BoxLayout(spacing=dp(6), size_hint_y=None, height=dp(38))
        self.input_ig_user = TextInput(
            hint_text="E-mail, téléphone ou login IG",
            multiline=False,
            background_color=(0.07, 0.09, 0.14, 1),
            foreground_color=(1, 1, 1, 1),
        )
        self.spinner_auth = Spinner(
            text="credentials",
            values=("credentials", "sessionid"),
            size_hint_x=None,
            width=dp(125),
            background_normal="",
            background_color=(0.18, 0.24, 0.34, 1),
        )
        self.input_ig_secret = TextInput(
            hint_text="Mot de passe IG (ou sessionid)",
            password=True,
            multiline=False,
            background_color=(0.07, 0.09, 0.14, 1),
            foreground_color=(1, 1, 1, 1),
        )
        btn_add_acc = Button(
            text="+ Ajouter",
            size_hint_x=None,
            width=dp(105),
            bold=True,
            background_normal="",
            background_color=(0.16, 0.65, 0.45, 1),
        )
        btn_add_acc.bind(on_release=self.on_add_account)

        top_row.add_widget(self.input_ig_user)
        top_row.add_widget(self.spinner_auth)
        top_row.add_widget(self.input_ig_secret)
        top_row.add_widget(btn_add_acc)
        add_card.add_widget(top_row)

        bot_row = BoxLayout(spacing=dp(8), size_hint_y=None, height=dp(32))
        self.lbl_accounts_list = Label(
            text=self._format_accounts_summary(),
            font_size="12sp",
            color=(0.72, 0.80, 0.90, 1),
            halign="left",
            valign="middle",
        )
        self.lbl_accounts_list.bind(size=lambda inst, val: setattr(inst, "text_size", val))

        btn_clear_acc = Button(
            text="Vider comptes",
            size_hint_x=None,
            width=dp(115),
            font_size="12sp",
            background_normal="",
            background_color=(0.45, 0.18, 0.22, 1),
        )
        btn_clear_acc.bind(on_release=self.on_clear_accounts)
        bot_row.add_widget(self.lbl_accounts_list)
        bot_row.add_widget(btn_clear_acc)
        add_card.add_widget(bot_row)
        root.add_widget(add_card)

        ctrl_row = BoxLayout(spacing=dp(8), size_hint_y=None, height=dp(44))
        self.btn_start = Button(
            text="DÉMARRER",
            bold=True,
            background_normal="",
            background_color=(0.14, 0.72, 0.48, 1),
        )
        self.btn_start.bind(on_release=self.on_start)

        self.btn_stop = Button(
            text="ARRÊTER",
            bold=True,
            disabled=True,
            background_normal="",
            background_color=(0.78, 0.24, 0.28, 1),
        )
        self.btn_stop.bind(on_release=self.on_stop)

        self.btn_save = Button(
            text="SAUVEGARDER",
            bold=True,
            background_normal="",
            background_color=(0.20, 0.46, 0.82, 1),
        )
        self.btn_save.bind(on_release=lambda *_a: self._persist_config(notify=True))

        self.btn_clear_logs = Button(
            text="EFFACER LOGS",
            bold=True,
            background_normal="",
            background_color=(0.24, 0.28, 0.36, 1),
        )
        self.btn_clear_logs.bind(on_release=self.on_clear_logs)

        ctrl_row.add_widget(self.btn_start)
        ctrl_row.add_widget(self.btn_stop)
        ctrl_row.add_widget(self.btn_save)
        ctrl_row.add_widget(self.btn_clear_logs)
        root.add_widget(ctrl_row)

        log_card = CardBox(orientation="vertical", padding=[dp(8), dp(8)])
        scroll = ScrollView(do_scroll_x=False)
        self.lbl_logs = Label(
            text="[INFO] Prêt. Ajoute tes comptes IG (e-mail, tél. ou login, max 500), saisis ta clé et clique sur DÉMARRER.",
            font_size="12sp",
            color=(0.82, 0.88, 0.96, 1),
            size_hint_y=None,
            halign="left",
            valign="top",
        )
        self.lbl_logs.bind(width=lambda inst, w: setattr(inst, "text_size", (w, None)))
        self.lbl_logs.bind(texture_size=lambda inst, sz: setattr(inst, "height", sz[1] + dp(12)))
        scroll.add_widget(self.lbl_logs)
        log_card.add_widget(scroll)
        root.add_widget(log_card)

        Clock.schedule_interval(self._poll_queues, 0.1)
        return root

    def _apply_status_color(self, status_text: str) -> None:
        up = status_text.upper()
        if "COURS" in up or "ACTIF" in up:
            self.header.set_theme_accent((0.18, 0.85, 0.62, 1), status_text)
        elif "ARRÊT" in up or "STOP" in up:
            self.header.set_theme_accent((0.96, 0.72, 0.20, 1), status_text)
        elif "ERREUR" in up or "MANQUANTE" in up or "ÉCHEC" in up or "CRASH" in up:
            self.header.set_theme_accent((0.92, 0.30, 0.36, 1), status_text)
        else:
            self.header.set_theme_accent((0.24, 0.68, 0.98, 1), status_text)

    def _toggle_token_visibility(self, *_args) -> None:
        self.input_token.password = not self.input_token.password

    def _format_accounts_summary(self) -> str:
        if not self.accounts:
            return f"Comptes liés : 0/{MAX_LINKED_ACCOUNTS} — Aucun compte ajouté."
        preview = ", ".join(a.label for a in self.accounts[:8])
        extra = f" (+{len(self.accounts) - 8} autres)" if len(self.accounts) > 8 else ""
        return f"Comptes liés ({len(self.accounts)}/{MAX_LINKED_ACCOUNTS}) : {preview}{extra}"

    def _persist_config(self, notify: bool = False) -> None:
        save_config(self.input_token.text, self.accounts)
        self.tile_accounts.set_value(f"{len(self.accounts)}/{MAX_LINKED_ACCOUNTS}")
        self.lbl_accounts_list.text = self._format_accounts_summary()
        if notify:
            self.append_log("[CONFIG] Configuration sauvegardée localement.")

    def on_add_account(self, *_args) -> None:
        if len(self.accounts) >= MAX_LINKED_ACCOUNTS:
            self.append_log(f"[LIMITE] Maximum de {MAX_LINKED_ACCOUNTS} comptes liés atteint.")
            return

        login_val = self.input_ig_user.text.strip()
        secret = self.input_ig_secret.text.strip()
        mode = self.spinner_auth.text.strip()

        if not login_val or not secret:
            self.append_log("[ERREUR] Renseigne l'e-mail, téléphone ou login IG et le mot de passe (ou sessionid).")
            return

        for idx, existing in enumerate(self.accounts):
            if existing.login_id.lower() == login_val.lower():
                self.accounts[idx] = AccountConfig(
                    login_id=login_val,
                    auth_mode=mode,
                    password=secret if mode == "credentials" else existing.password,
                    sessionid=secret if mode == "sessionid" else existing.sessionid,
                    display_name=existing.display_name,
                    enabled=True,
                )
                self.input_ig_user.text = ""
                self.input_ig_secret.text = ""
                self._persist_config()
                self.append_log(f"[COMPTE] Identifiant {login_val} mis à jour.")
                return

        self.accounts.append(
            AccountConfig(
                login_id=login_val,
                auth_mode=mode,
                password=secret if mode == "credentials" else "",
                sessionid=secret if mode == "sessionid" else "",
                display_name="",
                enabled=True,
            )
        )
        self.input_ig_user.text = ""
        self.input_ig_secret.text = ""
        self._persist_config()
        self.append_log(f"[COMPTE] {login_val} ajouté ({len(self.accounts)}/{MAX_LINKED_ACCOUNTS}).")

    def on_clear_accounts(self, *_args) -> None:
        self.accounts.clear()
        self._persist_config()
        self.append_log("[COMPTE] Liste des comptes vidée.")

    def append_log(self, msg: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_queue.put(f"[{stamp}] {msg}")

    def _on_worker_stats(self, stats: DashboardStats) -> None:
        self.stats_queue.put(stats)

    def _poll_queues(self, _dt: float) -> None:
        logs_added = False
        lines = []
        while not self.log_queue.empty():
            lines.append(self.log_queue.get_nowait())
            logs_added = True

        if logs_added:
            current = self.lbl_logs.text
            merged = (current + "\n" + "\n".join(lines)) if current else "\n".join(lines)
            kept = merged.splitlines()[-400:]
            self.lbl_logs.text = "\n".join(kept)

        while not self.stats_queue.empty():
            st = self.stats_queue.get_nowait()
            self.tile_pace.set_value(f"L:{st.likes_count}/15 · F:{st.follows_count}/15")
            self.tile_stream.set_value(st.status_text.upper())
            self.tile_tasks.set_value(str(st.tasks_completed))
            self.tile_accounts.set_value(f"{st.linked_accounts}/{MAX_LINKED_ACCOUNTS}")
            self.tile_likes.set_value(str(st.likes_count))
            self.tile_follows.set_value(str(st.follows_count))
            self.tile_state.set_value(st.status_text)
            self._apply_status_color(st.status_text)

    def on_start(self, *_args) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            return
        self._persist_config()
        self.stop_event.clear()
        self.btn_start.disabled = True
        self.btn_stop.disabled = False
        self._apply_status_color("ACTIF")

        self.worker_thread = threading.Thread(
            target=run_bot_worker,
            args=(
                self.input_token.text,
                list(self.accounts),
                self.stop_event,
                self.append_log,
                self._on_worker_stats,
                self._on_worker_finished,
            ),
            daemon=True,
        )
        self.worker_thread.start()

    def on_stop(self, *_args) -> None:
        self.stop_event.set()
        self._apply_status_color("ARRÊT...")
        self.append_log("[STOP] Demande d'arrêt envoyée...")

    def on_clear_logs(self, *_args) -> None:
        self.lbl_logs.text = ""

    def _on_worker_finished(self) -> None:
        def _reset(_dt: float) -> None:
            self.btn_start.disabled = False
            self.btn_stop.disabled = True

        Clock.schedule_once(_reset, 0)


if __name__ == "__main__":
    PrSocialApp().run()