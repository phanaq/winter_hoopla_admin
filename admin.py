"""Winter Hoopla organizer tool: payments, attendance and refunds (phone-first).

Run locally:   streamlit run admin.py --server.port 8502
Deploy:        second Streamlit Community Cloud app, main file = admin.py (see ADMIN_TOOL.md)
Pure logic lives in admin_logic.py.
"""
import hmac
import html
import smtplib
from datetime import date, datetime, time, timedelta
from email.mime.text import MIMEText
from typing import Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

import admin_logic as L
import email_text

TABLE = "signups"
SIDE = {"mmp": "MMP", "wmp": "WMP"}
VENMO_HANDLE = "aphan"

st.set_page_config(page_title="Hoopla Admin", page_icon="🥏", layout="centered")
st.markdown(
    """<style>
    .block-container {padding-top: 3.5rem; padding-left: .8rem; padding-right: .8rem;}
    div.stButton > button {min-height: 2.8rem;}
    [data-testid="stMetricValue"] {font-size: 1.5rem;}
    /* keep 2-3 columns side by side on phones instead of stacking */
    div[data-testid="stHorizontalBlock"] {flex-wrap: nowrap !important; gap: .5rem !important;}
    div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {min-width: 0 !important;}
    </style>""",
    unsafe_allow_html=True,
)


def esc(text) -> str:
    """Escape player-entered text (and $, which Streamlit markdown treats as LaTeX) for st.markdown."""
    return html.escape(str(text or "")).replace("$", "\\$")


# ---------------------------------------------------------------------------
# Password gate — the app never runs without [admin] password configured
# ---------------------------------------------------------------------------
def require_password() -> None:
    try:
        expected = str(st.secrets["admin"]["password"])
    except Exception:
        expected = ""
    if not expected:
        st.error("Admin password is not configured. Add an [admin] section with password = \"...\" to the app's secrets.")
        st.stop()
    if st.session_state.get("authed"):
        return
    st.title("🥏 Hoopla Admin")
    with st.form("login"):
        pw = st.text_input("Password", type="password")
        ok = st.form_submit_button("Log in", type="primary", use_container_width=True)
    if ok:
        if hmac.compare_digest(pw.encode(), expected.encode()):
            st.session_state.authed = True
            st.rerun()
        st.error("Wrong password.")
    st.stop()


require_password()


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
@st.cache_resource
def get_db():
    from supabase import create_client

    try:
        url, key = st.secrets["supabase"]["url"], st.secrets["supabase"]["key"]
    except Exception:
        st.error("Supabase is not configured. Add [supabase] url and key to the app's secrets.")
        st.stop()
    return create_client(url, key)


@st.cache_data(ttl=300, show_spinner=False)
def has_payment_columns() -> bool:
    """False until supabase/migrations/20261111020000_payment_tracking.sql has been run."""
    try:
        get_db().table(TABLE).select("id," + ",".join(L.PAYMENT_COLUMNS)).limit(1).execute()
        return True
    except Exception:
        return False


def load_rows() -> List[Dict]:
    """Every signup, read in pages: Supabase returns at most 1000 rows per request."""
    out: List[Dict] = []
    while True:
        data = get_db().table(TABLE).select("*").order("id").range(len(out), len(out) + 999).execute().data or []
        out += data
        if len(data) < 1000:
            return out


def write(row_id: int, values: Dict) -> None:
    """Update one row immediately (used from button callbacks, so the page reruns right after)."""
    if not values:
        return
    try:
        get_db().table(TABLE).update(values).eq("id", row_id).execute()
        st.session_state.flash = ("success", "Saved")
    except Exception as e:  # show, don't crash the field screen
        st.session_state.flash = ("error", f"Couldn't save: {e}")


WAIVERS = "waivers"


@st.cache_data(ttl=300, show_spinner=False)
def has_waivers_table() -> bool:
    """False until supabase/migrations/20261113000000_waivers.sql has been run."""
    try:
        get_db().table(WAIVERS).select("email").limit(1).execute()
        return True
    except Exception:
        return False


def load_waivers() -> Dict[str, Dict]:
    if not HAS_WAIVERS:
        return {}
    data = get_db().table(WAIVERS).select("*").execute().data or []
    return {w["email"].lower(): w for w in data}


def set_waiver(row: Dict, signed: bool) -> None:
    """Waivers are per person (signed once, no expiration), keyed by lowercased email."""
    email = row["email"].strip().lower()
    try:
        if signed:
            get_db().table(WAIVERS).upsert({"email": email, "name": row["name"],
                                            "signed_at": datetime.now(L.TZ).isoformat()}).execute()
        else:
            get_db().table(WAIVERS).delete().eq("email", email).execute()
        st.session_state.flash = ("success", "Saved")
    except Exception as e:
        st.session_state.flash = ("error", f"Couldn't save: {e}")
    st.session_state.panel = None


def has_waiver(row: Dict) -> bool:
    return row["email"].strip().lower() in waivers


GAMES_TABLE = "games"


def load_games() -> Optional[List[Dict]]:
    """Parsed `games` rows, or None until supabase/migrations/20261212000000_lottery.sql has been run."""
    try:
        data = get_db().table(GAMES_TABLE).select("*").order("game_date").execute().data or []
    except Exception:
        return None
    return sorted((L.parse_game(g) for g in data), key=L.game_order)


HAS_COLS = has_payment_columns()
HAS_WAIVERS = has_waivers_table()
rows = load_rows()
waivers = load_waivers()
games = load_games()
L.set_games(games or [])

