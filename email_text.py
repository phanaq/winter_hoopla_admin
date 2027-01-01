"""Wording of every automatic email. Identical in winter_hoopla and winter_hoopla_admin: change both together.

These are the ORIGINAL texts. The organizer edits them on the admin app's Emails page, which saves to the
`email_templates` table; a saved version is used instead of the original here.

{words} in braces are filled in when the email is sent. {payment}, {waiver}, {bonus} and {signoff} are shared
pieces with their own entry, so changing one changes every email that uses it.
"""
import re
from typing import Dict, List, NamedTuple, Tuple

TABLE = "email_templates"


class Template(NamedTuple):
    title: str
    when: str
    subject: str  # empty for the shared pieces
    body: str
    fields: Tuple[str, ...]


_LIST = ("The whole list is everyone with **Session 2** ticked in the signup Google Sheet, plus anyone currently signed up "
         "for a Session 2 night. Anyone with **No emails** ticked in the sheet is left out.")

# Who gets each email, and how that's decided. Keep in step with app.py, admin.py and reminders.py.
AUDIENCE: Dict[str, Tuple[str, str]] = {
    "spot": ("Each player with a spot in that session",
             "Players are put in lottery order, with late signups at the end in the order they signed up. The first 18 "
             "(or however many spots are set in Game settings) have a spot. Anyone already sent their result is skipped."),
    "waitlist": ("Each player on the waitlist for that session",
                 "Everyone after the last spot, in the same order. Anyone already sent their result is skipped."),
    "moved_up": ("The one player who moves up",
                 "When someone with a spot removes themselves on the signup site after results are out, the first person "
                 "on the waitlist gets the spot. Nobody is emailed if the waitlist is empty."),
    "dropped": ("The player who dropped out, with a copy to winterhoopla@gmail.com",
                "They had a spot and removed themselves on the signup site after results were out. Removing someone in "
                "this admin app doesn't email them."),
    "left_waitlist": ("The player who left the waitlist",
                      "They were on the waitlist and removed themselves on the signup site after results were out. Leaving "
                      "a lottery before results doesn't send an email."),
    "tuesday": ("Everyone with a spot that night, not the waitlist",
                "Checked when the email goes out, so it includes anyone who moved up and leaves out anyone who dropped "
                "out. WMP and MMP get separate emails. A session is skipped if its results aren't published."),
    "wednesday": ("The whole list", _LIST + " People already signed up for that night get it too."),
    "friday": ("People on the whole list who match a session with open spots, except anyone already signed up that night",
               "If only WMP has spots, it goes to people whose **Gender match** in the sheet is WMP, and the same for MMP. "
               "If both have spots, it goes to everyone. A blank Gender match counts as both, and people who aren't in "
               "the sheet go by the session they've signed up for. " + _LIST + " Anyone playing or waitlisted in either session that night is left out too. It's only sent once "
               "both sessions are published and at least one has open spots."),
}

PIECES = ("payment", "waiver", "bonus", "signoff")
_GAME = ("name", "session", "date", "time")

