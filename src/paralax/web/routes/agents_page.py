"""Agents page: each agent's playbook version, sources by status, test results, built or research-only."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from paralax.db.models import User
from paralax.services import agent_catalog
from paralax.web.auth import require_user
from paralax.web.deps import get_db
from paralax.web.render import render

router = APIRouter()


@router.get("/agents")
async def agents_page(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):  # noqa: B008
    cards = agent_catalog.agent_cards(db)
    return render(
        request,
        db,
        "agents.html",
        {
            "cards": cards,
            "totals": agent_catalog.source_totals(cards),
            "statuses": agent_catalog.STATUSES,
            "no_status": agent_catalog.NO_STATUS,
        },
    )


@router.get("/agents/{name}/playbook")
async def agent_playbook(
    name: str,
    request: Request,
    file: str = "PLAYBOOK.md",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    text = agent_catalog.read_playbook_file(name, file)
    if text is None:
        raise HTTPException(status_code=404, detail="No such agent or playbook file.")
    return render(
        request,
        db,
        "agent_playbook.html",
        {
            "name": name,
            "display_name": agent_catalog.DISPLAY_NAMES.get(name, name.replace("_", " ").title()),
            "files": agent_catalog.playbook_files(name),
            "file": file,
            "text": text,
        },
    )
