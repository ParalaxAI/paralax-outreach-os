from paralax.agents.brief_drafter.engine import BusinessDraft


def accepts(output: dict) -> bool:
    try:
        BusinessDraft.model_validate(output)
    except ValueError:
        return False
    return all(s.get("source_ids") for s in output.get("segments", []))
