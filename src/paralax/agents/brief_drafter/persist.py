"""Drafts are persisted by creator.prepare, never by the agent itself."""


def persist(session, result, *, creation, **kwargs) -> None:
    creation.draft = {**creation.draft, **result.output}
