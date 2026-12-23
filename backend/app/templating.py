"""Общие шаблоны и адреса ресурсов для страниц Carp."""
from hashlib import sha256
from pathlib import Path

from fastapi import Request
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
templates = Environment(
    loader=FileSystemLoader(ROOT / "templates"),
    autoescape=select_autoescape(["html", "xml"]),
)

# Service worker сразу отдаёт кеш по URL. Вычисляем версии при запуске,
# чтобы новый HTML с первого открытия получил соответствующие стили, скрипты и иконки.
templates.globals["assets"] = {
    name: f"/static/{name}?v={sha256((STATIC / name).read_bytes()).hexdigest()[:12]}"
    for name in ("carp.css", "account.css", "vehicle.css", "appearance.css", "landing.css",
                 "icons/ui.svg", "pull-refresh.js")
}


def render(name: str, request: Request, **context) -> str:
    return templates.get_template(name).render(request=request, **context)