if not HAS_COLS:
    st.warning(
        "**Run the migration** `supabase/migrations/20261111020000_payment_tracking.sql` in the Supabase "
        "SQL Editor to enable attendance, amounts, notes, refunds and imports. Until then only "
        "'paid' (paid_verified) can be recorded.",
        icon="⚠️",
    )
    st.button("I ran it — recheck", on_click=has_payment_columns.clear)

if not HAS_WAIVERS:
    st.warning(
        "**Run the migration** `supabase/migrations/20261113000000_waivers.sql` in the Supabase "
        "SQL Editor to track waivers.",
        icon="⚠️",
    )
    st.button("I ran it — recheck", key="recheck_waivers", on_click=has_waivers_table.clear)

flash = st.session_state.pop("flash", None)
if flash:
    (st.toast if flash[0] == "success" else st.error)(flash[1])

page = st.segmented_control("Page", ["Lottery", "At the field", "Emails", "Refunds", "Season", "Import", "Export"],
                            default="At the field", key="page", label_visibility="collapsed") or "At the field"
session = None
if page not in ("Lottery", "Emails"):  # Lottery has its own game picker; Emails is for every week
    today_session = L.default_session(L.now())
    session = st.selectbox("Week", L.SESSIONS, index=L.SESSIONS.index(today_session),
                           format_func=L.fmt_session, key="session", label_visibility="collapsed")


# ---------------------------------------------------------------------------
# At the field
# ---------------------------------------------------------------------------
def default_via(row: Dict) -> str:
    return row.get("paid_via") or L.METHOD_TO_VIA.get(row.get("payment_method") or "", "cash")


def toggle_panel(name: str) -> None:
    """Only one card's detail panel is open at a time; tracked by row id, so it can't jump
    to another player when the list re-sorts (st.popover has no key, so it would)."""
    st.session_state.panel = None if st.session_state.get("panel") == name else name


def write_and_close(row_id: int, values: Dict) -> None:
    write(row_id, values)
    st.session_state.panel = None


def player_card(row: Dict, waitlisted: bool = False) -> None:
    rid = row["id"]
    with st.container(border=True):
        here = row.get("attended")
        mark = " · ✋ here" if here is True else (" · 🚫 no-show" if here is False else "")
        waiver_ok = has_waiver(row) if HAS_WAIVERS else True
        if HAS_WAIVERS and not waiver_ok:
            mark += " · ⚠️ **no waiver**"
        st.markdown(f"**{esc(row['name'])}** · {SIDE.get(row['gender_match'], '')}{mark}  \n"
                    f"{esc('⏸️ Waitlisted — nothing owed' if waitlisted and not L.is_paid(row) else L.status_badge(row))}"
                    + (f"  \n<small>📝 {esc(row['admin_notes'])}</small>" if row.get("admin_notes") else ""),
                    unsafe_allow_html=True)
        if HAS_COLS:
            a, c, b = st.columns(3)  # Here | No-show | Mark paid
        else:
            (a, b), c = st.columns(2), None
        if not waiver_ok:
            a.button("📝 Got waiver", key=f"waiver{rid}", type="primary", use_container_width=True,
                     help="They've signed the waiver (only needed once, ever)",
                     on_click=set_waiver, args=(row, True))
        elif HAS_COLS:
            if here is True:
                a.button("↩ Undo here", key=f"here{rid}", use_container_width=True,
                         on_click=write, args=(rid, L.attendance_update(None)))
            else:
                a.button("✋ Here", key=f"here{rid}", type="primary", use_container_width=True,
                         on_click=write, args=(rid, L.attendance_update(True)))
        if HAS_COLS:
            if here is False:
                c.button("↩ Undo no-show", key=f"noshow{rid}", use_container_width=True,
                         on_click=write, args=(rid, L.attendance_update(None)))
            else:
                c.button("🚫 No-show", key=f"noshow{rid}", use_container_width=True,
                         on_click=write, args=(rid, L.attendance_update(False)))
        is_open = st.session_state.get("panel") == f"p{rid}"
        label = ("✅ Paid · more" if L.is_paid(row) else "💰 Mark paid") + (" ▴" if is_open else "")
        b.button(label, key=f"open{rid}", use_container_width=True, on_click=toggle_panel, args=(f"p{rid}",))
        if not is_open:
            return
        if L.is_paid(row):
            st.button("Undo payment", key=f"unpay{rid}", use_container_width=True,
                      on_click=write_and_close, args=(rid, L.clear_payment_update(HAS_COLS)))
        else:
            if HAS_COLS:
                st.segmented_control("Via", L.PAID_VIAS, default=default_via(row), key=f"via{rid}")
                st.number_input("Amount $", min_value=0.0, value=L.price_for(row["session_date"]), step=1.0, key=f"amt{rid}")
            st.button(f"Record payment for {row['name']}", key=f"pay{rid}", type="primary",
                      use_container_width=True,
                      on_click=lambda: write_and_close(rid, L.payment_update(
                          st.session_state.get(f"via{rid}") or default_via(row),
                          st.session_state.get(f"amt{rid}", L.price_for(row["session_date"])), has_cols=HAS_COLS)))
        if HAS_WAIVERS and waiver_ok:
            signed = L.parse_ts(waivers[row["email"].strip().lower()].get("signed_at"))
            st.caption(f"📝 Waiver signed {signed.astimezone(L.TZ).strftime('%b %-d, %Y') if signed else ''}")
            st.button("Undo waiver", key=f"unwaiver{rid}", use_container_width=True,
                      on_click=set_waiver, args=(row, False))
        if HAS_COLS:
            st.text_input("Note", value=row.get("admin_notes") or "", key=f"note{rid}")
            st.button("Save note", key=f"savenote{rid}", use_container_width=True,
                      on_click=lambda: write(rid, {"admin_notes": st.session_state[f"note{rid}"].strip() or None}))


