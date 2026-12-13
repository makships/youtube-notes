"""Small line icons (24x24 grid, stroke only) picked by keywords in a card's title and path."""

ICONS = {
    "bookmark": '<path d="M6 3h12v18l-6-4-6 4z"/>',
    "sliders": '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
    "trend": '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
    "bot": '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 4v4"/><circle cx="12" cy="3" r="1"/><circle cx="9" cy="14" r="1.3"/><circle cx="15" cy="14" r="1.3"/>',
    "star": '<path d="M12 3l2.8 5.8 6.2.9-4.5 4.4 1 6.2L12 17.4 6.5 20.3l1-6.2L3 9.7l6.2-.9z"/>',
    "grid": '<rect x="3" y="3" width="8" height="8" rx="1.5"/><rect x="13" y="3" width="8" height="8" rx="1.5"/><rect x="3" y="13" width="8" height="8" rx="1.5"/><rect x="13" y="13" width="8" height="8" rx="1.5"/>',
    "chart": '<path d="M3 3v18h18"/><path d="M7 15l4-5 3 3 5-6"/>',
    "wand": '<path d="M4 20L16 8"/><path d="M14 6l4 4"/><path d="M18 2v3M16.5 3.5h3M20 9v2M19 10h2M10 2v2M9 3h2"/>',
    "clipboard": '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2h6v2"/><path d="M8 10h8M8 14h8M8 18h5"/>',
    "tag": '<path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="8.5" r="1.5"/>',
    "book": '<path d="M2 5c3-1.5 7-1.5 10 1 3-2.5 7-2.5 10-1v15c-3-1.5-7-1.5-10 1-3-2.5-7-2.5-10-1z"/><path d="M12 6v15"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/><path d="M8.5 15l2.5 2.5 4.5-4.5"/>',
    "plus": '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
    "play": '<circle cx="12" cy="12" r="9"/><path d="M10 8.5v7l6-3.5z"/>',
    "copy": '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>',
    "list": '<path d="M9 6h12M9 12h12M9 18h12"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/>',
}

# First match wins; title is checked before path so the action decides the icon.
RULES = [
    ("plus", ("add action", "add routine", "add step")),
    ("play", ("play", "run ", "complete")),
    ("calendar", ("routine", "schedule", "reminder")),
    ("bookmark", ("bookmark",)),
    ("wand", ("custom indicator", "custom", "convert")),
    ("bot", (" ai", "ai ", "chat", "terminal")),
    ("star", ("watchlist", "favorite")),
    ("book", ("model book",)),
    ("tag", ("tag",)),
    ("clipboard", ("log", "journal", "trade")),
    ("copy", ("copy", "duplicate")),
    ("chart", ("indicator", "vwap")),
    ("plus", ("add ",)),
    ("grid", ("workspace", "dashboard", "layout", "tracker")),
    ("chart", ("chart",)),
    ("trend", ("industry", "sector", "theme", "rank", "leader")),
    ("sliders", ("preset", "criteria", "filter", "screen")),
    ("search", ("search", "find")),
]


def pick(title: str, path: str = "") -> str:
    for text in (f" {title.lower()} ", f" {path.lower()} "):
        for name, keys in RULES:
            if any(k in text for k in keys):
                return name
    return "list"


def svg(name: str, x: float, y: float, size: float, color: str) -> str:
    s = size / 24
    return (
        f'<g transform="translate({x:.0f},{y:.0f}) scale({s:.3f})" fill="none" stroke="{color}" '
        f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</g>'
    )
