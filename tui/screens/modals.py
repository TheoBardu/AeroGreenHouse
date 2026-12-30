"""
modals.py - Finestre modali: conferma, form, scelta da elenco, testo,
comando ':' e editor dei processi personalizzati.
"""

from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.suggester import SuggestFromList
from textual.widgets import Button, DataTable, Footer, Input, Label, OptionList, Select, Static
from textual.widgets.option_list import Option

from tui.screens.base import fill_table, make_table, selected_key


class ConfirmScreen(ModalScreen):
    """Domanda si'/no. Ritorna True/False."""

    BINDINGS = [
        Binding('s,y', 'answer(True)', 'Si'),
        Binding('n,escape', 'answer(False)', 'No'),
    ]

    def __init__(self, message, title='Conferma'):
        super().__init__()
        self.message = message
        self.title_text = title

    def compose(self):
        with Vertical(classes='dialog'):
            yield Static(f"[b]{self.title_text}[/b]", classes='dialog-title')
            yield Static(self.message)
            with Horizontal(classes='buttons'):
                yield Button('Si (s)', id='yes', variant='error')
                yield Button('No (n)', id='no', variant='primary')

    def on_mount(self):
        self.query_one('#no', Button).focus()

    def on_button_pressed(self, event):
        self.dismiss(event.button.id == 'yes')

    def action_answer(self, value):
        self.dismiss(value)


class FormScreen(ModalScreen):
    """
    Form con uno o piu' campi di testo. Ritorna {chiave: testo} o None.

    :param fields: lista di (chiave, etichetta, valore_iniziale)
    :param choices: {chiave: [(testo, valore)]} per i campi da mostrare come
                    elenco a discesa invece che come casella di testo
    :param enabled_by: {chiave: chiave_elenco} campi compilabili solo quando
                       l'elenco indicato (con valori True/False) e' su True
    """

    BINDINGS = [
        Binding('escape', 'cancel', 'Annulla'),
        Binding('ctrl+s', 'submit', 'Salva'),
    ]

    def __init__(self, title, fields, note='', choices=None, enabled_by=None):
        super().__init__()
        self.title_text = title
        self.fields = fields
        self.note = note
        self.choices = choices or {}
        self.enabled_by = enabled_by or {}

    def compose(self):
        with Vertical(classes='dialog'):
            yield Static(f"[b]{self.title_text}[/b]", classes='dialog-title')
            for key, label, value in self.fields:
                yield Label(label)
                if key in self.choices:
                    yield Select(self.choices[key], value=value, allow_blank=False,
                                 id=f"f-{key}")
                else:
                    yield Input(value='' if value is None else str(value), id=f"f-{key}")
            if self.note:
                yield Static(f"[dim]{self.note}[/dim]")
            yield Static("[dim]Invio o Ctrl+S per salvare, Esc per annullare[/dim]")
            with Horizontal(classes='buttons'):
                yield Button('Salva', id='save', variant='success')
                yield Button('Annulla', id='cancel')

    def on_mount(self):
        self._update_enabled()

    def on_select_changed(self, _event):
        self._update_enabled()

    def _update_enabled(self):
        for key, elenco in self.enabled_by.items():
            self.query_one(f"#f-{key}").disabled = not self.query_one(f"#f-{elenco}").value

    def on_input_submitted(self, _event):
        self.action_submit()

    def on_button_pressed(self, event):
        if event.button.id == 'save':
            self.action_submit()
        else:
            self.dismiss(None)

    def action_submit(self):
        self.dismiss({key: self.query_one(f"#f-{key}").value
                      for key, _l, _v in self.fields})

    def action_cancel(self):
        self.dismiss(None)


class SelectScreen(ModalScreen):
    """Scelta da un elenco. Ritorna la chiave scelta o None."""

    BINDINGS = [Binding('escape', 'cancel', 'Annulla')]

    def __init__(self, title, options):
        """:param options: lista di (chiave, etichetta)"""
        super().__init__()
        self.title_text = title
        self.options = options

    def compose(self):
        with Vertical(classes='dialog'):
            yield Static(f"[b]{self.title_text}[/b]", classes='dialog-title')
            yield OptionList(*[Option(label, id=key) for key, label in self.options])
            yield Static("[dim]↑/↓ per scegliere, Invio per confermare, Esc per annullare[/dim]")

    def on_option_list_option_selected(self, event):
        self.dismiss(event.option.id)

    def action_cancel(self):
        self.dismiss(None)


class TextScreen(ModalScreen):
    """Testo informativo a scorrimento (aiuto, diagnostica Arduino)."""

    BINDINGS = [Binding('escape,q,enter', 'close', 'Chiudi')]

    def __init__(self, title, text):
        super().__init__()
        self.title_text = title
        self.text = text

    def compose(self):
        with Vertical(classes='dialog wide'):
            yield Static(f"[b]{self.title_text}[/b]", classes='dialog-title')
            with VerticalScroll():
                yield Static(self.text)
            yield Static("[dim]Esc / q per chiudere[/dim]")

    def action_close(self):
        self.dismiss(None)