def field_page() -> None:
    w = L.week_summary(rows, session)
    roster, waitlist = w["roster"], w["waitlist"]
    here = f"✋ **{w['here']}**/{len(roster)} here · " if HAS_COLS else ""
    no_waiver = [r for r in roster + waitlist if HAS_WAIVERS and not has_waiver(r)]
    waiver_txt = f" · 📝 **{len(no_waiver)}** need waiver" if HAS_WAIVERS else ""
    st.markdown(f"{here}💰 **\\${w['collected_all']:g}** in · "
                f"⏳ **\\${w['outstanding_amount']:g}** owed ({w['outstanding']}){waiver_txt}")
    if not roster and not waitlist:
        st.info("No signups for this week yet.")
        return
    if any(L.awaiting_results(r) for r in waitlist):
        st.info("Lottery results aren't published for this night yet, so those players are under Waitlist.")
    f1, f2 = st.columns([6, 1])
    options = ["Owes me"] + (["Not here"] if HAS_COLS else []) + (["No waiver"] if HAS_WAIVERS else []) + ["All"]
    flt = f1.segmented_control("Show", options, default="All",
                               key="filter", label_visibility="collapsed") or "All"
    f2.button("↻", help="Refresh (pick up taps from other devices)", key="refresh")
    people = sorted(roster, key=lambda r: (not L.owes(r), r["name"].lower()))
    if flt == "Owes me":
        people = [r for r in people if L.owes(r)]
    elif flt == "Not here":
        people = [r for r in people if r.get("attended") is not True]
    elif flt == "No waiver":
        people = [r for r in people if not has_waiver(r)]
    st.caption(f"{len(people)} of {len(roster)} rostered · owes first")
    for r in people:
        player_card(r)
    with st.expander(f"Waitlist ({len(waitlist)}) — no payment owed unless pulled in"):
        for r in waitlist:
            player_card(r, waitlisted=True)


# ---------------------------------------------------------------------------
# Refunds
# ---------------------------------------------------------------------------
def refunds_page() -> None:
    refunds = L.refund_rows(rows)
    t = L.refund_totals(refunds)
    a, b = st.columns(2)
    a.metric("Refunds owed", f"${t['owed']:g}")
    b.metric("Refunded", f"${t['refunded']:g}")
    st.caption("Suggestions come from cancellations: rostered + paid/said Venmo or Zelle → owed; "
               "waitlisted, in-person or nothing declared → not needed. Tap to override.")
    if not refunds:
        st.info("No cancellations yet.")
        return
    groups = {"owed": "Owed", "refunded": "Refunded", "not_needed": "Not needed"}
    for status, label in groups.items():
        items = [r for r in refunds if r["effective_refund_status"] == status]
        if not items:
            continue
        with st.expander(f"{label} ({len(items)})", expanded=status == "owed"):
            for r in items:
                refund_card(r)


def refund_card(r: Dict) -> None:
    rid = r["id"]
    with st.container(border=True):
        suggested = "" if r.get("refund_status") else " (suggested)"
        st.markdown(f"**{esc(r['name'])}** · {L.fmt_session(pd.Timestamp(r['session_date']).date())}  \n"
                    f"{r['effective_refund_status'].replace('_', ' ')}{suggested} · "
                    f"\\${r['effective_refund_amount']:g}  \n<small>{esc(r['refund_reason'])}</small>",
                    unsafe_allow_html=True)
        if not HAS_COLS:
            return
        is_open = st.session_state.get("panel") == f"r{rid}"
        st.button("Update refund" + (" ▴" if is_open else ""), key=f"ropen{rid}", use_container_width=True,
                  on_click=toggle_panel, args=(f"r{rid}",))
        if not is_open:
            return
        amt = st.number_input("Amount $", min_value=0.0, value=float(r["effective_refund_amount"] or L.price_for(r["session_date"])),
                              step=5.0, key=f"ramt{rid}")
        when = st.date_input("Refunded on", value=datetime.now(L.TZ).date(), key=f"rdate{rid}")
        st.button(f"💸 Mark {r['name']} refunded", key=f"rdone{rid}", type="primary", use_container_width=True,
                  on_click=write_and_close, args=(rid, {
                      "refund_status": "refunded", "refund_amount": amt,
                      "refunded_at": datetime.combine(when, datetime.min.time(), L.TZ).isoformat()}))
        c1, c2 = st.columns(2)
        c1.button("Owed", key=f"rowed{rid}", use_container_width=True, on_click=write_and_close,
                  args=(rid, {"refund_status": "owed", "refund_amount": amt, "refunded_at": None}))
        c2.button("Not needed", key=f"rnn{rid}", use_container_width=True, on_click=write_and_close,
                  args=(rid, {"refund_status": "not_needed", "refund_amount": None, "refunded_at": None}))


