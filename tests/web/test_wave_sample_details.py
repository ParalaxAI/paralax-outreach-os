"""The message sample's details show the wave, the role angle and why a message is not personal (CW-063)."""

from __future__ import annotations

import html
import re

from paralax.services.batches import request_sample_approval
from tests.guardrails.builders import build_world


def test_sample_details_show_wave_angle_and_why_not_personal(member_client, factory, clock) -> None:
    s = factory()
    w = build_world(s, clock)
    w.lead.wave = 2
    w.batch.status = "drafting"
    w.message.status = "checked"
    w.message.gate_results = {
        **(w.message.gate_results or {}),
        "copywriter": {
            "step": "jab1",
            "channel": "email",
            "wave": 2,
            "angle_key": "w2_sales_manager",
            "personalisation": {
                "level": "company",
                "reason_code": "no_talking_point",
                "reason": "no talking point found (low public footprint) for Feras; company-level sales / "
                "showroom manager angle used instead",
            },
        },
    }
    request_sample_approval(s, w.batch, requested_by="pipeline", clock=clock)
    s.commit()
    s.close()

    page = member_client.get("/approvals?kind=message_sample").text
    details = " ".join(re.findall(r"<details\b.*?</details>", page, flags=re.S))
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", details)).split())
    assert "Wave 2" in text
    assert "Angle w2 sales manager" in text
    assert "Personal line no, no talking point found (low public footprint) for Feras" in text
