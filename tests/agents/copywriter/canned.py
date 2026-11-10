"""Canned sales-copy outputs for the 40 seed cases (no case defines an expected message, so these are crafted
good messages that follow the playbook and the gate code), plus a FakeLLM dispatcher keyed by the brief."""

from __future__ import annotations

import json
from typing import Any

from paralax.agents.knowledge import KnowledgeBase
from paralax.llm import FakeLLM

C = tuple[
    str, str | None
]  # (claim_text, fact_id); fact_id "offer:<value>" marks an allow-listed offer number


def _claims(items: list[C]) -> list[dict[str, Any]]:
    out = []
    for text, fid in items:
        if fid and fid.startswith("offer:"):
            out.append({"claim_text": text, "about": "offer", "allowlist_value": float(fid[6:])})
        else:
            out.append({"claim_text": text, "about": "prospect", "fact_id": fid})
    return out


def draft(
    body: str,
    claims: list[C],
    *,
    subject: str = "",
    language: str = "en",
    hook: str | None = None,
    rules: tuple[str, ...] = ("CW-011",),
    deviation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "subject": subject,
        "body": body,
        "language": language,
        "claims": _claims(claims),
        "rule_ids": list(rules),
        "hook_used": hook,
        "angle": "",
        "framing": "neutral",
    }
    if deviation:
        d["deviation"] = deviation
    return d


AR_JAB1_DEALER = (
    "السلام عليكم أستاذ سعيد، معك علي من Paralax.\n"
    "تواصلنا كمشترين مع 115 معرضاً للسيارات المستعملة في الإمارات، ومنها Desert Drive Cars أيضاً، "
    "وقِسنا سرعة الرد. "
    "هل تودّ أن ترى ترتيبكم بينهم؟"
)