# ---------------------------------------------------------------------------
# Season overview
# ---------------------------------------------------------------------------
def season_page() -> None:
    df = L.season_overview(rows)
    if df.empty:
        st.info("No signups yet.")
        return
    if HAS_WAIVERS:
        df.insert(1, "waiver", df["email"].map(lambda e: "✅" if e in waivers else "—"))
    t = L.refund_totals(L.refund_rows(rows))
    a, b, c = st.columns(3)
    a.metric("Collected", f"${df['collected'].sum():g}")
    b.metric("Unpaid", f"${df['owed'].sum():g}")
    c.metric("Refunds owed", f"${t['owed']:g}")
    cols = {"name": "Name", **({"waiver": "Waiver"} if HAS_WAIVERS else {}), "rostered_weeks": "Rostered", "showed_up": "Showed", "no_shows": "No-show",
            "waitlisted_weeks": "Waitlist", "cancelled": "Cancelled", "weeks_paid": "Paid wks",
            "collected": "Paid $", "owed": "Owes $", "refund_owed": "Refund owed $", "refunded": "Refunded $",
            "weeks": "Weeks", "email": "Email"}
    st.dataframe(df[list(cols)].rename(columns=cols), hide_index=True, use_container_width=True,
                 column_config={"Name": st.column_config.TextColumn(pinned=True)})
    if not HAS_COLS:
        st.caption("Attendance columns appear after the migration is run.")


# ---------------------------------------------------------------------------
# Import (Venmo statement / generic Zelle-bank CSV)
# ---------------------------------------------------------------------------
def import_page() -> None:
    if not HAS_COLS:
        st.info("Imports need the migration (payment_ref column) — run it first.")
        return
    st.caption(f"Matches incoming payments to unpaid rostered players for **{L.fmt_session(session)}** "
               "(change the week above). Nothing is saved until you confirm.")
    kind = st.radio("File type", ["Venmo statement", "Zelle / bank CSV"], horizontal=True)
    up = st.file_uploader("CSV file", type=["csv"])
    if not up:
        return
    try:
        data = up.getvalue()
        payments = L.parse_venmo_csv(data, VENMO_HANDLE) if kind == "Venmo statement" \
            else L.parse_generic_csv(data, "zelle")
    except Exception as e:
        st.error(f"Couldn't read that file: {e}")
        return
    used = {r.get("payment_ref") for r in rows if r.get("payment_ref")}
    proposals = L.match_payments(payments, rows, session, used_refs=used)
    st.write(f"{len(payments)} incoming payments in file · {len(proposals)} plausibly for this week "
             f"(by date window or a date in the note).")
    if not proposals:
        return
    roster, _ = L.build_roster(L.active_rows(rows, session))
    choices = {0: "— skip —"}
    choices.update({r["id"]: r["name"] for r in roster if not L.is_paid(r)})
    with st.form("import"):
        picks = []
        for i, m in enumerate(proposals):
            p = m["payment"]
            when = p.when.astimezone(L.TZ).strftime("%b %-d") if p.when else "?"
            warn = "" if m["amount_ok"] else f" ⚠️ amount ≠ \\${L.price_for(session):g}"
            st.markdown(f"**{esc(p.name)}** · \\${p.amount:g} · {when}{warn}  \n<small>{esc(p.note)}</small>",
                        unsafe_allow_html=True)
            default = m["row"]["id"] if m["row"] else 0
            rid = st.selectbox(f"Match ({m['score']:.0%} name match)" if m["row"] else "Match (no confident match)",
                               list(choices), index=list(choices).index(default) if default in choices else 0,
                               format_func=choices.get, key=f"imp{i}")
            picks.append((rid, p))
            st.divider()
        go = st.form_submit_button("Record selected payments", type="primary", use_container_width=True)
    if go:
        chosen = [(rid, p) for rid, p in picks if rid]
        if len({rid for rid, _ in chosen}) != len(chosen):
            st.error("The same player is selected for two payments — fix that first.")
            return
        for rid, p in chosen:
            get_db().table(TABLE).update(L.payment_update(p.source, p.amount, p.when, p.ref)).eq("id", rid).execute()
        st.session_state.flash = ("success", f"Recorded {len(chosen)} payments")
        st.rerun()


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------
def export_page() -> None:
    w = L.week_summary(rows, session)
    week = [dict(r, list="roster", status=L.payment_status(r)) for r in w["roster"]] + \
           [dict(r, list="waitlist", status="Waitlisted") for r in w["waitlist"]]
    if HAS_WAIVERS:
        week = [dict(r, waiver_signed=has_waiver(r)) for r in week]
    st.download_button(f"⬇️ {L.fmt_session(session)} CSV", pd.DataFrame(week).to_csv(index=False),
                       f"hoopla_{session}.csv", "text/csv", use_container_width=True, disabled=not week)
    st.download_button("⬇️ Whole season (all rows) CSV", pd.DataFrame(rows).to_csv(index=False),
                       "hoopla_season.csv", "text/csv", use_container_width=True, disabled=not rows)
    st.download_button("⬇️ Season overview CSV", L.season_overview(rows).to_csv(index=False),
                       "hoopla_overview.csv", "text/csv", use_container_width=True, disabled=not rows)


# ---------------------------------------------------------------------------
# Lottery (Session 2+): schedule, draw, hand edits, publish + result emails
# ---------------------------------------------------------------------------
DEFAULT_SPOTS = 18
CLOSE_DAYS_BEFORE, CLOSE_TIME = 4, time(12, 0)  # lottery entry closes at noon the Friday before each Tuesday
FIRST_NIGHT, LAST_NIGHT = date(2027, 1, 5), date(2027, 3, 2)  # Session 2, Tuesdays
STATE_BADGE = {"upcoming": "⏳ Not open yet", "open": "🎟️ Entry open", "closed": "🎲 Ready to draw",
               "published": "📣 Published", "over": "✔️ Played"}


def badge(game: Dict, at: datetime) -> str:
    state = L.game_state(game, at)
    if state == "closed" and game.get("drawn_at"):
        return "📝 Drawn, not published"
    return STATE_BADGE[state]


