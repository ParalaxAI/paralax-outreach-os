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
)

ROUTERS = [
    auth_routes.router,
    home.router,
    campaigns.router,
    approvals.router,
    leads.router,
    accounts.router,
    pipeline.router,
    research.router,
    agents_page.router,
    suppression.router,
    alerts.router,
]

__all__ = ["ROUTERS"]
