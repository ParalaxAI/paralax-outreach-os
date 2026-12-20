import httpx
import pytest

from paralax.adapters.capabilities.contact_vendor import VendorQuery
from paralax.adapters.impl._common import AdapterNotConfigured
from paralax.adapters.impl.company_search_explee import ExpleeCompanySearch
from paralax.adapters.impl.contact_vendor_explee import ExpleeContactVendor
from paralax.orchestrator.errors import Permanent


def test_company_search_maps_official_shape_and_charges_without_assuming_free():
    def handle(request):
        assert request.url.path == "/public/api/v1/search/companies"
        return httpx.Response(
            200,
            json={
                "companies": [{"name": "Clinic", "domain": "clinic.example", "geo": "AE", "size": 10}],
                "meta": {"credits_charged": 0.5},
            },
        )

    adapter = ExpleeCompanySearch("test-key", transport=httpx.MockTransport(handle))
    try:
        result = adapter.search("dental clinic")
        assert result.items[0].domain == "clinic.example"
        assert result.cost_usd == 0.005
    finally:
        adapter.close()


def test_contact_wrong_employer_is_dropped_and_cost_still_recorded():
    adapter = ExpleeContactVendor(
        "test-key",
        transport=httpx.MockTransport(
            lambda r: httpx.Response(
                200,
                json={"email": "jane@former.example", "meta": {"credits_charged": 1.5}},
            )
        ),
    )
    try:
        query = VendorQuery(person_name="Jane Smith", company_domain="current.example", channels=["email"])
        result = adapter.reveal(query, tier="basic")
        assert result.details == []
        assert result.cost_usd == 0.015
    finally:
        adapter.close()


def test_exhausted_credit_is_permanent_and_missing_key_is_not_configured():
    with pytest.raises(AdapterNotConfigured):
        ExpleeCompanySearch("")
    adapter = ExpleeCompanySearch("test-key", transport=httpx.MockTransport(lambda r: httpx.Response(402)))
    try:
        with pytest.raises(Permanent, match="out of credits"):
            adapter.search("clinics")
    finally:
        adapter.close()