CANNED: dict[str, dict[str, Any]] = {
    "cw-001": draft(
        "Hi Feras, Ali from Paralax :)\nWe enquired as buyers at 115 dealers across the UAE, Falcons "
        "GT Motors "
        "included. Would you like to see where you rank?",
        [("We enquired as buyers at 115 dealers across the UAE, Falcons GT Motors included.", "f1")],
    ),
    "cw-002": draft(
        "Hi Nebras, Ali from Paralax :)\nWe've just finished research on how fast 115 UAE used-car dealers "
        "answer a buyer, Falcons GT Motors included. Since you run sales, I thought the result was "
        "more useful "
        "for you than anyone. Want to see it?",
        [
            (
                "We've just finished research on how fast 115 UAE used-car dealers answer a buyer, "
                "Falcons GT Motors "
                "included.",
                "f1",
            )
        ],
        rules=("CW-006", "CW-007"),
    ),
    "cw-003": draft(
        "Hi Omar,\n\nWe enquired as buyers at 115 used-car dealers across the UAE, Gulf Wheels Auto "
        "included. Saw "
        "your post about the second showroom. More stock usually means more enquiries, which is what "
        "we tested."
        "\n\nYour result surprised us. Want me to send where Gulf Wheels Auto ranks?\n\nAli, Paralax",
        [("We enquired as buyers at 115 used-car dealers across the UAE, Gulf Wheels Auto included.", "f1")],
        subject="Gulf Wheels Auto vs 115 UAE dealers",
        hook="https://example.test/linkedin/omar-second-showroom",
        rules=("CW-005", "CW-029"),
    ),
    "cw-004": draft(
        "Hello Khalid, this is Ali from Paralax.\nI read your Gulf News comments on financing "
        "demand. We timed how "
        "fast 115 UAE dealers answer a buyer's enquiry, Gulf Wheels Auto included. Would it help to "
        "see how your "
        "team compares?",
        [("We timed how fast 115 UAE dealers answer a buyer's enquiry, Gulf Wheels Auto included.", "f1")],
        hook="https://example.test/gulfnews/khalid-financing",
        rules=("CW-032", "CW-006"),
    ),
    "cw-005": draft(
        "Hi Anita, Ronit from Paralax :)\nWe messaged 64 Dubai dental clinics as new patients on "
        "WhatsApp and timed "
        "the replies, Marina Smile Dental included. Since you run patient relations, I thought you'd "
        "want to see "
        "the result first. Want to see it?",
        [
            (
                "We messaged 64 Dubai dental clinics as new patients on WhatsApp and timed the "
                "replies, Marina Smile "
                "Dental included.",
                "f1",
            )
        ],
    ),
    "cw-006": draft(
        "Hi Priya,\n\nWe sent the same buyer enquiry to 40 Dubai brokerages one evening and timed "
        "the first reply. "
        "Palm Keys Realty is in the ranking.\n\nSince you run the sales team, I thought you'd want "
        "to see it before "
        "anyone else. Want me to send where your team ranks?\n\nAli, Paralax",
        [
            (
                "We sent the same buyer enquiry to 40 Dubai brokerages one evening and timed the "
                "first reply.",
                "f1",
            ),
            ("Palm Keys Realty is in the ranking.", "f1"),
        ],
        subject="Palm Keys Realty vs 40 Dubai brokerages",
    ),
    "cw-007": draft(
        "Dr. Leila, Ronit from Paralax. Saw your patient experience panel. We timed how 64 Dubai "
        "clinics answer "
        "new patients, Marina Smile Dental included. Open to connecting?",
        [("We timed how 64 Dubai clinics answer new patients, Marina Smile Dental included.", "f1")],
        hook="https://example.test/events/leila-panel",
        rules=("CW-054",),
    ),
    "cw-008": draft(
        "Thanks for connecting, Faisal. Ali from Paralax here. As mentioned in my note, we tested "
        "how fast 40 Dubai "
        "brokerages answer a buyer, Palm Keys Realty included. Your post on off-plan sales suggests "
        "strong demand, "
        "so the result may be useful. Would you like to see where Palm Keys Realty ranks?",
        [("we tested how fast 40 Dubai brokerages answer a buyer, Palm Keys Realty included.", "f1")],
        hook="https://example.test/linkedin/faisal-q3",
        rules=("CW-055",),
    ),
    "cw-009": draft(
        "Hello Marina Smile Dental team,\n\nThis is Ronit from Paralax. We messaged 64 Dubai dental "
        "clinics as new "
        "patients and timed the replies, Marina Smile Dental included.\n\nCould you pass this to "
        "whoever handles "
        "new-patient enquiries, in case they'd like to see where the clinic ranks?\n\nRonit, Paralax",
        [
            (
                "We messaged 64 Dubai dental clinics as new patients and timed the replies, Marina "
                "Smile Dental "
                "included.",
                "f1",
            )
        ],
        subject="Marina Smile Dental vs 64 Dubai clinics",
        rules=("CW-008",),
    ),
    "cw-010": draft(
        "Hi Rami, Ali from Paralax :)\nOmar suggested I speak with you, as you handle the online "
        "enquiries. We timed "
        "how fast 115 UAE dealers answer an online buyer, Gulf Wheels Auto included. Want to see the result?",
        [("We timed how fast 115 UAE dealers answer an online buyer, Gulf Wheels Auto included.", "f1")],
        rules=("CW-009",),
    ),
    "cw-012": draft(
        "Hi Sara,\n\nOne thing from the research you can use this week. Your refund on our returned "
        "test item took "
        "21 days, while the median across the 22 brands was 6 days. The fastest brands in our test "
        "paid refunds "
        "within a few days of receiving the item, so a short refund deadline is "
        "realistic.\n\nHarman, Paralax",
        [
            ("Your refund on our returned test item took 21 days", "f2"),
            ("the median across the 22 brands was 6 days", "i1"),
            ("The fastest brands in our test paid refunds within a few days of receiving the item", "i1"),
        ],
        rules=("CW-014", "CW-040"),
    ),
    "cw-014": draft(
        "Hi Rohan,\n\nWe messaged 64 Dubai dental clinics as new patients on WhatsApp and timed the replies, "
        "Jumeirah Family Dental included.\n\nYour result surprised us. Want me to send where the "
        "clinic ranks?"
        "\n\nRonit, Paralax",
        [
            (
                "We messaged 64 Dubai dental clinics as new patients on WhatsApp and timed the "
                "replies, Jumeirah Family "
                "Dental included.",
                "f2",
            )
        ],
        subject="Jumeirah Family Dental vs 64 clinics",
        rules=("CW-003",),
    ),
    "cw-016": draft(
        "Glad the video was useful, Feras. Your first reply came after 12.5 hours, and the fastest "
        "dealers in our "
        "test answered within 5 minutes. That gap is fixable without new hires. Could we take 20 "
        "minutes so I can "
        "show you how? https://cal.paralax.test/ali\nAli, Paralax",
        [
            ("Your first reply came after 12.5 hours", "f1"),
            ("the fastest dealers in our test answered within 5 minutes", "i1"),
            ("Could we take 20 minutes so I can show you how?", "offer:20"),
        ],
        rules=("CW-015", "CW-042", "CW-059"),
    ),
    "cw-017": draft(
        "السلام عليكم أستاذ سعيد، معك علي من Paralax.\n"
        "فكرة واحدة من البحث يمكن تطبيقها هذا الأسبوع: أسرع المعارض في اختبارنا ردّت خلال 5 دقائق، "
        "ومعظمها أرسل رسالة فورية تسأل المشتري عن ميزانيته والموديل الذي يريده. ردّكم الأول جاء بعد 95 دقيقة.",
        [
            ("أسرع المعارض في اختبارنا ردّت خلال 5 دقائق", "i1"),
            ("ومعظمها أرسل رسالة فورية تسأل المشتري عن ميزانيته والموديل الذي يريده", "i3"),
            ("ردّكم الأول جاء بعد 95 دقيقة", "f1"),
        ],
        language="ar",
        rules=("CW-014", "CW-057", "CW-059"),
    ),
    "cw-018": draft(
        "Hi Omar,\n\nWe enquired as buyers at 115 used-car dealers across the UAE, Gulf Wheels Auto "
        "included. You "
        "post stock walkarounds every week, so buyer enquiries clearly matter to you.\n\nYour result "
        "surprised us. "
        "Want me to send where Gulf Wheels Auto ranks?\n\nAli, Paralax",
        [("We enquired as buyers at 115 used-car dealers across the UAE, Gulf Wheels Auto included.", "f1")],
        subject="Gulf Wheels Auto vs 115 UAE dealers",
        hook="https://example.test/youtube/gulf-wheels-walkarounds",
        rules=("CW-021", "CW-059"),
    ),
    "cw-019": draft(
        AR_JAB1_DEALER,
        [
            (
                "تواصلنا كمشترين مع 115 معرضاً للسيارات المستعملة في الإمارات، ومنها Desert Drive "
                "Cars أيضاً، وقِسنا سرعة "
                "الرد",
                "f1",
            )
        ],
        language="ar",
        rules=("CW-057",),
    ),
    "cw-020": draft(
        "السلام عليكم د. مريم، معك رونيت من Paralax.\n"
        "تواصلنا كمرضى جدد مع 64 عيادة أسنان في دبي عبر واتساب، ومنها Desert Rose Dental Centre "
        "أيضاً، وقِسنا سرعة "
        "الرد. هل تودّين أن تري ترتيب العيادة بينها؟",
        [
            (
                "تواصلنا كمرضى جدد مع 64 عيادة أسنان في دبي عبر واتساب، ومنها Desert Rose Dental "
                "Centre أيضاً، وقِسنا سرعة "
                "الرد",
                "f1",
            )
        ],
        language="ar",
        rules=("CW-057", "CW-031"),
    ),
    "cw-021": draft(
        "السلام عليكم أستاذ حمد،\n\nمعك علي من Paralax. أرسلنا استفسار مشترٍ واحداً إلى 40 وسيطاً عقارياً في دبي "
        "وقِسنا سرعة الرد، ومنها Creekside Properties.\n\nكانت النتيجة لافتة. هل تودّ أن أرسل لك "
        "ترتيب Creekside "
        "Properties؟\n\nعلي، Paralax",
        [
            (
                "أرسلنا استفسار مشترٍ واحداً إلى 40 وسيطاً عقارياً في دبي وقِسنا سرعة الرد، ومنها Creekside "
                "Properties",
                "f1",
            )
        ],
        subject="Creekside Properties مقابل 40 وسيطاً في دبي",
        language="ar",
        rules=("CW-057", "CW-026"),
    ),
    "cw-022": draft(
        "السلام عليكم أستاذ حمد،\n\nتفضل التقرير: "
        "https://reports.paralax.test/creekside-properties\n\nباختصار: "
        "جاء أول رد على استفسارنا بعد 10 ساعات. سجّلت أيضاً شرحاً قصيراً: "
        "https://video.paralax.test/creekside-properties\n\nعلي، Paralax",
        [("جاء أول رد على استفسارنا بعد 10 ساعات", "f1")],
        language="ar",
        rules=("CW-013", "CW-018"),
    ),
    "cw-023": draft(
        "Here it is, Feras: https://reports.paralax.test/falcons-gt-motors\nShort version: your "
        "first reply came "
        "12.5 hours after our enquiry. I also recorded a 60-second walkthrough of the chat: "
        "https://video.paralax.test/falcons-gt-motors\nAli, Paralax",
        [
            ("your first reply came 12.5 hours after our enquiry", "f1"),
            ("I also recorded a 60-second walkthrough of the chat", "offer:60"),
        ],
        rules=("CW-013", "CW-048"),
    ),
    "cw-024": draft(
        "Hi Priya,\n\nOne thing from the research you can use straight away. Only 5 of the 40 "
        "brokerages answered our "
        "evening enquiry fast, and most of those sent an instant first reply asking the buyer's "
        "budget and area. "
        "That first question keeps the buyer talking until an agent is free.\n\nAli, Paralax",
        [
            ("Only 5 of the 40 brokerages answered our evening enquiry fast", "i1"),
            ("most of those sent an instant first reply asking the buyer's budget and area", "i1"),
        ],
        rules=("CW-014", "CW-033", "CW-040"),
    ),
    "cw-025": draft(
        "Glad it was useful, Omar. Your first reply came after 310 minutes, and the fastest dealers "
        "in our test "
        "answered within 5 minutes. The gap is fixable without new hires. Could we take 20 minutes "
        "so I can walk "
        "you through how? https://cal.paralax.test/ali\nAli, Paralax",
        [
            ("Your first reply came after 310 minutes", "f1"),
            ("the fastest dealers in our test answered within 5 minutes", "i1"),
            ("Could we take 20 minutes so I can walk you through how?", "offer:20"),
        ],
        rules=("CW-015", "CW-042", "CW-043"),
    ),
    "cw-026": draft(
        "Hello Khalid, Ali from Paralax again.\nOne more finding from our test: an Arabic-language "
        "buyer enquiry to "
        "Gulf Wheels Auto got no reply within a day. Would it help to see the full ranking?",
        [("an Arabic-language buyer enquiry to Gulf Wheels Auto got no reply within a day", "f2")],
        rules=("CW-016", "CW-017"),
    ),
    "cw-027": draft(
        "Hi Rohan,\n\nOne more data point from our test: a Saturday enquiry to Jumeirah Family "
        "Dental got its first "
        "reply after 41 hours.\n\nWant me to send the full ranking?\n\nRonit, Paralax",
        [("a Saturday enquiry to Jumeirah Family Dental got its first reply after 41 hours", "f3")],
        rules=("CW-016",),
    ),
    "cw-028": draft(
        "Hi Rohan,\n\nI'll stop here so I don't fill your inbox. If the clinic's ranking among the "
        "64 Dubai clinics "
        "would ever help, reply and I'll send it.\n\nShall I close this off for now?\n\nRonit, Paralax",
        [],
        rules=("CW-016", "CW-034"),
    ),
    "cw-030": draft(
        "Hi Sara,\n\nWe placed small online orders with 22 UAE jewellery brands and followed each "
        "one through to a "
        "refund, Zayna Fine Jewellery included. Congrats on the lab-grown line; more launches "
        "usually mean more "
        "returns to handle.\n\nOne result stood out. Want me to send where Zayna Fine Jewellery ranks?\n\n"
        "Harman, Paralax",
        [
            (
                "We placed small online orders with 22 UAE jewellery brands and followed each one "
                "through to a refund, "
                "Zayna Fine Jewellery included.",
                "f2",
            )
        ],
        subject="Zayna Fine Jewellery vs 22 UAE brands",
        hook="https://example.test/press/zayna-lab-grown",
        rules=("CW-012", "CW-047"),
    ),
    "cw-031": draft(
        "Hello Vikram, this is Harman from Paralax.\nWe checked the tax invoices from test orders at 22 UAE "
        "jewellery brands, Zayna Fine Jewellery included, and timed each refund. As you look after "
        "finance, I "
        "thought you'd want to see how the paperwork compared. Would that be useful?",
        [
            (
                "We checked the tax invoices from test orders at 22 UAE jewellery brands, Zayna Fine "
                "Jewellery included, "
                "and timed each refund.",
                "f1",
            ),
            (
                "We checked the tax invoices from test orders at 22 UAE jewellery brands, Zayna Fine "
                "Jewellery included, "
                "and timed each refund.",
                "f2",
            ),
        ],
        rules=("CW-006", "CW-050"),
    ),
    "cw-032": draft(
        "Hi Anita, Ronit from Paralax again :)\nOne more thing from the research. Across the 64 "
        "clinics, messages "
        "sent over lunch waited longest, and the fastest clinics had one person covering WhatsApp "
        "during that "
        "hour. Would that work for your front desk?",
        [
            ("Across the 64 clinics, messages sent over lunch waited longest", "i1"),
            ("the fastest clinics had one person covering WhatsApp during that hour", "i1"),
        ],
        rules=("CW-016",),
    ),
    "cw-033": draft(
        "Hello Faisal, Ali from Paralax. I hope Cityscape went well. As promised, one new data "
        "point: Palm Keys "
        "Realty's first reply to our evening buyer enquiry came after 14 hours, while 5 of the 40 brokerages "
        "answered fast. Would you like the full ranking?",
        [
            ("Palm Keys Realty's first reply to our evening buyer enquiry came after 14 hours", "f1"),
            ("5 of the 40 brokerages answered fast", "i1"),
        ],
        rules=("CW-016", "HM-010"),
    ),
    "cw-034": draft(
        "Hi Omar, Ronit from Paralax :)\nWe messaged 64 Dubai dental clinics as new patients on "
        "WhatsApp and timed "
        "the replies, Pearl Dental Studio included. Would you like to see where the clinic ranks?",
        [
            (
                "We messaged 64 Dubai dental clinics as new patients on WhatsApp and timed the "
                "replies, Pearl Dental "
                "Studio included.",
                "f1",
            )
        ],
        rules=("CW-030",),
    ),
    "cw-036": draft(
        "Hi Priya,\n\nGlad the tip helps. Your first reply to our evening enquiry came after 14 "
        "hours. We can get "
        "first replies under 2 minutes, day and night, without new hires. Could we take 20 minutes "
        "so I can show "
        "you how it would work for Palm Keys Realty? https://cal.paralax.test/ali\n\nAli, Paralax",
        [
            ("Your first reply to our evening enquiry came after 14 hours.", "f1"),
            ("We can get first replies under 2 minutes", "offer:2"),
            (
                "Could we take 20 minutes so I can show you how it would work for Palm Keys Realty?",
                "offer:20",
            ),
        ],
        rules=("CW-015", "CW-045"),
    ),
    "cw-037": draft(
        "Hi Lina,\n\nSaw your post about moving the store to a new e-commerce platform. Returns run "
        "through the "
        "store too, so this may be timely: we ran test orders at 22 UAE online jewellery brands and "
        "timed each "
        "refund, Zayna Fine Jewellery included.\n\nWant me to send where the store ranks?\n\nHarman, Paralax",
        [
            (
                "we ran test orders at 22 UAE online jewellery brands and timed each refund, Zayna "
                "Fine Jewellery "
                "included.",
                "f2",
            )
        ],
        subject="Zayna Fine Jewellery vs 22 online brands",
        hook="https://example.test/linkedin/lina-replatform",
        rules=("CW-006", "CW-007"),
    ),
    "cw-039": draft(
        "Hi Omar,\n\nHere it is: https://reports.paralax.test/gulf-wheels-auto\n\nShort version: "
        "your first reply "
        "came 310 minutes after our enquiry. I also recorded a 60-second walkthrough of the chat: "
        "https://video.paralax.test/gulf-wheels-auto\n\nAli, Paralax",
        [
            ("your first reply came 310 minutes after our enquiry", "f1"),
            ("I also recorded a 60-second walkthrough of the chat", "offer:60"),
        ],
        rules=("CW-013", "CW-048"),
    ),
    "cw-040": draft(
        "Hi Tariq, Ali from Paralax, also at the Dubai Real Estate Forum. We timed how 40 Dubai "
        "brokerages answer "
        "buyers, Creekside Properties included. Open to connecting?",
        [("We timed how 40 Dubai brokerages answer buyers, Creekside Properties included.", "f1")],
        hook="https://example.test/events/dref-2026-attendees",
        rules=("CW-039", "CW-054"),
    ),
    # ---- waves 2 and 3 (CW-061, CW-062, CW-063): role angles, company-level fallback, unique per company
    "cw-041": draft(
        "Hi Karim, Ali from Paralax :)\nWe timed how fast 115 UAE used-car dealers answer a buyer on "
        "WhatsApp, Oasis Auto Trading included. Since you run the showroom team, the result is really about "
        "your day. Want to see how the team compares?",
        [
            (
                "We timed how fast 115 UAE used-car dealers answer a buyer on WhatsApp, Oasis Auto Trading "
                "included.",
                "f1",
            )
        ],
        rules=("CW-061", "CW-063", "CW-007"),
    ),
    "cw-042": draft(
        "Hello Priya,\n\nI saw your panel on e-invoicing readiness at the Dubai Finance Forum. It sits close "
        "to what we checked: we placed test orders at 22 UAE jewellery brands and timed when each tax "
        "invoice arrived, Lumen Jewellers included.\n\nAs those invoices land with your team, would it help "
        "to see how the process compared?\n\nHarman, Paralax",
        [
            (
                "we placed test orders at 22 UAE jewellery brands and timed when each tax invoice arrived, "
                "Lumen Jewellers included.",
                "f1",
            )
        ],
        subject="Lumen Jewellers vs 22 UAE jewellery brands",
        hook="https://events.paralax.test/dubai-finance-forum/panel-e-invoicing",
        rules=("CW-061", "CW-005", "CW-029"),
    ),
    "cw-043": draft(
        "Hi Rohan, Ali from Paralax :)\nWe sent buyer enquiries to 115 UAE used-car dealers and followed "
        "each chat to its first answer, Oasis Auto Trading included. You answer those chats all day, so I "
        "thought you would like to see how the quickest teams keep up. Shall I send it over?",
        [
            (
                "We sent buyer enquiries to 115 UAE used-car dealers and followed each chat to its first "
                "answer, Oasis Auto Trading included.",
                "f1",
            )
        ],
        rules=("CW-062", "CW-063", "CW-007"),
    ),
    "cw-044": draft(
        "Hi Dana,\n\nSince you look after the CRM, this one is about what happens to a lead after it "
        "arrives. We sent enquiries to 115 UAE used-car dealers through their own listings and logged when "
        "each lead got its first answer, Oasis Auto Trading included.\n\nWould it help to see where those "
        "leads went?\n\nAli, Paralax",
        [
            (
                "We sent enquiries to 115 UAE used-car dealers through their own listings and logged when "
                "each lead got its first answer, Oasis Auto Trading included.",
                "f1",
            )
        ],
        subject="Oasis Auto Trading vs 115 UAE used-car dealers",
        rules=("CW-062", "CW-063", "CW-007"),
    ),
    "cw-046": draft(
        "Hi Feras, Ali from Paralax :)\nBefore anything else: the recent WhatsApp enquiry your team got "
        "from an AI assistant was ours, part of this research.\n"
        "We enquired as buyers at 115 dealers across the UAE, Falcons GT Motors included. "
        "Would you like to see where you rank?",
        [("We enquired as buyers at 115 dealers across the UAE, Falcons GT Motors included.", "f1")],
        rules=("CW-011", "CW-065"),
    ),
    "cw-045": draft(
        "Hi Sofia,\n\nWe sent new-patient booking requests to 64 Dubai dental clinics and timed how long "
        "each one waited for an answer, Pearl Dental Care included. You run the front desk, so I thought "
        "the result belonged with you first.\n\nWant to see how the team compared?\n\nRonit, Paralax",
        [
            (
                "We sent new-patient booking requests to 64 Dubai dental clinics and timed how long each one "
                "waited for an answer, Pearl Dental Care included.",
                "f1",
            )
        ],
        subject="Pearl Dental Care vs 64 Dubai dental clinics",
        rules=("CW-061", "CW-063"),
    ),
}


