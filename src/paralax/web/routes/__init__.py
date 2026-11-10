from paralax.web.routes import (
    accounts,
    agents_page,
    alerts,
    approvals,
    auth_routes,
    booking_webhooks,
    campaigns,
    home,
    inbox,
    leads,
    pipeline,
    research,
    results,
    suppression,
    waha_connect,
    webhooks,
)

ROUTERS = [
    auth_routes.router,
    home.router,
    campaigns.router,
    approvals.router,
    inbox.router,
    leads.router,
    waha_connect.router,
    accounts.router,
    pipeline.router,
    results.router,
    research.router,
    agents_page.router,
    suppression.router,
    alerts.router,
    webhooks.router,
    booking_webhooks.router,
]

__all__ = ["ROUTERS"]