def email_config() -> Dict:
    try:
        cfg = dict(st.secrets["email"])
    except Exception:
        cfg = {}
    return {
        "smtp_server": cfg.get("smtp_server", "smtp.gmail.com"),
        "smtp_port": int(cfg.get("smtp_port", 587)),
        "sender_email": cfg.get("sender_email", ""),
        "sender_password": cfg.get("sender_password", ""),
        "enabled": str(cfg.get("enabled", "false")).lower() == "true",
        "test_recipient": str(cfg.get("test_recipient", "")).strip(),
    }


def send_email(to_email: str, subject: str, body: str) -> Tuple[bool, str]:
    cfg = email_config()
    if not cfg["enabled"] or not cfg["sender_email"]:
        return False, "email is turned off"
    if cfg["test_recipient"]:
        subject = f"[TEST → {to_email}] {subject}"
        to_email = cfg["test_recipient"]
    try:
        msg = MIMEText(body, "plain")
        msg["From"], msg["To"], msg["Subject"] = cfg["sender_email"], to_email, subject
        with smtplib.SMTP(cfg["smtp_server"], cfg["smtp_port"]) as server:
            server.starttls()
            server.login(cfg["sender_email"], cfg["sender_password"])
            server.send_message(msg)
        return True, ""
    except Exception as e:
        return False, str(e)


def load_templates() -> Optional[Dict[str, Dict]]:
    """Edited email wording by key, or None until 20270101000000_email_templates.sql has been run."""
    try:
        return {t["key"]: t for t in get_db().table(email_text.TABLE).select("*").execute().data or []}
    except Exception:
        return None


def save_template(key: str) -> None:
    subject = st.session_state.get(f"subject_{key}", "").strip()
    body = st.session_state[f"body_{key}"].strip()
    wrong = email_text.problems(key, subject, body)
    if wrong:
        st.session_state.flash = ("error", "Not saved. " + " ".join(wrong))
        return
    try:
        get_db().table(email_text.TABLE).upsert({"key": key, "subject": subject, "body": body,
                                                 "updated_at": datetime.now(L.TZ).isoformat()}).execute()
        st.session_state.flash = ("success", "Saved. The next email uses this text.")
    except Exception as e:
        st.session_state.flash = ("error", f"Couldn't save: {e}")


def reset_template(key: str) -> None:
    try:
        get_db().table(email_text.TABLE).delete().eq("key", key).execute()
    except Exception as e:
        st.session_state.flash = ("error", f"Couldn't reset: {e}")
        return
    st.session_state[f"subject_{key}"] = email_text.TEMPLATES[key].subject
    st.session_state[f"body_{key}"] = email_text.TEMPLATES[key].body
    st.session_state[f"reset_ok_{key}"] = False
    st.session_state.flash = ("success", "Back to the original text.")


def emails_page() -> None:
    loaded = load_templates()
    if loaded is None:
        st.warning("**Run the migration** `supabase/migrations/20270101000000_email_templates.sql` (in the "
                   "winter_hoopla repo) in the Supabase SQL Editor to edit emails. Until then you can read them here.",
                   icon="⚠️")
    saved = loaded or {}
    key = st.selectbox("Email", list(email_text.TEMPLATES), format_func=lambda k: email_text.TEMPLATES[k].title)
    original = email_text.TEMPLATES[key]
    st.caption((f"Sent: {original.when}." if original.subject else f"{original.when}.")
               + (" **You've edited this one.**" if key in saved else ""))
    if key in email_text.AUDIENCE:
        who, how = email_text.AUDIENCE[key]
        st.info(f"**Who gets it:** {who}.\n\n**How that's decided:** {how}")
    else:
        st.info("**Used in:** " + ", ".join(email_text.used_in(key)) + ".")
    now_used = saved.get(key) or {"subject": original.subject, "body": original.body}
    st.session_state.setdefault(f"body_{key}", now_used["body"])
    subject = ""
    if original.subject:
        st.session_state.setdefault(f"subject_{key}", now_used["subject"])
        subject = st.text_input("Subject", key=f"subject_{key}", disabled=loaded is None)
    body = st.text_area("Text", key=f"body_{key}", height=420 if original.subject else 200, disabled=loaded is None)
    fields = email_text.allowed(key)
    if fields:
        st.caption("Words in braces are filled in when the email is sent. You can use: "
                   + " ".join(f"`{{{f}}}`" for f in fields))
    wrong = email_text.problems(key, subject, body)
    for w in wrong:
        st.error(w)
    changed = (subject.strip(), body.strip()) != (now_used["subject"].strip(), now_used["body"].strip())
    st.button("💾 Save", type="primary", use_container_width=True, disabled=loaded is None,
              on_click=save_template, args=(key,))
    if changed and loaded is not None:
        st.caption("You have changes that aren't saved yet.")

    st.markdown("#### Preview")
    draft = dict(saved, **{key: {"subject": subject, "body": body}})
    show = key if original.subject else "spot"  # a shared piece is previewed inside an email that uses it
    preview_subject, preview_body = email_text.render(show, email_text.SAMPLE, draft)
    with st.container(border=True):
        st.text(f"Subject: {preview_subject}")
        st.text(preview_body)
    if key in saved:
        sure = st.checkbox("Replace my version with the original text", key=f"reset_ok_{key}")
        st.button("↩ Reset to original", use_container_width=True, disabled=not sure,
                  on_click=reset_template, args=(key,))


def game_rows(game: Dict) -> List[Dict]:
    return [r for r in L.active_rows(rows, game["game_date"]) if r["gender_match"] == game["gender_match"]]


def widget_key(game: Dict) -> str:
    return f"{game['game_date']}_{game['gender_match']}"


