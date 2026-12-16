from __future__ import annotations

import json
import os
import random
import re
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import requests
from instagrapi import Client

MAX_LINKED_ACCOUNTS = 500
MAX_LIKES_PER_HOUR = 15
LIKE_COOLDOWN_SECONDS = 3600

MAX_FOLLOWS_PER_HOUR = 15
FOLLOW_COOLDOWN_SECONDS = 3600

# Rythme centré autour de ~3 minutes avec variation humaine (2m15s à 4m15s)
MIN_ACTION_DELAY_SEC = 135.0
MAX_ACTION_DELAY_SEC = 255.0

PRIMARY_FOLLOW_BLOCK_UNTIL_UTC = datetime(2026, 12, 17, 8, 0, 0, tzinfo=timezone.utc)

PRSOCIAL_API_BASE = os.getenv("PRSOCIAL_API_URL", "https://api.pr.social/api/v1").rstrip("/")


def _sanitize_key(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", raw.strip().lstrip("@"))
    return cleaned or "compte_ig"


@dataclass
class AccountConfig:
    login_id: str  # E-mail, téléphone ou nom d'utilisateur comme sur Instagram
    auth_mode: str = "credentials"  # "credentials" ou "sessionid"
    password: str = ""
    sessionid: str = ""
    display_name: str = ""
    enabled: bool = True

    @property
    def label(self) -> str:
        if self.display_name:
            return f"@{self.display_name.lstrip('@')}"
        return self.login_id.strip()


@dataclass
class DashboardStats:
    paid_balance: str = "0.00"
    pending_balance: str = "0.00"
    pending_hold_balance: str = "0.00"
    currency: str = "$"
    tasks_completed: int = 0
    likes_count: int = 0
    follows_count: int = 0
    linked_accounts: int = 0
    status_text: str = "En attente"


class AccountRateLimiter:
    def __init__(self) -> None:
        self.like_timestamps: List[float] = []
        self.like_cooldown_until: float = 0.0

        self.follow_timestamps: List[float] = []
        self.follow_cooldown_until: float = 0.0

    def can_like(self, now: float) -> Tuple[bool, int]:
        if now < self.like_cooldown_until:
            return False, int(self.like_cooldown_until - now)

        one_hour_ago = now - 3600.0
        self.like_timestamps = [ts for ts in self.like_timestamps if ts > one_hour_ago]

        if len(self.like_timestamps) >= MAX_LIKES_PER_HOUR:
            self.like_cooldown_until = now + LIKE_COOLDOWN_SECONDS
            return False, LIKE_COOLDOWN_SECONDS

        return True, 0

    def record_like(self, now: float) -> None:
        self.like_timestamps.append(now)
        if len(self.like_timestamps) >= MAX_LIKES_PER_HOUR:
            self.like_cooldown_until = max(self.like_cooldown_until, now + LIKE_COOLDOWN_SECONDS)

    def can_follow(self, username_or_id: str, now: float) -> Tuple[bool, int]:
        clean_user = username_or_id.lstrip("@").strip().lower()
        if clean_user == "gabimaruss606":
            now_utc = datetime.now(timezone.utc)
            if now_utc < PRIMARY_FOLLOW_BLOCK_UNTIL_UTC:
                rem = int((PRIMARY_FOLLOW_BLOCK_UNTIL_UTC - now_utc).total_seconds())
                return False, max(rem, 1)

        if now < self.follow_cooldown_until:
            return False, int(self.follow_cooldown_until - now)

        one_hour_ago = now - 3600.0
        self.follow_timestamps = [ts for ts in self.follow_timestamps if ts > one_hour_ago]

        if len(self.follow_timestamps) >= MAX_FOLLOWS_PER_HOUR:
            self.follow_cooldown_until = now + FOLLOW_COOLDOWN_SECONDS
            return False, FOLLOW_COOLDOWN_SECONDS

        return True, 0

    def record_follow(self, now: float) -> None:
        self.follow_timestamps.append(now)
        if len(self.follow_timestamps) >= MAX_FOLLOWS_PER_HOUR:
            self.follow_cooldown_until = max(self.follow_cooldown_until, now + FOLLOW_COOLDOWN_SECONDS)


def get_base_dir() -> Path:
    return Path(__file__).resolve().parent


def get_config_path() -> Path:
    return get_base_dir() / "config.json"


def get_sessions_dir() -> Path:
    path = get_base_dir() / "sessions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_saved_config() -> Tuple[str, List[AccountConfig]]:
    cfg_path = get_config_path()
    if not cfg_path.exists():
        return "", []
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        token = str(data.get("token", "")).strip()
        raw_accounts = data.get("accounts", [])[:MAX_LINKED_ACCOUNTS]
        accounts: List[AccountConfig] = []
        for item in raw_accounts:
            login_id = str(item.get("login_id") or item.get("username") or "").strip()
            if not login_id:
                continue
            mode = "sessionid" if item.get("auth_mode") == "sessionid" else "credentials"
            accounts.append(
                AccountConfig(
                    login_id=login_id,
                    auth_mode=mode,
                    password=str(item.get("password", "")),
                    sessionid=str(item.get("sessionid", "")).strip(),
                    display_name=str(item.get("display_name", "")).lstrip("@").strip(),
                    enabled=bool(item.get("enabled", True)),
                )
            )
        return token, accounts
    except Exception:
        return "", []


def save_config(token: str, accounts: List[AccountConfig]) -> None:
    cfg_path = get_config_path()
    payload = {
        "token": token.strip(),
        "accounts": [asdict(acc) for acc in accounts[:MAX_LINKED_ACCOUNTS]],
    }
    cfg_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def interruptible_sleep(seconds: float, stop_event: threading.Event, step: float = 0.5) -> bool:
    deadline = time.monotonic() + max(0.0, seconds)
    while time.monotonic() < deadline:
        if stop_event.is_set():
            return True
        remaining = deadline - time.monotonic()
        stop_event.wait(min(step, max(0.05, remaining)))
    return stop_event.is_set()


# ---------------------------------------------------------------------------
# Client PR.SOCIAL Public API v1 (https://api.pr.social/api/v1)
# ---------------------------------------------------------------------------


def _api_get(token: str, path: str, extra_params: Optional[dict] = None) -> dict:
    params = {"api_token": token}
    if extra_params:
        params.update(extra_params)
    resp = requests.get(f"{PRSOCIAL_API_BASE}{path}", params=params, timeout=30)
    return resp.json()


def _api_post(token: str, path: str, body: dict) -> dict:
    resp = requests.post(
        f"{PRSOCIAL_API_BASE}{path}",
        params={"api_token": token},
        json=body,
        timeout=30,
    )
    return resp.json()


def _parse_float(val: object) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    cleaned = re.sub(r"[^0-9.-]", "", str(val))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _format_money(val: object) -> str:
    parsed = _parse_float(val)
    if parsed is not None:
        return f"{parsed:.4f}" if 0 < abs(parsed) < 0.01 else f"{parsed:.2f}"
    return str(val).strip()


def _extract_balances_from_payload(payload: dict, stats: DashboardStats) -> bool:
    if not isinstance(payload, dict):
        return False
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if not isinstance(data, dict):
        return False

    found = False
    for k in ("paid_balance", "paid", "withdrawn", "payout", "payout_total", "solde_verse"):
        if k in data and data[k] is not None:
            stats.paid_balance = _format_money(data[k])
            found = True
            break

    for k in ("balance", "available_balance", "available", "solde_dispo", "earned"):
        if k in data and data[k] is not None:
            stats.pending_balance = _format_money(data[k])
            found = True
            break

    for k in ("pending_balance", "pending_amount", "hold_balance", "hold", "pending", "unconfirmed_balance", "en_attente"):
        if k in data and data[k] is not None:
            stats.pending_hold_balance = _format_money(data[k])
            found = True
            break

    if "currency" in data and data["currency"]:
        stats.currency = str(data["currency"])

    return found


def refresh_prsocial_balances(
    token: str,
    stats: DashboardStats,
    log_cb: Callable[[str], None],
    warn_once_state: Optional[dict] = None,
) -> None:
    """Synchronise les soldes (versé, dispo, en attente) si un endpoint les retourne."""
    for path in ("/balance", "/account", "/me", "/stats", "/user", "/profile"):
        try:
            res = _api_get(token, path)
            if isinstance(res, dict) and "error" not in res:
                if _extract_balances_from_payload(res, stats):
                    return
        except Exception:
            continue

    if warn_once_state is not None and not warn_once_state.get("logged_missing_balance_endpoint"):
        warn_once_state["logged_missing_balance_endpoint"] = True
        log_cb(
            "[SOLDE] Aucun endpoint /balance dédié sur /api/v1 ; "
            "les virements sont gérés côté web PR.SOCIAL et les gains s'affichent à la validation."
        )


def discover_instagram_services(token: str, log_cb: Callable[[str], None]) -> Tuple[Optional[int], Optional[int]]:
    """Récupère dynamiquement les service_id Instagram pour Like et Follow via GET /services."""
    like_service_id: Optional[int] = None
    follow_service_id: Optional[int] = None
    try:
        data = _api_get(token, "/services")
        if "error" in data:
            log_cb(f"[API] Erreur /services : {data.get('error')}")
            return None, None

        services = data.get("services") if isinstance(data, dict) else data
        if not isinstance(services, list):
            services = []

        for srv in services:
            if not isinstance(srv, dict):
                continue
            platform = str(srv.get("platform") or srv.get("network") or "").lower()
            name = str(srv.get("name") or srv.get("type") or srv.get("action") or "").lower()
            sid = srv.get("id") or srv.get("service_id")
            if sid is None:
                continue
            if "instagram" in platform or "insta" in name or platform == "":
                if ("like" in name or "aime" in name) and like_service_id is None:
                    like_service_id = int(sid)
                elif ("follow" in name or "abonn" in name or "suiv" in name) and follow_service_id is None:
                    follow_service_id = int(sid)

        log_cb(f"[API] Services Instagram détectés -> Like ID: {like_service_id} | Follow ID: {follow_service_id}")
    except Exception as exc:
        log_cb(f"[API] Impossible de lire /services : {exc}")

    return like_service_id, follow_service_id


def link_instagram_accounts_to_prsocial(
    token: str,
    usernames: List[str],
    log_cb: Callable[[str], None],
) -> None:
    """Associe les comptes Instagram à la clé API via POST /accounts/add."""
    clean_names = [u.lstrip("@").strip() for u in usernames if u.strip()]
    if not clean_names:
        return
    try:
        res = _api_post(
            token,
            "/accounts/add",
            {"platform": "instagram", "usernames": clean_names[:MAX_LINKED_ACCOUNTS]},
        )
        if "error" in res:
            log_cb(f"[API] Liaison /accounts/add : {res.get('error')}")
        else:
            log_cb(f"[API] Comptes synchronisés avec PR.SOCIAL ({len(clean_names)} compte(s)).")
    except Exception as exc:
        log_cb(f"[API] Erreur liaison /accounts/add : {exc}")


def check_instagram_account_states(
    token: str,
    usernames: List[str],
    request_post_fallback: bool,
    log_cb: Callable[[str], None],
) -> Dict[str, dict]:
    """
    Vérifie l'état de confirmation des comptes via GET /accounts/confirm.
    États possibles : 'none', 'waiting', 'checking', 'failed', 'confirmed' (ou 'on_site' / 'taken').
    """
    clean_names = [u.lstrip("@").strip() for u in usernames if u.strip()]
    if not clean_names:
        return {}

    params: dict = {
        "platform": "instagram",
        "usernames": ",".join(clean_names),
    }
    if request_post_fallback:
        params["post"] = 1

    try:
        data = _api_get(token, "/accounts/confirm", params)
        if "error" in data:
            log_cb(f"[API] /accounts/confirm : {data.get('error')}")
            return {}

        states: Dict[str, dict] = {}
        raw_accounts = data.get("accounts") if isinstance(data, dict) else None
        if isinstance(raw_accounts, list):
            for entry in raw_accounts:
                if isinstance(entry, dict):
                    uname = str(entry.get("username") or entry.get("account") or "").lstrip("@").lower()
                    if uname:
                        states[uname] = entry
        elif isinstance(raw_accounts, dict):
            for uname, entry in raw_accounts.items():
                if isinstance(entry, dict):
                    states[uname.lstrip("@").lower()] = entry
        return states
    except Exception as exc:
        log_cb(f"[API] Erreur /accounts/confirm : {exc}")
        return {}


def pull_orders_batch(
    token: str,
    service_id: int,
    count: int,
    log_cb: Callable[[str], None],
) -> Tuple[List[dict], Optional[str], int]:
    """Appelle POST /getOrders et retourne (orders, error_code, retry_after)."""
    try:
        res = _api_post(
            token,
            "/getOrders",
            {"service_id": service_id, "count": max(1, min(count, 200))},
        )
        if "error" in res:
            err = str(res.get("error"))
            retry_after = int(res.get("retry_after") or 60)
            return [], err, retry_after
        orders = res.get("orders") or []
        return orders if isinstance(orders, list) else [], None, 0
    except Exception as exc:
        log_cb(f"[API] Réseau /getOrders : {exc}")
        return [], "network_error", 30


def report_completed_orders(
    token: str,
    reports: List[dict],
    stats: DashboardStats,
    log_cb: Callable[[str], None],
    stats_cb: Optional[Callable[[DashboardStats], None]] = None,
    warn_once_state: Optional[dict] = None,
    fallback_reward_per_task: float = 0.001,
) -> int:
    """Envoie POST /report et pousse immédiatement la mise à jour vers l'interface."""
    if not reports:
        return 0
    try:
        res = _api_post(token, "/report", {"reports": reports[:500]})
        if "error" in res:
            log_cb(f"[API] Erreur /report : {res.get('error')}")
            return 0

        settled = int(res.get("settled") or 0)
        got_explicit_balance = _extract_balances_from_payload(res, stats)
        if not got_explicit_balance:
            refresh_prsocial_balances(token, stats, log_cb, warn_once_state)

        if settled > 0 and not got_explicit_balance:
            earned_from_payload = 0.0
            for item in reports:
                if isinstance(item, dict):
                    val = _parse_float(item.get("reward") or item.get("price") or item.get("payout"))
                    if val is not None:
                        earned_from_payload += val

            delta = earned_from_payload if earned_from_payload > 0 else settled * fallback_reward_per_task
            current_hold = _parse_float(stats.pending_hold_balance) or 0.0
            stats.pending_hold_balance = _format_money(current_hold + delta)

        if settled > 0:
            log_cb(
                f"[GAIN] {settled}/{len(reports)} tâche(s) validée(s) | "
                f"Versé: {stats.paid_balance}{stats.currency} | "
                f"Dispo: {stats.pending_balance}{stats.currency} | "
                f"En attente: {stats.pending_hold_balance}{stats.currency}"
            )
            if stats_cb is not None:
                stats_cb(stats)

        return settled
    except Exception as exc:
        log_cb(f"[API] Erreur réseau /report : {exc}")
        return 0


# ---------------------------------------------------------------------------
# Connexion et actions Instagram (instagrapi)
# ---------------------------------------------------------------------------


def login_instagram_client(
    account: AccountConfig,
    log_cb: Callable[[str], None],
) -> Tuple[Optional[Client], str]:
    raw_login = account.login_id.strip()
    cache_key = _sanitize_key(account.display_name or raw_login)
    cl = Client()
    session_file = get_sessions_dir() / f"{cache_key}.json"

    if session_file.exists():
        try:
            cl.load_settings(session_file)
        except Exception:
            pass

    try:
        if account.auth_mode == "sessionid":
            if not account.sessionid:
                log_cb(f"[IG] Sessionid manquant pour {raw_login}")
                return None, cache_key
            cl.login_by_sessionid(account.sessionid.strip())
        else:
            if not raw_login or not account.password:
                log_cb(f"[IG] Identifiant ou mot de passe manquant pour {raw_login}")
                return None, cache_key
            cl.login(raw_login, account.password)

        cl.dump_settings(session_file)

        resolved_user = getattr(cl, "username", "") or account.display_name
        if not resolved_user:
            try:
                info = cl.account_info()
                resolved_user = getattr(info, "username", "") or cache_key
            except Exception:
                resolved_user = cache_key

        resolved_user = str(resolved_user).lstrip("@").strip() or cache_key
        account.display_name = resolved_user
        log_cb(f"[IG] Connecté comme @{resolved_user} (identifiant : {raw_login})")
        return cl, resolved_user
    except Exception as exc:
        log_cb(f"[IG] Échec connexion ({raw_login}) : {exc}")
        return None, cache_key


def perform_like_url(
    cl: Client,
    account_label: str,
    target_url: str,
    limiter: AccountRateLimiter,
    stats: DashboardStats,
    log_cb: Callable[[str], None],
) -> bool:
    now = time.time()
    allowed, wait_sec = limiter.can_like(now)
    if not allowed:
        log_cb(f"[LIKE] {account_label} limite {MAX_LIKES_PER_HOUR}/h atteinte — pause {wait_sec}s")
        return False
    if not target_url:
        return False

    try:
        media_pk = cl.media_pk_from_url(target_url) if target_url.startswith("http") else int(target_url)
        cl.media_like(media_pk)
        limiter.record_like(time.time())
        stats.likes_count += 1
        stats.tasks_completed += 1
        log_cb(
            f"[LIKE] {account_label} -> J'aime effectué "
            f"({len(limiter.like_timestamps)}/{MAX_LIKES_PER_HOUR} cette heure)"
        )
        return True
    except Exception as exc:
        log_cb(f"[LIKE] Erreur sur {account_label} ({target_url}) : {exc}")
        return False


def perform_follow_url(
    cl: Client,
    account_label: str,
    acc_key: str,
    target_url: str,
    limiter: AccountRateLimiter,
    stats: DashboardStats,
    log_cb: Callable[[str], None],
) -> bool:
    now = time.time()
    allowed, wait_sec = limiter.can_follow(acc_key, now)
    if not allowed:
        log_cb(f"[FOLLOW] {account_label} en attente/limité ({wait_sec}s restantes)")
        return False

    target_user = target_url.split("?")[0].rstrip("/").split("/")[-1].lstrip("@")
    if not target_user:
        return False

    try:
        user_id = cl.user_id_from_username(target_user)
        cl.user_follow(user_id)
        limiter.record_follow(time.time())
        stats.follows_count += 1
        stats.tasks_completed += 1
        log_cb(
            f"[FOLLOW] {account_label} -> suivi @{target_user} "
            f"({len(limiter.follow_timestamps)}/{MAX_FOLLOWS_PER_HOUR} cette heure)"
        )
        return True
    except Exception as exc:
        log_cb(f"[FOLLOW] Erreur sur {account_label} (@{target_user}) : {exc}")
        return False


def _human_pause(account_label: str, stop_event: threading.Event, log_cb: Callable[[str], None]) -> bool:
    pause_sec = random.uniform(MIN_ACTION_DELAY_SEC, MAX_ACTION_DELAY_SEC)
    if random.random() < 0.20:
        pause_sec += random.uniform(45.0, 120.0)
    log_cb(f"[PAUSE] {account_label} : pause humaine de {int(pause_sec)}s avant la suite...")
    return interruptible_sleep(pause_sec, stop_event)


# ---------------------------------------------------------------------------
# Boucle principale : gère automatiquement nouveaux comptes ET confirmés
# ---------------------------------------------------------------------------


def run_bot_worker(
    token: str,
    accounts: List[AccountConfig],
    stop_event: threading.Event,
    log_cb: Callable[[str], None],
    stats_cb: Callable[[DashboardStats], None],
    finished_cb: Callable[[], None],
) -> None:
    stats = DashboardStats(linked_accounts=min(len(accounts), MAX_LINKED_ACCOUNTS), status_text="En cours")
    warn_once_state: dict = {}
    like_flood_until: float = 0.0
    follow_flood_until: float = 0.0
    try:
        clean_token = token.strip()
        if not clean_token:
            log_cb("[ERREUR] Clé PR.SOCIAL manquante.")
            stats.status_text = "Clé manquante"
            stats_cb(stats)
            return

        active_accounts = [a for a in accounts if a.enabled and a.login_id.strip()][:MAX_LINKED_ACCOUNTS]
        if not active_accounts:
            log_cb("[ERREUR] Ajoute au moins un compte Instagram actif (maximum 500).")
            stats.status_text = "Aucun compte"
            stats_cb(stats)
            return

        stats.linked_accounts = len(active_accounts)
        log_cb(
            f"[START] Démarrage sur {len(active_accounts)}/{MAX_LINKED_ACCOUNTS} compte(s) "
            f"(max {MAX_LIKES_PER_HOUR} likes/h et {MAX_FOLLOWS_PER_HOUR} follows/h par compte)."
        )

        # 1. Connexion Instagram de chaque compte
        clients_by_user: Dict[str, Client] = {}
        account_obj_by_user: Dict[str, AccountConfig] = {}
        limiters: Dict[str, AccountRateLimiter] = {}

        for acc in active_accounts:
            if stop_event.is_set():
                break
            client, resolved_user = login_instagram_client(acc, log_cb)
            uname_lower = resolved_user.lstrip("@").lower()
            limiters[uname_lower] = AccountRateLimiter()
            if client is not None:
                clients_by_user[uname_lower] = client
                account_obj_by_user[uname_lower] = acc

        if not clients_by_user and not stop_event.is_set():
            log_cb("[ERREUR] Aucun compte Instagram n'a pu être connecté.")
            stats.status_text = "Échec IG"
            stats_cb(stats)
            return

        connected_usernames = list(clients_by_user.keys())
        stats.linked_accounts = len(connected_usernames)
        stats_cb(stats)

        # 2. Association des comptes sur PR.SOCIAL + récupération des services Instagram
        link_instagram_accounts_to_prsocial(clean_token, connected_usernames, log_cb)
        like_service_id, follow_service_id = discover_instagram_services(clean_token, log_cb)
        refresh_prsocial_balances(clean_token, stats, log_cb, warn_once_state)
        stats_cb(stats)

        # 3. Boucle continue : gère les comptes "à confirmer" ET les comptes "confirmés"
        while not stop_event.is_set():
            refresh_prsocial_balances(clean_token, stats, log_cb, warn_once_state)
            stats_cb(stats)

            states = check_instagram_account_states(
                clean_token,
                connected_usernames,
                request_post_fallback=False,
                log_cb=log_cb,
            )

            confirmed_users: List[str] = []
            unconfirmed_users: List[str] = []
            checking_count = 0

            for uname in connected_usernames:
                info = states.get(uname, {})
                st = str(info.get("state") or "none").lower()
                if st == "confirmed":
                    confirmed_users.append(uname)
                elif st in ("on_site", "taken"):
                    log_cb(
                        f"[ATTENTION] @{uname} est déjà lié ailleurs ({st}). "
                        "Dissocie-le sur le site PR.SOCIAL si nécessaire."
                    )
                else:
                    unconfirmed_users.append(uname)
                    if st in ("checking", "waiting"):
                        checking_count += 1

            if checking_count > 0:
                log_cb(
                    f"[ATTENTE] {checking_count} compte(s) en vérification PR.SOCIAL "
                    f"(solde en attente : {stats.pending_hold_balance}{stats.currency})."
                )

            # --- ÉTAPE A : Confirmation automatique des nouveaux comptes ---
            if unconfirmed_users and not stop_event.is_set():
                log_cb(
                    f"[CONFIRM] {len(unconfirmed_users)} compte(s) en cours de confirmation : "
                    f"{', '.join('@' + u for u in unconfirmed_users)}"
                )
                like_orders_for_exam: List[dict] = []
                if like_service_id is not None and time.monotonic() >= like_flood_until:
                    orders, err, retry_after = pull_orders_batch(
                        clean_token,
                        like_service_id,
                        count=len(unconfirmed_users),
                        log_cb=log_cb,
                    )
                    if err == "flood":
                        wait_s = max(60, int(retry_after or 60))
                        like_flood_until = time.monotonic() + wait_s
                        log_cb(f"[API] Likes (confirm) : flood -> pause dédiée de {wait_s}s")
                    elif not err:
                        like_orders_for_exam = orders

                exam_by_acc = {
                    str(o.get("account") or "").lstrip("@").lower(): o
                    for o in like_orders_for_exam
                    if isinstance(o, dict)
                }

                for uname in unconfirmed_users:
                    if stop_event.is_set():
                        break
                    info = states.get(uname, {})
                    st = str(info.get("state") or "none").lower()
                    acc_obj = account_obj_by_user[uname]
                    cl = clients_by_user[uname]
                    lim = limiters[uname]

                    if st == "checking":
                        wait_s = int(info.get("retry_after") or 60)
                        log_cb(f"[CONFIRM] @{uname} : examen en cours de vérification (re-test dans ~{wait_s}s).")
                        continue

                    if st == "waiting" and info.get("post_url"):
                        post_url = str(info["post_url"])
                        log_cb(f"[CONFIRM] @{uname} : like du post de vérification PR.SOCIAL...")
                        if perform_like_url(cl, acc_obj.label, post_url, lim, stats, log_cb):
                            stats_cb(stats)
                            if _human_pause(acc_obj.label, stop_event, log_cb):
                                break
                        continue

                    exam_order = exam_by_acc.get(uname)
                    if exam_order and exam_order.get("url"):
                        ok = perform_like_url(cl, acc_obj.label, str(exam_order["url"]), lim, stats, log_cb)
                        if ok:
                            report_completed_orders(
                                clean_token,
                                [{
                                    "order_id": exam_order["order_id"],
                                    "account": exam_order["account"],
                                    "reward": exam_order.get("reward") or exam_order.get("price"),
                                }],
                                stats,
                                log_cb,
                                stats_cb=stats_cb,
                                warn_once_state=warn_once_state,
                                fallback_reward_per_task=0.0004,
                            )
                            if _human_pause(acc_obj.label, stop_event, log_cb):
                                break
                    else:
                        fb_states = check_instagram_account_states(
                            clean_token,
                            [uname],
                            request_post_fallback=True,
                            log_cb=log_cb,
                        )
                        fb_info = fb_states.get(uname, {})
                        fb_url = fb_info.get("post_url")
                        if fb_url:
                            log_cb(f"[CONFIRM] @{uname} : post de confirmation obtenu, exécution du Like...")
                            if perform_like_url(cl, acc_obj.label, str(fb_url), lim, stats, log_cb):
                                stats_cb(stats)
                                if _human_pause(acc_obj.label, stop_event, log_cb):
                                    break
                        else:
                            log_cb(f"[CONFIRM] @{uname} : en attente d'un post de confirmation PR.SOCIAL.")

            # --- ÉTAPE B : Exécution des tâches rémunérées sur les comptes confirmés ---
            if confirmed_users and not stop_event.is_set():
                now_mono = time.monotonic()
                if like_service_id is not None and now_mono >= like_flood_until and not stop_event.is_set():
                    orders, err, retry_after = pull_orders_batch(
                        clean_token,
                        like_service_id,
                        count=min(200, len(confirmed_users) * 2),
                        log_cb=log_cb,
                    )
                    if err == "flood":
                        wait_s = max(60, int(retry_after or 60))
                        like_flood_until = time.monotonic() + wait_s
                        log_cb(f"[API] Likes : flood -> pause dédiée de {wait_s}s")
                    elif err:
                        if err not in ("empty", "account_check_pending"):
                            log_cb(f"[API] Likes : {err} (pause {retry_after}s)")
                    elif orders:
                        for order in orders:
                            if stop_event.is_set():
                                break
                            ord_acc = str(order.get("account") or "").lstrip("@").lower()
                            ord_url = str(order.get("url") or "")
                            ord_id = order.get("order_id")
                            if ord_acc not in clients_by_user or not ord_url or ord_id is None:
                                continue

                            acc_obj = account_obj_by_user[ord_acc]
                            if perform_like_url(
                                clients_by_user[ord_acc],
                                acc_obj.label,
                                ord_url,
                                limiters[ord_acc],
                                stats,
                                log_cb,
                            ):
                                stats_cb(stats)
                                report_completed_orders(
                                    clean_token,
                                    [{
                                        "order_id": ord_id,
                                        "account": order["account"],
                                        "reward": order.get("reward") or order.get("price"),
                                    }],
                                    stats,
                                    log_cb,
                                    stats_cb=stats_cb,
                                    warn_once_state=warn_once_state,
                                    fallback_reward_per_task=0.0004,
                                )
                                if _human_pause(acc_obj.label, stop_event, log_cb):
                                    break

                now_mono = time.monotonic()
                if follow_service_id is not None and now_mono >= follow_flood_until and not stop_event.is_set():
                    orders, err, retry_after = pull_orders_batch(
                        clean_token,
                        follow_service_id,
                        count=min(200, len(confirmed_users) * 2),
                        log_cb=log_cb,
                    )
                    if err == "flood":
                        wait_s = max(60, int(retry_after or 60))
                        follow_flood_until = time.monotonic() + wait_s
                        log_cb(f"[API] Follows : flood -> pause dédiée de {wait_s}s")
                    elif err:
                        if err not in ("empty", "account_check_pending"):
                            log_cb(f"[API] Follows : {err} (pause {retry_after}s)")
                    elif orders:
                        for order in orders:
                            if stop_event.is_set():
                                break
                            ord_acc = str(order.get("account") or "").lstrip("@").lower()
                            ord_url = str(order.get("url") or "")
                            ord_id = order.get("order_id")
                            if ord_acc not in clients_by_user or not ord_url or ord_id is None:
                                continue

                            acc_obj = account_obj_by_user[ord_acc]
                            if not perform_follow_url(
                                clients_by_user[ord_acc],
                                acc_obj.label,
                                ord_acc,
                                ord_url,
                                limiters[ord_acc],
                                stats,
                                log_cb,
                            ):
                                log_cb(f"[FOLLOW] Cible ignorée après échec sur {ord_url}, passage au suivant...")
                                continue

                            stats_cb(stats)
                            report_completed_orders(
                                clean_token,
                                [{
                                    "order_id": ord_id,
                                    "account": order["account"],
                                    "reward": order.get("reward") or order.get("price"),
                                }],
                                stats,
                                log_cb,
                                stats_cb=stats_cb,
                                warn_once_state=warn_once_state,
                                fallback_reward_per_task=0.0014,
                            )
                            if _human_pause(acc_obj.label, stop_event, log_cb):
                                break

            if not stop_event.is_set():
                now_end = time.monotonic()
                both_flooded = (now_end < like_flood_until) and (now_end < follow_flood_until)
                cycle_wait = random.uniform(90.0, 130.0) if both_flooded else random.uniform(45.0, 75.0)
                log_cb(f"[CYCLE] Prochaine vérification PR.SOCIAL dans {int(cycle_wait)}s...")
                if interruptible_sleep(cycle_wait, stop_event):
                    break

        stats.status_text = "Arrêté" if stop_event.is_set() else "Terminé"
        stats_cb(stats)
        log_cb("[STOP] Traitement terminé.")
    except Exception as exc:
        stats.status_text = "Erreur"
        stats_cb(stats)
        log_cb(f"[CRASH] Erreur inattendue : {exc}")
    finally:
        finished_cb()