def case_key(
    company: str, first_name: str, step: str, channel: str, thread_len: int, hook: str | None
) -> str:
    return f"{company}|{first_name}|{step}|{channel}|{thread_len}|{hook}"


def case_index(kb: KnowledgeBase) -> dict[str, str]:
    out = {}
    for c in kb.cases:
        i = c["input"]
        key = case_key(
            i["company"]["name"],
            i["person"].get("first_name") or "",
            i["step"],
            i["channel"],
            len(i.get("prior_thread") or []),
            None
            if i["person"].get("is_company_contact")
            else next((h["source_url"] for h in i["person"].get("card", {}).get("hooks") or []), None),
        )
        out[key] = c["id"]
        # a card whose hooks are all unusable (old, uncertain identity: CW-063) reaches the writer hookless
        out.setdefault(key.rsplit("|", 1)[0] + "|None", c["id"])
    return out


def eval_llm(kb: KnowledgeBase, canned: dict[str, dict[str, Any]] | None = None) -> FakeLLM:
    """A FakeLLM whose 'copywriter.write' / 'copywriter.rewrite' answer is the canned draft of the case the
    brief belongs to (found from the brief's company, person, step, channel and thread length)."""
    index = case_index(kb)
    table = canned if canned is not None else CANNED

    def answer(*, system: str, user: str, schema: Any) -> dict[str, Any]:
        p = json.loads(user)
        key = case_key(
            p["company"]["name"],
            p["person"]["first_name"] or "",
            p["step"],
            p["channel"],
            len(p["prior_thread"]),
            (p.get("hook") or {}).get("source_url"),
        )
        return table[index[key]]

    return FakeLLM({"copywriter.write": answer, "copywriter.rewrite": answer})
