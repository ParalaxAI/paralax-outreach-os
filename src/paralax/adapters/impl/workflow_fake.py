"""Explicit, fixture-backed workflow adapters; never selected implicitly."""

from copy import deepcopy

from paralax.adapters.impl._common import NULL_METER, AdapterNotConfigured
from paralax.adapters.impl.explee_workflow import validate_filters
from paralax.adapters.registry import register_impl


class FakeWorkflow:
    name = "fake"
    meter = NULL_METER

    def __init__(self, config):
        self.config = config

    def _fixture(self, key):
        if key not in self.config:
            raise AdapterNotConfigured(f"Explicit fake workflow fixture missing: {key}")
        return deepcopy(self.config[key])

    def parse_filters(self, query):
        value = self._fixture("filters")
        validate_filters(value)
        return value

    def search_people(self, filters, *, page, limit, intent_key):
        people = self._fixture("people")
        offset = (page - 1) * limit
        return {"people": people[offset : offset + limit]}

    def submit_batch(self, contacts, *, preset, intent_key):
        return str(self._fixture("task_id"))

    def poll_batch(self, task_id, *, intent_key):
        return self._fixture("result")


register_impl("search_parser", "fake", lambda ctx: FakeWorkflow(ctx.config))
register_impl("people_enrichment", "fake", lambda ctx: FakeWorkflow(ctx.config))
