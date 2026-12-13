"""
base.py - Mattoni comuni delle viste: classe View, tabelle e formattazione.
"""

from rich.text import Text
from textual.containers import Vertical
from textual.widgets import DataTable, Static

from tui.controller import ND, format_acq_date


# ----------------------------------------------------------------------
# Formattazione
# ----------------------------------------------------------------------
def fmt(value, spec='', unit=''):
    """Numero formattato con unita', oppure ND se assente/non numerico."""
    if value is None or value == '':
        return ND
    try:
        testo = format(value, spec)
    except (TypeError, ValueError):
        testo = str(value)
    return f"{testo} {unit}".rstrip()


def when(ts):
    """Timestamp dei manager in gg/mm/aaaa hh:mm."""
    return format_acq_date(ts)


def state_text(active, on='ATTIVO', off='FERMO'):
    return Text(f"● {on}", style='bold green') if active else Text(f"○ {off}", style='dim')


def ranged(testo, value, vmin, vmax):
    """Testo verde se value e' nell'intervallo [vmin, vmax], rosso altrimenti."""
    try:
        ok = float(vmin) <= float(value) <= float(vmax)
    except (TypeError, ValueError):
        return Text(str(testo))
    return Text(str(testo), style='green' if ok else 'bold red')


def header(testo):
    return Text(testo, style='bold cyan')


# ----------------------------------------------------------------------
# Tabelle
# ----------------------------------------------------------------------
def fill_table(table, rows):
    """
    Aggiorna una DataTable mantenendo la riga selezionata.

    :param rows: lista di (chiave_riga, [celle])

    Se le righe sono le stesse di prima si aggiornano solo le celle cambiate
    (niente sfarfallio, il cursore non si muove); altrimenti la tabella viene
    ricostruita e il cursore torna sulla stessa chiave, se c'e' ancora.
    """
    keys = [k for k, _ in rows]
    current = [rk.value for rk in table.rows.keys()]
    if keys == current:
        cols = list(table.columns.keys())
        for k, cells in rows:
            for col, val in zip(cols, cells):
                if table.get_cell(k, col) != val:
                    table.update_cell(k, col, val)
        return

    selected = selected_key(table)
    table.clear()
    for k, cells in rows:
        table.add_row(*cells, key=k)
    if selected in keys:
        table.move_cursor(row=keys.index(selected))


def selected_key(table):
    """Chiave della riga sotto il cursore (None se la tabella e' vuota)."""
    if table.row_count == 0:
        return None
    try:
        return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
    except Exception:
        return None


def make_table(*columns, id=None):
    table = DataTable(id=id, cursor_type='row', zebra_stripes=True)
    table.add_columns(*columns)
    return table


# ----------------------------------------------------------------------
# Vista
# ----------------------------------------------------------------------
class View(Vertical):
    """
    Una scheda della TUI. Le sottoclassi definiscono TITLE/SUBTITLE,
    compose_body() e refresh_data(); il timer dell'app chiama refresh_data()
    sulla vista visibile ogni ~1.5 s.
    """

    TITLE = ''
    SUBTITLE = ''

    def compose(self):
        yield Static(f"[b]{self.TITLE}[/b]  [dim]{self.SUBTITLE}[/dim]", classes='view-title')
        yield from self.compose_body()

    def compose_body(self):
        return []

    @property
    def ctrl(self):
        return self.app.ctrl

    def on_show(self):
        try:
            self.refresh_data()
        except Exception as e:      # un dato malformato non deve chiudere la TUI
            self.ctrl.logger.error(f"TUI: errore nell'aggiornamento di {self.id}: {e}")

    def refresh_data(self):
        pass

    def focus_main(self):
        """Mette il focus sul primo widget interattivo della vista."""
        for w in self.query('DataTable, RichLog'):
            w.focus()
            return

    def main_table(self):
        return self.query_one(DataTable)

    def selected(self):
        return selected_key(self.main_table())
