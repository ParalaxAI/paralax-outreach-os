"""The owner sees every mystery-shop script on the Approvals page before it is used (PR-048), and approves it
there."""

from __future__ import annotations

from sqlalchemy import select

from paralax.db.models import Approval
from paralax.services import enquiry_scripts
from tests.web.helpers import post


def test_scripts_are_shown_as_the_company_would_see_them_and_can_be_approved(
    factory, clock, admin_client
) -> None:
    with factory() as s:
        enquiry_scripts.request_all(s, clock=clock)
        s.commit()
        a3 = s.scalars(
            select(Approval).where(
                Approval.kind == "enquiry_script", Approval.subject_id == "dealer_buyer_ar@v1"
            )
        ).one()
        a3_id = a3.id
    html = admin_client.get("/approvals?kind=enquiry_script").text
    assert "Enquiry scripts" in html
    assert "السلام عليكم، {listing} للحين موجودة؟ وبكم سعرها؟" in html  # A3, Gulf Arabic, as sent
    assert "Can I buy it on bank finance through you?" in html  # A2
    assert "21:30-22:30" in html and "off until you allow evening enquiries" in html  # A4
    assert "if none is found, no enquiry is sent" in html
    r = post(
        admin_client, f"/approvals/{a3_id}", {"decision": "approved"}, page="/approvals?kind=enquiry_script"
    )
    assert r.status_code == 303
    with factory() as s:
        assert s.get(Approval, a3_id).status == "approved"
