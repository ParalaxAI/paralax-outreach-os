from paralax.web.routes import (
    accounts,
    agents_page,
    alerts,
    approvals,
    auth_routes,
    campaigns,
    home,
    leads,
    pipeline,
    research,
    suppression,
    waha_connect,
    webhooks,
)

ROUTERS = [
    auth_routes.router,
    home.router,
    campaigns.router,
    approvals.router,
    leads.router,
    waha_connect.router,
    accounts.router,
    pipeline.router,
    research.router,
    agents_page.router,
    suppression.router,
    alerts.router,
    webhooks.router,
]

__all__ = ["ROUTERS"]
