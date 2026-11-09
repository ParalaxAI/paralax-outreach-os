"""Agent 6, the Channel Strategist: per lead, which channels and in what order, from evidence.

``agent.py`` registers the agent (job kind ``agent.channel_strategist``) and exposes ``plan_channels`` for the
pipeline's first-touch step; ``engine.py`` is the deterministic core; ``persist.py`` stores the plan as data.
"""