def update_game(game: Dict, values: Dict) -> None:
    get_db().table(GAMES_TABLE).update(values).eq("game_date", game["game_date"].isoformat()) \
        .eq("gender_match", game["gender_match"]).execute()


def save_ranks(ranks: Dict[int, Optional[int]], before: Dict[int, Optional[int]]) -> None:
    for rid, rank in ranks.items():
        if before.get(rid) != rank:
            get_db().table(TABLE).update({"lottery_rank": rank}).eq("id", rid).execute()


def do_draw(game: Dict) -> None:
    gr = game_rows(game)
    save_ranks(L.draw(gr, game), {r["id"]: r.get("lottery_rank") for r in gr})
    update_game(game, {"drawn_at": datetime.now(L.TZ).isoformat()})
    st.session_state.editor_v = st.session_state.get("editor_v", 0) + 1
    st.session_state.flash = ("success", "Drawn! Check the list, then publish.")


def send_unsent(game: Dict) -> None:
    """Email everyone in this game who hasn't had their result yet (safe to repeat)."""
    fresh = get_db().table(TABLE).select("*").eq("session_date", game["game_date"].isoformat()) \
        .eq("gender_match", game["gender_match"]) \
        .is_("cancelled_at", "null").execute().data or []
    saved = load_templates() or {}
    sent, failed = 0, []
    for r in L.results(fresh, game):
        if r.get("result_emailed_at"):
            continue
        subject, body = L.result_email(r, game, r["result"] == "in", r["position"], saved)
        ok, err = send_email(r["email"], subject, body)
        if ok:
            get_db().table(TABLE).update({"result_emailed_at": datetime.now(L.TZ).isoformat()}).eq("id", r["id"]).execute()
            sent += 1
        else:
            failed.append((r["name"], err))
    if failed and all(err == "email is turned off" for _, err in failed):
        st.session_state.flash = ("error", f"Email is turned off in the app's secrets, so no emails went out "
                                           f"({len(failed)} unsent). Turn it on, then tap Send unsent emails.")
    elif failed:
        st.session_state.flash = ("error", f"Sent {sent}. Couldn't email: "
                                           + "; ".join(f"{n} ({e})" for n, e in failed)
                                           + ". Tap Send unsent emails to retry.")
    else:
        st.session_state.flash = ("success", f"Sent {sent} result emails.")


def do_publish(game: Dict) -> None:
    update_game(game, {"published_at": datetime.now(L.TZ).isoformat()})
    send_unsent(game)


def add_player(game: Dict, name: str, email: str, locked: bool) -> None:
    gr = game_rows(game)
    that_night = [r for r in L.active_rows(rows, game["game_date"]) if r["email"].lower() == email.strip().lower()]
    if that_night:  # the database allows one signup per email per night
        st.session_state.flash = ("error", f"{email} is already in the {SIDE[that_night[0]['gender_match']]} session "
                                           "that night. Each email can be in one session per night.")
        return
    inserted = get_db().table(TABLE).insert({
        "session_date": game["game_date"].isoformat(), "name": name.strip(), "email": email.strip().lower(),
        "gender_match": game["gender_match"], "payment_method": None, "lottery_locked": locked,
    }).execute().data[0]
    if game.get("drawn_at") and locked:  # already drawn: put them at the top now
        everyone = gr + [dict(inserted, lottery_rank=None)]
        before = {r["id"]: r.get("lottery_rank") for r in everyone}
        wanted = dict(before)
        wanted[inserted["id"]] = 0  # ahead of #1; renumber turns this into 1 and shifts everyone down
        save_ranks(L.renumber(everyone, wanted), before)
    st.session_state.flash = ("success", f"Added {name.strip()}.")


def default_game(gs: List[Dict], at: datetime) -> int:
    for wanted in ("closed", "open", "upcoming", "published"):
        for i, g in enumerate(gs):
            if L.game_state(g, at) == wanted:
                return i
    return len(gs) - 1


