from paralax.web.routes import alerts, approvals, auth_routes, campaigns, home, leads, suppression

ROUTERS = [
    auth_routes.router,
    home.router,
    campaigns.router,
    approvals.router,
    leads.router,
    suppression.router,
    alerts.router,
]

__all__ = ["ROUTERS"]
