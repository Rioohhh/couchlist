"""Teksten die de server zelf de deur uit stuurt (categorieën in de tv-app, gids, meldingen).
Nederlands is de brontaal; L() geeft de gekozen taal terug. Teksten in de webpagina vertaalt static/i18n.js."""
EN = {
    # categorieën en zenders in de tv-app
    "★ Nieuw (7 dagen)": "★ New (7 days)",
    "★ Mijn lijst": "★ My list",
    "★ Aanbevolen": "★ Recommended",
    "★ Nieuwe afleveringen": "★ New episodes",
    "★ Verder kijken": "★ Continue watching",
    "★ Voor jou": "★ For you",
    "★ Populair in huis": "★ Popular at home",
    "★ Reeksen": "★ Collections",
    "★ Favorieten": "★ Favourites",
    "🎬 Filmavond (experimenteel)": "🎬 Movie night (experimental)",
    "🎬 Filmavond": "🎬 Movie night",
    "Abonnement": "Subscription",
    # gids
    "Filmavond · straks: {} ({} {})": "Movie night · next: {} ({} {})",
    "Filmavond · straks: {}": "Movie night · next: {}",
    "Filmavond · niets gepland": "Movie night · nothing planned",
    "Nog geen film. Zet deze zender aan als de film begint.": "No movie yet. Switch to this channel when the movie starts.",
    "Uit je lijst (★ Mijn lijst). Experimenteel: de film start altijd vanaf het begin, ook als je later inschakelt.":
        "From your list (★ My list). Experimental: the movie always starts at the beginning, even if you tune in later.",
    "start vanaf begin": "starts at the beginning",
    "ma": "Mon", "di": "Tue", "wo": "Wed", "do": "Thu", "vr": "Fri", "za": "Sat", "zo": "Sun",
    # meldingen
    "📺 Testbericht van Couchlist: WhatsApp werkt.": "📺 Test message from Couchlist: WhatsApp works.",
    "📺 Testbericht van Couchlist: het alarm werkt.": "📺 Test message from Couchlist: the alert works.",
    "📺 Testbericht van Couchlist: dit kanaal werkt.": "📺 Test message from Couchlist: this channel works.",
    "🔔 Zoeklijst \"{}\":": "🔔 Search alert \"{}\":",
    "… en {} meer": "… and {} more",
    "📺 Nieuw bij je provider": "📺 New at your provider",
    "📺 Nieuw in de afgelopen 24 uur": "📺 New in the last 24 hours",
    "⏰ Je IPTV-abonnement \"{}\" loopt over {} dagen af ({}).": "⏰ Your IPTV subscription \"{}\" expires in {} days ({}).",
    "⛔ Je IPTV-abonnement \"{}\" is verlopen ({}) en is automatisch uitgezet. Verleng je het, dan gaat het vanzelf weer aan.": "⛔ Your IPTV subscription \"{}\" has expired ({}) and was switched off automatically. Renew it and it switches back on by itself.",
    "✅ Je IPTV-abonnement \"{}\" is verlengd en staat weer aan.": "✅ Your IPTV subscription \"{}\" has been renewed and is switched on again.",
    "• {} nieuwe {}; beste: {}": "• {} new {}; top: {}",
    "film": "movie", "serie": "series", "films": "movies", "series": "series",
    "⚠️ Ophalen van {} ({}) is {}x achter elkaar mislukt: {}": "⚠️ Fetching {} ({}) failed {} times in a row: {}",
    "📉 {} verloor {} {} ({} → {})": "📉 {} lost {} {} ({} → {})",
    "🗂️ Categorie verdwenen bij {}: {} ({} {})": "🗂️ Category disappeared at {}: {} ({} {})",
}
LANGS = ("nl", "en")
_get = lambda: "nl"


def setup(getter):
    global _get
    _get = getter


def L(s, *args):
    """Vertaalt een bronregel en vult de {}-plekken in."""
    out = EN.get(s, s) if _get() == "en" else s
    return out.format(*args) if args else out