class CommandScreen(ModalScreen):
    """Barra ':' stile K9S: si scrive il nome della scheda e si preme Invio."""

    BINDINGS = [Binding('escape', 'cancel', 'Annulla')]

    def __init__(self, names):
        super().__init__()
        self.names = names

    def compose(self):
        with Vertical(classes='command-bar'):
            yield Input(placeholder=': nome scheda (es. h2o, job, log) - Tab completa',
                        suggester=SuggestFromList(self.names, case_sensitive=False))

    def on_input_submitted(self, event):
        self.dismiss(event.value.strip().lstrip(':').lower() or None)

    def action_cancel(self):
        self.dismiss(None)


class CustomEditorScreen(ModalScreen):
    """
    Editor di un processo personalizzato: nome + sequenza di passi.
    Ritorna {'name', 'steps'} o None.
    """

    BINDINGS = [
        Binding('a', 'add', 'Aggiungi passo'),
        Binding('x,delete', 'remove', 'Rimuovi'),
        Binding('u', 'move(-1)', 'Su'),
        Binding('d', 'move(1)', 'Giu'),
        Binding('t', 'wait', 'Attesa'),
        Binding('ctrl+s', 'save', 'Salva'),
        Binding('escape', 'cancel', 'Annulla'),
    ]

    def __init__(self, catalog, process=None, active=False):
        """
        :param catalog: dict chiave -> {label, ...} dei passi disponibili
        :param process: processo da modificare (None = nuovo)
        """
        super().__init__()
        self.catalog = catalog
        self.process = process
        self.active = active
        self.steps = [dict(s) for s in (process or {}).get('steps', [])]

    def compose(self):
        titolo = 'MODIFICA PROCESSO' if self.process else 'NUOVO PROCESSO'
        with Vertical(classes='dialog wide'):
            yield Static(f"[b]{titolo}[/b]", classes='dialog-title')
            yield Label('Nome')
            yield Input(value=(self.process or {}).get('name', ''), id='name')
            yield Label('Sequenza di avvio (i passi partono dall\'alto in basso)')
            yield make_table('#', 'Passo', 'Attesa dopo (s)', id='steps')
            if self.active:
                yield Static("[yellow]Il processo e' attivo: le modifiche valgono dal "
                             "prossimo avvio.[/yellow]")
            yield Static("[dim]Sulla tabella: a aggiungi · x rimuovi · u/d sposta · "
                         "t attesa · Ctrl+S salva · Esc annulla[/dim]")
            yield Footer()

    def on_mount(self):
        self._redraw()
        if not self.process:
            self.query_one('#name', Input).focus()
        else:
            self.query_one('#steps', DataTable).focus()

    def on_input_submitted(self, _event):
        self.query_one('#steps', DataTable).focus()

    def _redraw(self, select=None):
        table = self.query_one('#steps', DataTable)
        rows = []
        for i, s in enumerate(self.steps):
            label = self.catalog.get(s['key'], {}).get('label', f"{s['key']} (non disponibile)")
            rows.append((str(i), [str(i + 1), label, str(s.get('wait', 0))]))
        table.clear()
        for k, cells in rows:
            table.add_row(*cells, key=k)
        if select is not None and 0 <= select < len(rows):
            table.move_cursor(row=select)

    def _index(self):
        k = selected_key(self.query_one('#steps', DataTable))
        return None if k is None else int(k)

    def action_add(self):
        usati = {s['key'] for s in self.steps}
        opzioni = [(k, v['label'] + ('  ✓ gia\' presente' if k in usati else ''))
                   for k, v in self.catalog.items()]

        def scelto(key):
            if key:
                self.steps.append({'key': key, 'wait': 0})
                self._redraw(select=len(self.steps) - 1)

        self.app.push_screen(SelectScreen('Aggiungi un passo', opzioni), scelto)

    def action_remove(self):
        i = self._index()
        if i is not None:
            self.steps.pop(i)
            self._redraw(select=min(i, len(self.steps) - 1))

    def action_move(self, delta):
        i = self._index()
        if i is None:
            return
        j = i + delta
        if 0 <= j < len(self.steps):
            self.steps[i], self.steps[j] = self.steps[j], self.steps[i]
            self._redraw(select=j)

    def action_wait(self):
        i = self._index()
        if i is None:
            return

        def fatto(res):
            if res is None:
                return
            try:
                self.steps[i]['wait'] = max(0, int(res['wait']))
            except ValueError:
                self.app.notify("L'attesa deve essere un numero intero di secondi.",
                                severity='error')
                return
            self._redraw(select=i)

        self.app.push_screen(FormScreen(
            f"Attesa dopo il passo {i + 1}",
            [('wait', 'Secondi prima di avviare il passo successivo',
              self.steps[i].get('wait', 0))]), fatto)

    def action_save(self):
        self.dismiss({'name': self.query_one('#name', Input).value, 'steps': self.steps})

    def action_cancel(self):
        self.dismiss(None)


__all__ = ['ConfirmScreen', 'FormScreen', 'SelectScreen', 'TextScreen', 'CommandScreen',
           'CustomEditorScreen', 'fill_table']
