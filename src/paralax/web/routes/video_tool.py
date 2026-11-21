"""The video maker, integrated (owner, 16 Nov 2026): ``/video`` and ``/video-tool/*``.

``GET /video?message=<id>`` opens the maker for one message: the company name, the video kind the system chose
for its category and a way back to the approval are filled in. Nothing is regenerated: the base videos and 3D
scenes are pre-rendered; the browser paints the company's name and logo over them and exports an MP4.
``GET /video?batch=<batch_id>`` is "Make all videos" in the sample approval: it opens the maker on the batch's
next ticked WhatsApp message that has no MP4 yet; after "Attach" the page moves on to the next one, and when
none is left it goes back to the approval. With ``auto=1`` the page exports and attaches each video by itself
(the owner can switch that off to add a logo); ``skip`` lists messages the owner passed over this round.
The MP4 is made in the browser (WebCodecs + canvas), so there is no server-side rendering: the batch flow
walks the owner's browser through the videos instead.
``POST /video/upload/<message_id>`` takes that MP4 and stores it on the message.
``POST /messages/<message_id>/video`` is the owner's tick ("Send the video") in the approval.

The maker runs its own scripts (inline), so these pages carry their own Content-Security-Policy: same-origin
only (no CDN, no outside fonts: everything is vendored), scripts and styles may be inline. The rest of the
dashboard keeps the strict policy. Large base videos and 3D scene files live outside the repository in
``settings.video_assets_dir`` (default ``var/video_assets``); the code, fonts and vendored libraries are in
``web/static/video``. Everything needs a login.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from paralax.db.models import CampaignCompany, Company, Lead, Message, MessageBatch, User
from paralax.services import message_video as mv
from paralax.storage.blobs import BlobStore
from paralax.web.auth import csrf_token, require_user
from paralax.web.deps import get_db
from paralax.web.render import STATIC_DIR, flash, redirect

log = logging.getLogger(__name__)

router = APIRouter()

TOOL_DIR = STATIC_DIR / "video"
TOOL_CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' blob: data:; media-src 'self' blob:; font-src 'self'; connect-src 'self' blob:; "
    "frame-src 'self'; worker-src 'self' blob:; frame-ancestors 'self'; form-action 'self'; base-uri 'self'"
)


def _assets_dir(request: Request) -> Path:
    return Path(getattr(request.app.state.settings, "video_assets_dir", "var/video_assets"))


def _within(root: Path, rel: str) -> Path | None:
    """``root/rel`` only if it is a real file inside ``root`` (no ``..``, no symlink out)."""
    try:
        path = (root / rel).resolve()
        path.relative_to(root.resolve())
    except (ValueError, OSError):
        return None
    return path if path.is_file() else None


def _headers() -> dict[str, str]:
    return {
        "Content-Security-Policy": TOOL_CSP,
        "X-Frame-Options": "SAMEORIGIN",
        "Cache-Control": "private, max-age=3600",
    }


def _message_or_404(db: Session, message_id: str) -> Message:
    m = db.get(Message, message_id)
    if m is None or m.direction != "out":
        raise HTTPException(status_code=404, detail="Message not found.")
    return m


def _company_name(db: Session, m: Message) -> str:
    lead = db.get(Lead, m.lead_id)
    cc = db.get(CampaignCompany, lead.campaign_company_id) if lead is not None else None
    company = db.get(Company, cc.company_id) if cc is not None else None
    return company.name if company is not None else ""


SAMPLES_URL = "/approvals?kind=message_sample"
_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def _batch_step(db: Session, batch_id: str, *, auto: bool, skip: str) -> dict[str, Any]:
    """For "Make all videos": the next message to make, with the batch's progress and the next pages' links
    (``{"done": False, "message", "cfg"}``), or ``{"done": True, ...counts}`` when none is left."""
    batch = db.get(MessageBatch, batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Batch not found.")
    skipped = [s for s in skip.split(",") if _ID.match(s)][:500]
    info = mv.batch_videos(db, batch.id)
    nxt = mv.next_missing(db, batch.id, set(skipped))
    if nxt is None:
        return {"done": True, **info, "skipped": len(skipped)}

    def url(auto_on: bool, skips: list[str]) -> str:
        tail = f"&skip={quote(','.join(skips))}" if skips else ""
        return f"/video?batch={quote(batch.id)}&auto={'1' if auto_on else '0'}{tail}"

    return {
        "done": False,
        "message": nxt,
        "cfg": {
            "id": batch.id,
            "made": info["made"],
            "total": info["total"],
            "left": len(info["missing"]),
            "position": info["made"] + len(skipped) + 1,
            "auto": auto,
            # after "Attach" the same page again picks the next message (the attached one has its video now)
            "auto_url": url(True, skipped),
            "manual_url": url(False, skipped),
            "skip_url": url(auto, [*skipped, nxt.id]),
        },
    }


@router.get("/video")
async def video_page(
    request: Request,
    message: str = "",
    company: str = "",
    template: str = "",
    batch: str = "",
    auto: str = "",
    skip: str = "",
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    cfg: dict[str, Any] = {"csrf": csrf_token(request), "company": company[:120], "template": ""}
    if batch:
        step = _batch_step(db, batch, auto=auto in ("1", "on", "true", "yes"), skip=skip)
        if step["done"]:
            if step["missing"]:
                flash(
                    request,
                    f"{step['made']} of {step['total']} videos made; {len(step['missing'])} skipped this "
                    "round still need making (they are held at send until they are).",
                    "error",
                )
            else:
                flash(request, f"All {step['total']} videos are made for this batch.", "info")
            return redirect(SAMPLES_URL)
        message = step["message"].id
        cfg["batch"] = step["cfg"]
    if message:
        m = _message_or_404(db, message)
        mv.suggest(db, m)
        db.commit()
        cfg.update(
            message_id=m.id,
            company=_company_name(db, m),
            template=m.video_template,
            return_to=SAMPLES_URL if batch else f"/approvals?msg={m.id}",
        )
    if template and mv.valid_template(template):
        cfg["template"] = template
    page = (TOOL_DIR / "tool.html").read_text(encoding="utf-8")
    # ``<`` is escaped so a company name can never close the script tag
    data = json.dumps(cfg).replace("<", "\\u003c")
    page = page.replace("<!--PARALAX_CONFIG-->", f'<script type="application/json" id="pcfg">{data}</script>')
    return HTMLResponse(page, headers=_headers())


@router.get("/video-tool/{path:path}")
async def video_asset(
    path: str,
    request: Request,
    user: User = Depends(require_user),  # noqa: B008
):
    found = _within(TOOL_DIR, path) or _within(_assets_dir(request), path)
    if found is None:
        raise HTTPException(status_code=404, detail="Not found.")
    media = mimetypes.guess_type(found.name)[0] or "application/octet-stream"
    if found.suffix == ".js":
        media = "text/javascript"
    return FileResponse(found, media_type=media, headers=_headers())


@router.post("/video/upload/{message_id}")
async def upload_video(
    message_id: str,
    request: Request,
    file: UploadFile,
    template: str = Form(""),
    company: str = Form(""),
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    m = _message_or_404(db, message_id)
    data = await file.read(mv.MAX_BYTES + 1)
    blobs = BlobStore(request.app.state.settings.blob_dir)
    try:
        mv.attach(
            db,
            m,
            data,
            blobs=blobs,
            template=template,
            user_id=user.id,
            clock=request.app.state.clock,
            company=company,
        )
    except mv.VideoError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    db.commit()
    return JSONResponse({"ok": True, "bytes": len(data), "rendered": True})


@router.post("/messages/{message_id}/video")
async def tick_video(
    message_id: str,
    request: Request,
    enabled: str = Form(""),
    template: str = Form(""),
    next: str = Form("/approvals"),  # noqa: A002 - a form field name
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(require_user),  # noqa: B008
):
    m = _message_or_404(db, message_id)
    try:
        mv.set_enabled(
            db,
            m,
            enabled in ("1", "on", "true", "yes"),
            user_id=user.id,
            clock=request.app.state.clock,
            template=template or None,
        )
        db.commit()
    except mv.VideoError as exc:
        flash(request, str(exc), "error")
    target = next if next.startswith("/") and not next.startswith("//") else "/approvals"
    return redirect(target)