def schedule_section(gs: List[Dict]) -> None:
    with st.expander("➕ Add nights", expanded=not gs):
        taken = {g["game_date"] for g in gs}
        first = max(FIRST_NIGHT, L.now().date())
        first += timedelta(days=(1 - first.weekday()) % 7)
        while first in taken:
            first += timedelta(days=7)
        with st.form("add_nights"):
            night = st.date_input("First Tuesday", value=first)
            weeks = st.number_input("Number of weeks", min_value=1, max_value=20, step=1,
                                    value=max(1, (LAST_NIGHT - first).days // 7 + 1),
                                    help="Adds this many Tuesdays in a row")
            c1, c2 = st.columns(2)
            wmp = c1.checkbox("WMP", value=True)
            mmp = c2.checkbox("MMP", value=True)
            wmp_spots = c1.number_input("WMP spots", min_value=0, value=DEFAULT_SPOTS, step=1)
            mmp_spots = c2.number_input("MMP spots", min_value=0, value=DEFAULT_SPOTS, step=1)
            o1, o2 = st.columns(2)
            opens_day = o1.date_input("All lotteries open", value=L.now().date())
            opens_time = o2.time_input("Open at", value=time(0, 0), help="Midnight today opens them right away")
            days_before = c1.number_input("Close this many days before", min_value=0, value=CLOSE_DAYS_BEFORE, step=1,
                                          help="4 = the Friday before each Tuesday")
            closes_time = c2.time_input("Close at", value=CLOSE_TIME)
            go = st.form_submit_button("Add nights", type="primary", use_container_width=True)
        if go:
            if night.weekday() != 1:
                st.error("Pick a Tuesday.")
                return
            sides = [("wmp", wmp_spots)] * wmp + [("mmp", mmp_spots)] * mmp
            if not sides:
                st.error("Pick at least one session.")
                return
            new = []
            opens = datetime.combine(opens_day, opens_time, L.TZ)
            if opens >= datetime.combine(night - timedelta(days=int(days_before)), closes_time, L.TZ):
                st.error("The first lottery would close before it opens. Check the dates.")
                return
            for d in (night + timedelta(weeks=i) for i in range(int(weeks))):
                closes = datetime.combine(d - timedelta(days=int(days_before)), closes_time, L.TZ)
                new += [{"game_date": d.isoformat(), "gender_match": side, "spots": int(spots),
                         "opens_at": opens.isoformat(), "closes_at": closes.isoformat()} for side, spots in sides]
            try:
                get_db().table(GAMES_TABLE).insert(new).execute()  # one insert: all or nothing
            except Exception as e:
                st.error(f"Couldn't add these nights (is one of them already scheduled?): {e}")
                return
            st.session_state.flash = ("success", f"Added {len(new)} sessions.")
            st.rerun()


def game_settings(game: Dict, gr: List[Dict], state: str) -> None:
    with st.expander("⚙️ Game settings"):
        with st.form(f"settings_{widget_key(game)}"):
            spots = st.number_input("Spots (organizers included)", min_value=0, value=int(game["spots"]), step=1)
            locked_dates = state in ("published", "over")
            o1, o2 = st.columns(2)
            od = o1.date_input("Opens", value=game["opens_at"].astimezone(L.TZ).date(), disabled=locked_dates)
            ot = o2.time_input("Opens at", value=game["opens_at"].astimezone(L.TZ).time(), disabled=locked_dates)
            c1, c2 = st.columns(2)
            cd = c1.date_input("Closes", value=game["closes_at"].astimezone(L.TZ).date(), disabled=locked_dates)
            ct = c2.time_input("Closes at", value=game["closes_at"].astimezone(L.TZ).time(), disabled=locked_dates)
            if state == "published":
                st.caption("Results are out: changing spots moves people between the roster and waitlist "
                           "without emailing them.")
            save = st.form_submit_button("Save settings", use_container_width=True)
        if save:
            opens, closes = datetime.combine(od, ot, L.TZ), datetime.combine(cd, ct, L.TZ)
            if closes <= opens:
                st.error("Closing time must be after opening time.")
                return
            update_game(game, {"spots": int(spots), "opens_at": opens.isoformat(), "closes_at": closes.isoformat()})
            st.session_state.flash = ("success", "Saved")
            st.rerun()
        if not gr and st.button("🗑️ Delete this game", key=f"delgame{widget_key(game)}"):
            get_db().table(GAMES_TABLE).delete().eq("game_date", game["game_date"].isoformat()) \
                .eq("gender_match", game["gender_match"]).execute()
            st.session_state.pop("lottery_pick", None)
            st.session_state.flash = ("success", "Game deleted.")
            st.rerun()


def entrant_list(game: Dict, gr: List[Dict]) -> None:
    on_time = sorted((r for r in gr if not L.is_late(r, game)), key=lambda r: r["name"].lower())
    late = [r for r in gr if L.is_late(r, game)]
    st.markdown(f"**{len(on_time)} entered** · {len(late)} late · "
                f"{sum(1 for r in gr if r.get('lottery_locked'))} locked in")
    if gr:
        st.dataframe(pd.DataFrame([{
            "Name": r["name"], "Email": r["email"],
            "Entry": "🔒 locked in" if r.get("lottery_locked") else ("late" if L.is_late(r, game) else "on time"),
        } for r in on_time + late]), hide_index=True, use_container_width=True)


def edit_draw(game: Dict, gr: List[Dict]) -> None:
    res = L.results(gr, game)
    df = pd.DataFrame([{
        "id": r["id"], "Position": r.get("lottery_rank"), "Name": r["name"],
        "Result": "✅ In" if r["result"] == "in" else f"⏸️ Waitlist #{r['position']}",
        "Locked": bool(r.get("lottery_locked")), "Late": L.is_late(r, game), "Remove": False,
        "Email": r["email"],
    } for r in res]).set_index("id")
    st.caption("Change a **Position** to move someone (they go ahead of whoever has that number), tick "
               "**Remove** to take someone out (no email), then Save. Late signups have no position and stay at "
               "the end unless you give them one.")
    edited = st.data_editor(
        df, hide_index=True, use_container_width=True,
        key=f"editor{widget_key(game)}_{st.session_state.get('editor_v', 0)}",  # new key after each save
        disabled=["Name", "Result", "Late", "Email"],
        column_order=["Position", "Name", "Remove", "Result", "Locked", "Late", "Email"],  # phone: edits first
        column_config={"Position": st.column_config.NumberColumn(min_value=1, step=1),
                       "Locked": st.column_config.CheckboxColumn(help="Skips the draw and goes to the top on a redraw")},
    )
    if st.button("💾 Save changes", use_container_width=True, key=f"savedraw{widget_key(game)}"):
        removed = [rid for rid in edited.index if edited.at[rid, "Remove"]]
        for rid in removed:
            get_db().table(TABLE).update({"cancelled_at": datetime.now(L.TZ).isoformat()}).eq("id", rid).execute()
        for rid in edited.index:
            if rid not in removed and bool(edited.at[rid, "Locked"]) != bool(df.at[rid, "Locked"]):
                get_db().table(TABLE).update({"lottery_locked": bool(edited.at[rid, "Locked"])}).eq("id", rid).execute()
        keep = [r for r in gr if r["id"] not in removed]
        wanted = {r["id"]: (None if pd.isna(edited.at[r["id"], "Position"]) else float(edited.at[r["id"], "Position"]))
                  for r in keep}
        save_ranks(L.renumber(keep, wanted), {r["id"]: r.get("lottery_rank") for r in keep})
        st.session_state.editor_v = st.session_state.get("editor_v", 0) + 1
        st.session_state.flash = ("success", "Saved")
        st.rerun()


def published_list(game: Dict, gr: List[Dict], over: bool) -> None:
    if not game.get("published_at"):  # the game's date passed before results were published
        st.info("Results weren't published for this game, so no result emails were sent.")
        entrant_list(game, gr)
        return
    res = L.results(gr, game)
    unsent = [r for r in res if not r.get("result_emailed_at")]
    st.markdown(f"**{sum(r['result'] == 'in' for r in res)}/{game['spots']} in** · "
                f"{sum(r['result'] == 'waitlist' for r in res)} waitlisted · {len(unsent)} not emailed yet")
    st.dataframe(pd.DataFrame([{
        "#": i, "Name": r["name"],
        "Result": "✅ In" if r["result"] == "in" else f"⏸️ Waitlist #{r['position']}",
        "Emailed": "✉️" if r.get("result_emailed_at") else "—", "Email": r["email"],
    } for i, r in enumerate(res, 1)]), hide_index=True, use_container_width=True)
    if over:  # too late to tell anyone they're in
        return
    if unsent and st.button(f"✉️ Send unsent emails ({len(unsent)})", type="primary", use_container_width=True):
        send_unsent(game)
        st.rerun()
    st.caption("After publishing, players remove themselves on the signup site, which moves the next person up "
               "and emails them. Track payments on **At the field**.")


def lottery_page() -> None:
    if games is None:
        st.warning("**Run the migration** `supabase/migrations/20261212000000_lottery.sql` (in the winter_hoopla "
                   "repo) in the Supabase SQL Editor to use the lottery.", icon="⚠️")
        return
    at = L.now()
    cfg = email_config()
    if cfg["enabled"] and cfg["test_recipient"]:
        st.info(f"🧪 Test mode: every email goes to {cfg['test_recipient']}.")
    elif not cfg["enabled"]:
        st.warning("Email is off (or not set up) in this app's secrets, so publishing won't email anyone.")
    if not games:
        schedule_section(games)
        return

    labels = {i: f"{L.fmt_session(g['game_date'])} · {SIDE[g['gender_match']]} · {badge(g, at)}" for i, g in enumerate(games)}
    # Remember the pick by date and side: labels change after a draw/publish, which resets a keyed selectbox.
    keys = [L.game_key(g) for g in games]
    picked = st.session_state.get("lottery_pick")
    i = st.selectbox("Game", list(labels), format_func=labels.get, label_visibility="collapsed",
                     index=keys.index(picked) if picked in keys else default_game(games, at))
    st.session_state.lottery_pick = keys[i]
    game = games[i]
    state = L.game_state(game, at)
    gr = game_rows(game)
    fmt = lambda dt: dt.astimezone(L.TZ).strftime("%a %b %-d, %-I:%M").replace(":00", "") + dt.astimezone(L.TZ).strftime("%p").lower()
    st.markdown(f"### {L.game_label(game)} · {game['game_date'].strftime('%b %-d')}")
    st.caption(f"Entry {fmt(game['opens_at'])} → {fmt(game['closes_at'])} · {game['spots']} spots · "
               f"{badge(game, at)}")

    if state in ("upcoming", "open"):
        entrant_list(game, gr)
        st.caption(f"You can draw once entry closes ({fmt(game['closes_at'])}).")
    elif state == "closed" and not game.get("drawn_at"):
        entrant_list(game, gr)
        n_entered = sum(1 for r in gr if not L.is_late(r, game))
        if st.button(f"🎲 Draw the lottery ({n_entered} entered, {game['spots']} spots)", type="primary",
                     use_container_width=True, disabled=not gr):
            do_draw(game)
            st.rerun()
    elif state == "closed":
        edit_draw(game, gr)
        st.divider()
        c1, c2 = st.columns(2)
        sure = c1.checkbox("Replace this order with a new random draw", key=f"redraw_ok{widget_key(game)}")
        if c2.button("🎲 Redraw", disabled=not sure, use_container_width=True):
            do_draw(game)
            st.rerun()
        checked = st.checkbox("I've checked the list. Show it on the site and email everyone.",
                              key=f"publish_ok{widget_key(game)}")
        if st.button(f"📣 Publish & email {len(gr)} people", type="primary", disabled=not checked,
                     use_container_width=True):
            do_publish(game)
            st.rerun()
    else:
        published_list(game, gr, over=state == "over")

    if state != "over":
        with st.expander("➕ Add a player (e.g. an organizer)"):
            with st.form(f"addplayer{widget_key(game)}", clear_on_submit=True):
                name = st.text_input("Name")
                email = st.text_input("Email")
                locked = st.checkbox("Lock in: skip the lottery and go to the top of the list", value=True,
                                     disabled=state == "published")
                add = st.form_submit_button("Add", use_container_width=True)
            if add:
                if not name.strip() or "@" not in email:
                    st.error("Enter a name and email.")
                else:
                    add_player(game, name, email, locked and state != "published")
                    st.rerun()
            if state == "published":
                st.caption("Results are out, so new players go to the end of the waitlist. "
                           "Tap Send unsent emails to tell them their position.")
    game_settings(game, gr, state)
    schedule_section(games)


{"Lottery": lottery_page, "Emails": emails_page, "At the field": field_page, "Refunds": refunds_page, "Season": season_page,
 "Import": import_page, "Export": export_page}[page]()
