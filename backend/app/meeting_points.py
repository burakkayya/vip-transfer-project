"""K-97: 10 havalimanının başlangıç buluşma noktaları.

Koordinatlar açık harita verisinden (OpenStreetMap) alındı: terminalin gelen yolcu tarafındaki yol ya da durak.
Yerinde ölçülmedi; bu yüzden hepsi panelde "kontrol edilmedi" başlar ve personel onaylayana kadar müşteriye ve
sürücüye gösterilmez. Kayseri'de (ASR) terminal binası haritada işaretli değil, konum yaklaşıktır.
"""

from __future__ import annotations

from decimal import Decimal

LANGS = ("tr", "en", "de", "es", "ru", "fr", "ar", "zh", "ja", "it", "pt", "ko")

_EXIT = dict(zip(LANGS, (
    "Gelen yolcu çıkışının önü", "Outside the arrivals exit", "Vor dem Ausgang der Ankunftshalle",
    "Fuera de la salida de llegadas", "У выхода из зала прилёта", "Devant la sortie des arrivées",
    "أمام مخرج صالة الوصول", "到达出口外", "到着出口の外", "Fuori dall'uscita arrivi",
    "Em frente à saída do desembarque", "도착 출구 앞"), strict=True))
_INTERNATIONAL = dict(zip(LANGS, (
    "Dış Hatlar", "International", "International", "Internacional", "Международный терминал", "International",
    "الدولي", "国际", "国際線", "Internazionale", "Internacional", "국제선"), strict=True))
_DOMESTIC = dict(zip(LANGS, (
    "İç Hatlar", "Domestic", "Inland", "Nacional", "Внутренний терминал", "Vols intérieurs", "الداخلي", "国内",
    "国内線", "Nazionale", "Doméstico", "국내선"), strict=True))
_TERMINAL = dict(zip(LANGS, (
    "Terminal {n}", "Terminal {n}", "Terminal {n}", "Terminal {n}", "Терминал {n}", "Terminal {n}", "المبنى {n}",
    "{n} 号航站楼", "ターミナル{n}", "Terminal {n}", "Terminal {n}", "터미널 {n}"), strict=True))


def _label(name: dict[str, str] | None = None, number: str = "") -> dict[str, str]:
    if name is None:
        return dict(_EXIT)
    return {lang: f"{name[lang].format(n=number)}: {_EXIT[lang]}" for lang in LANGS}


INTERNATIONAL = "Dış Hatlar / International"
DOMESTIC = "İç Hatlar / Domestic"

# IATA: [(terminal, enlem, boylam, ad)]; boş terminal havalimanının genel rehberidir.
POINTS: dict[str, list[tuple[str, Decimal, Decimal, dict[str, str]]]] = {
    iata: [(terminal, Decimal(lat), Decimal(lng), label) for terminal, lat, lng, label in rows]
    for iata, rows in {
        "AYT": [("Terminal 1", "36.915199", "30.803195", _label(_TERMINAL, "1")),
                ("Terminal 2", "36.900083", "30.803135", _label(_TERMINAL, "2")),
                (DOMESTIC, "36.911620", "30.802600", _label(_DOMESTIC))],
        "GZP": [("", "36.297478", "32.301720", _label())],
        "DLM": [(INTERNATIONAL, "36.723389", "28.788360", _label(_INTERNATIONAL)),
                (DOMESTIC, "36.721405", "28.788110", _label(_DOMESTIC))],
        "BJV": [(INTERNATIONAL, "37.242130", "27.676916", _label(_INTERNATIONAL)),
                (DOMESTIC, "37.243967", "27.673008", _label(_DOMESTIC))],
        "IST": [("", "41.258958", "28.742718", _label())],
        "SAW": [("", "40.908676", "29.315591", _label())],
        "ESB": [("", "40.114220", "32.991778", _label())],
        "ADB": [(INTERNATIONAL, "38.295687", "27.147195", _label(_INTERNATIONAL)),
                (DOMESTIC, "38.291495", "27.148414", _label(_DOMESTIC))],
        "NAV": [("", "38.771552", "34.524541", _label())],
        "ASR": [("", "38.764655", "35.481778", _label())],
    }.items()
}
