"""Review scraping is a per-campaign owner switch (decision B3): with no campaign there is no switch to
consult, so a real scraper is refused (fail closed, like LinkedIn profile reads). 12 Nov alignment audit."""

from __future__ import annotations

import pytest

from paralax.adapters.registry import AdapterNotConfigured, _owner_switch_blocks, get_adapter

pytestmark = pytest.mark.guardrail


@pytest.mark.parametrize("impl", ["apify", "outscraper"])
def test_a_review_scraper_without_a_campaign_is_refused(session, impl) -> None:
    assert "fail closed" in (_owner_switch_blocks("reviews", impl, campaign_id=None, session=session) or "")
    with pytest.raises(AdapterNotConfigured, match="fail closed"):
        get_adapter("reviews", impl, campaign_id=None, session=session)


def test_the_fake_reviews_adapter_is_unaffected(session) -> None:
    assert _owner_switch_blocks("reviews", "fake", campaign_id=None, session=session) is None
