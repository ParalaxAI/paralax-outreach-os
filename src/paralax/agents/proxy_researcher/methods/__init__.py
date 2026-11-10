"""Research methods with their own module (owner decision M1, Day 6).

The registry is ``paralax.agents.proxy_researcher.method_registry`` (the Research Planner looks methods up by
name there; it imports ``methods.<name>`` the first time a name is asked for). Each module here registers
itself on import with ``method_registry.register_method(<name>, run)`` where ``run(call: MethodCall) ->
MethodOutcome``.

- ``whatsapp_enquiry``: the WhatsApp mystery shop from the dedicated mystery-shop number.
"""
