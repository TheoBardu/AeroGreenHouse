"""
time_units.py - Unita' di misura dei tempi nella schermata Configurazione.

Nel file di configurazione ogni tempo resta nella propria unita' "nativa"
(quella che i manager si aspettano, vedi TIME_PARAMS). La sezione 'time_units'
ricorda solo in quale unita' l'utente vuole vederlo e scriverlo:

    time_units:
      water.ph_read_interval: min

Se la voce manca o non e' valida si usa l'unita' nativa. Modulo condiviso da
GUI e TUI, senza dipendenze grafiche.
"""

import math

SECTION = 'time_units'

# unita' -> secondi
UNITS = {'s': 1, 'min': 60, 'h': 3600, 'd': 86400}

# unita' -> testo mostrato negli elenchi
UNIT_LABELS = {'s': 'seconds (s)', 'min': 'minutes (min)', 'h': 'hours (h)', 'd': 'days (d)'}

# percorso nel config -> (unita' nativa, default nell'unita' nativa)
TIME_PARAMS = {
    'dht22.read_interval': ('s', 5),
    'ir_control.time_max_on': ('min', 30),
    'ir_control.control_time': ('min', 15),
    'water.ph_read_interval': ('s', 1800),
    'water.ec_read_interval': ('s', 1800),
    'tank.read_interval': ('s', 300),
    'spectro.read_interval': ('s', 3600),
    'plant_growth.read_interval_days': ('d', 1),
    'camera.separation_hours': ('h', 2),
    'config_reload_interval': ('s', 4),
}


def unit_from_label(label):
    """Unita' ('min') a partire dal testo dell'elenco ('minutes (min)')."""
    for unit, testo in UNIT_LABELS.items():
        if testo == label:
            return unit
    raise ValueError(f"unita' di misura sconosciuta: {label}")


def get_unit(configs, path):
    """Unita' scelta dall'utente per `path`, o quella nativa."""
    unit = (configs.get(SECTION) or {}).get(path)
    return unit if unit in UNITS else TIME_PARAMS[path][0]


def display_value(configs, path):
    """Valore di `path` nell'unita' scelta, come testo (es. '30')."""
    nativa, value = TIME_PARAMS[path]
    nodo = configs
    for k in path.split('.'):
        nodo = nodo.get(k) if isinstance(nodo, dict) else None
    if nodo is not None:
        value = nodo
    try:
        value = float(value) * UNITS[nativa] / UNITS[get_unit(configs, path)]
    except (TypeError, ValueError):
        return str(value)       # valore scritto male a mano: lo si mostra com'e'
    return format(value, '.10g')


def display_text(configs, path):
    """Valore e unita', es. '30 min'."""
    return f"{display_value(configs, path)} {get_unit(configs, path)}"


def to_native(path, text, unit):
    """
    Converte il testo scritto dall'utente, espresso in `unit`, nell'unita' nativa.

    :return: int se il risultato e' intero, altrimenti float
    :raises ValueError: se non e' un numero finito maggiore di zero
    """
    value = float(str(text).strip())
    if not math.isfinite(value) or value <= 0:
        raise ValueError("il tempo deve essere un numero maggiore di zero")
    value = value * UNITS[unit] / UNITS[TIME_PARAMS[path][0]]
    intero = round(value)
    return intero if intero > 0 and math.isclose(value, intero, rel_tol=1e-12) else value


def store(configs, path, native, unit):
    """Scrive in `configs` il valore (gia' nativo) e l'unita' scelta."""
    *sezioni, chiave = path.split('.')
    nodo = configs
    for k in sezioni:
        nodo = nodo.setdefault(k, {})
    nodo[chiave] = native
    if not isinstance(configs.get(SECTION), dict):
        configs[SECTION] = {}
    configs[SECTION][path] = unit