TEMPLATES: Dict[str, Template] = {
    "spot": Template(
        "Got a spot", "When you publish results, or when someone signs up later and a spot is open",
        "Winter Hoopla - You're in for {date}",
        """Hi {name},

You have a spot in the {session} session on {date}!

Session: {session} Winter Hoopla indoor goaltimate
Date/Time: {date}, {time}
Location: ComEd Rec Center Indoor Turf

{bonus}

{payment}

{waiver}

If you can't make it, please remove your signup at https://winter-hoopla.streamlit.app/ so the next person on the waitlist gets your spot. If you've already paid, Annie will refund you as soon as she can.

See you on the field!
{signoff}""", _GAME),
    "waitlist": Template(
        "Waitlisted", "When you publish results, or when someone signs up later and it's full",
        "Winter Hoopla - Waitlisted for {date}",
        """Hi {name},

You're #{position} on the waitlist for the {session} session on {date}. If you are moved up from the waitlist we will send you an email.

Session: {session} Winter Hoopla indoor goaltimate
Date/Time: {date}, {time}
Location: ComEd Rec Center Indoor Turf

If you no longer want a spot, please remove yourself from the waitlist at https://winter-hoopla.streamlit.app/.

{signoff}""", _GAME + ("position",)),
    "moved_up": Template(
        "Moved up from the waitlist", "When someone drops out and this player gets their spot",
        "Winter Hoopla - You have a spot for {date}",
        """Hi {name},

A spot opened up and you've been moved off the waitlist. You now have a spot in the {session} session on {date}.

Session: {session} Winter Hoopla indoor goaltimate
Date/Time: {date}, {time}
Location: ComEd Rec Center Indoor Turf

{bonus}

{payment}

{waiver}

If you can't make it, please remove your signup at https://winter-hoopla.streamlit.app/ so the next person on the waitlist gets your spot. If you've already paid, Annie will refund you as soon as she can.

See you on the field!
{signoff}""", _GAME),
    "dropped": Template(
        "Gave up a spot", "When someone with a spot removes themselves. You're copied",
        "Winter Hoopla - Cancellation confirmed for {date}",
        """Hi {name},

Your cancellation for the {session} session on {date} went through. You're no longer signed up.

Payment: if you already paid, Annie will refund your payment as soon as she can.

Details:
Name: {name}
Email: {email}
Session: Tuesday {session}
Removed at: {removed_at}
Moved up from the waitlist: {moved_up}

Hope to see you another week!
{signoff}""", _GAME + ("email", "removed_at", "moved_up")),
    "left_waitlist": Template(
        "Left the waitlist", "When someone on the waitlist removes themselves",
        "Winter Hoopla - Removed from the waitlist for {date}",
        """Hi {name},

You've been removed from the waitlist for the {session} session on {date}. No payment was taken, so there's nothing to refund.

Hope to see you another week!
{signoff}""", _GAME),
    "tuesday": Template(
        "Tuesday reminder", "Tuesday about 8am, to everyone with a spot that night (one email to all, so no names)",
        "Winter Hoopla - Reminder: you're playing tonight, {date}",
        """Hi,

Quick reminder that you have a spot in the {session} session tonight, {date}.

Time: {time}
Location: ComEd Rec Center Indoor Turf

{bonus}

If you can't make it, please remove yourself at https://winter-hoopla.streamlit.app/ as soon as you can so the next person on the waitlist gets your spot.

Please bring a light, a dark, and water. Molded plastic or turf cleats are fine.

If you haven't paid yet: {payment}

{waiver}

See you tonight!
{signoff}""", ("session", "date", "time")),
    "wednesday": Template(
        "Wednesday: signups are open", "Wednesday about 10am, to the whole list",
        "Winter Hoopla - Lottery signups are open for {date}",
        """Hi,

Lottery signups are open for Winter Hoopla on {date} at ComEd Rec Center Indoor Turf:
{session_times}

Sign up by {closes}: https://winter-hoopla.streamlit.app/

On Friday afternoon we'll email everyone who entered to say whether they have a spot or are on the waitlist. When you sign up has no bearing on your chances. You can sign up for later weeks too.

Already signed up? You're all set. If your plans have changed, please remove yourself at the same link.

{signoff}

Don't want these emails? Reply and we'll take you off the list.""", ("date", "session_times", "closes")),
    "friday": Template(
        "Friday: spots still open", "Friday about 3pm, only if spots are left",
        "Winter Hoopla - {open_sessions} spots available for {date}",
        """Hi,

The lottery has run for {date} and there's still room to play:
{open_spots}

Spots are first come, first served now. Sign up here: https://winter-hoopla.streamlit.app/

Location: ComEd Rec Center Indoor Turf

{signoff}

Don't want these emails? Reply and we'll take you off the list.""", ("date", "open_sessions", "open_summary", "open_spots")),
    "payment": Template(
        "Shared piece: payment", "Used in the emails about having a spot", "",
        """We recommend $18 per night, but pay what you can, no questions asked. Please pay beforehand if possible, or at the field:
- Zelle ID: WinterHoopla. Please include the date of play in your payment description. Use the Zelle ID, link or QR code on the signup page, NOT an email address. Zelle payments sent to an email address will not go through.
- Venmo: @aphan. Please include the date of play in your payment description.
- Cash in person at the field""", ()),
    "waiver": Template(
        "Shared piece: waiver", "Used in the emails about having a spot", "",
        "If you haven't signed a waiver yet, please email us a signed copy or bring one with you: "
        "https://drive.google.com/file/d/1CbCuJlXK6deAakxhakcUkkTF7jypE3Np/view?usp=sharing", ()),
    "bonus": Template(
        "Shared piece: bonus session", "Used in the emails about having a spot, January nights only", "",
        "Bonus: there's a mixed/pickup session from 8:30 - 9:00pm, free for everyone playing in either the WMP or "
        "MMP session that night.", ()),
    "signoff": Template("Shared piece: sign-off", "At the end of every email", "",
                        "- Annie\n\n(This is an automated email.)", ()),
}

SAMPLE = {
    "name": "Alex", "session": "WMP", "date": "Tuesday, January 12", "time": "7:00 - 8:30pm", "position": "3",
    "email": "alex@example.com", "removed_at": "Sunday, January 10 at 4:15pm", "moved_up": "Sam",
    "session_times": "- WMP: 7:00 - 8:30pm\n- MMP: 9:00 - 10:30pm", "closes": "Friday, January 8 at 12:00pm",
    "open_sessions": "MMP", "open_summary": "2 spots in MMP", "open_spots": "- MMP, 9:00 - 10:30pm: 2 spots open",
}

_FIELD = re.compile(r"\{(\w+)\}")


def allowed(key: str) -> Tuple[str, ...]:
    return TEMPLATES[key].fields + (() if key in PIECES else PIECES)


def used_in(piece: str) -> List[str]:
    """Titles of the emails whose original text includes a shared piece."""
    return [t.title for t in TEMPLATES.values() if "{%s}" % piece in t.body]


def problems(key: str, subject: str, body: str) -> List[str]:
    """Why this version can't be saved, in plain words."""
    out = []
    if not body.strip():
        out.append("The text is empty.")
    if TEMPLATES[key].subject and not subject.strip():
        out.append("The subject is empty.")
    for text, ok in ((subject, TEMPLATES[key].fields), (body, allowed(key))):
        unknown = sorted(set(re.findall(r"\{[^{}\n]*\}", text)) - {"{%s}" % f for f in ok})
        if unknown:
            out.append(f"{', '.join(unknown)} can't be used here. Check the spelling, or remove the braces.")
    return out


def render(key: str, values: Dict[str, str], saved: Dict[str, Dict], bonus: bool = True) -> Tuple[str, str]:
    """(subject, body). `saved` maps a template key to its edited {"subject", "body"}; others use the original."""
    def text(k: str, part: str) -> str:
        return (saved.get(k) or {}).get(part) or getattr(TEMPLATES[k], part)

    filled = {k: str(v) for k, v in values.items()}
    filled.update({p: text(p, "body").strip() for p in PIECES})
    if not bonus:
        filled["bonus"] = ""
    fill = lambda s: _FIELD.sub(lambda m: filled.get(m.group(1), m.group(0)), s)
    subject = " ".join(fill(text(key, "subject")).split())  # a subject has to be one line
    body = text(key, "body").replace("\r\n", "\n").strip()
    return subject, re.sub(r"\n{3,}", "\n\n", fill(body))
