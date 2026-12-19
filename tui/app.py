"""
app.py - Interfaccia da terminale di AeroGreenHouse (stile K9S).

Avvio (dalla root del progetto):

    aerogreenhouse            # dopo tui/install.sh
    python3 -m tui.app        # equivalente

Navigazione:
    ↑/↓ j/k        scorri l'elenco
    Invio / →      entra nella scheda
    Esc            torna all'elenco delle schede
    1..9, 0        salto diretto alle prime dieci schede
    :              comando (es. :h2o, :log)
    ?              aiuto
    q / :quit      quit: chiude la TUI e ferma TUTTI i processi
    d / :exit      exit: chiude la TUI, i processi continuano in background

I job e le letture girano in thread di questo processo, come con la GUI.
Il comando `aerogreenhouse` avvia questo processo dentro una sessione tmux
dedicata (variabile AEROGREENHOUSE_TMUX=1): "exit" stacca il terminale dalla
sessione (detach) e il processo resta vivo, anche dopo la disconnessione SSH;
rilanciando `aerogreenhouse` ci si ricollega. Avviata senza tmux
(python3 -m tui.app) l'exit non e' disponibile e chiudere ferma tutto.
"""

import asyncio
import os
import select
import signal
import subprocess
import sys
from datetime import datetime

from textual.app import App
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import ContentSwitcher, Footer, Label, ListItem, ListView, Static

from tui.controller import Controller
from tui.screens.jobs import CustomView, JobsView
from tui.screens.measures import (AmbienteView, CameraView, ClimaView, CrescitaView,
                                  H2OView, SpettroView)
from tui.screens.modals import CommandScreen, ConfirmScreen, TextScreen
from tui.screens.overview import ProcessiView, RiepilogoView
from tui.screens.settings import ConfigView, LogView


# Stesso ordine delle schermate della GUI (gui.SCREENS):
# (chiave, voce di menu, classe della vista, alias per il comando ':')
SCREENS = (
    ('riepilogo', 'Riepilogo', RiepilogoView, ('home', 'summary')),
    ('config', 'Configurazione', ConfigView, ('cfg', 'conf', 'impostazioni')),
    ('status', 'Processi', ProcessiView, ('processi', 'proc', 'ps')),
    ('jobs', 'Job', JobsView, ('job', 'pompe')),
    ('custom', 'Personalizzati', CustomView, ('personalizzati', 'seq')),
    ('ambient', 'Ambiente', AmbienteView, ('ambiente', 'th', 'daily')),
    ('clima', 'Clima', ClimaView, ('ac', 'climatizzatore')),
    ('tank', 'H2O', H2OView, ('h2o', 'acqua', 'water', 'ph', 'ec', 'serbatoio')),
    ('spectro', 'Spettro', SpettroView, ('spettro', 'mcari2')),
    ('growth', 'Crescita', CrescitaView, ('crescita',)),
    ('camera', 'Camera', CameraView, ('foto',)),
    ('log', 'Log', LogView, ('errori', 'errors')),
)

REFRESH_S = 1.5

HELP_TEXT = """\
[b]NAVIGAZIONE[/b]
  ↑/↓  j/k      scorri l'elenco delle schede o le righe della scheda
  Invio / →     entra nella scheda selezionata
  Esc           torna all'elenco delle schede
  1..9, 0       salto diretto (1 = Riepilogo … 0 = Camera)
  :nome         salto per nome, es. :h2o  :job  :log  :config
  ?             questo aiuto

[b]USCITA[/b]
  d  / :exit    esci dalla TUI lasciando i processi attivi in background;
                riaprila con il comando aerogreenhouse
  q  / :quit    esci e ferma tutti i processi (spegne i relè)
  Ctrl+C        come d se la TUI è stata aperta con aerogreenhouse,
                altrimenti come q
  Da shell:     aerogreenhouse stop    ferma tutto senza aprire la TUI
                aerogreenhouse status  dice se è in esecuzione

[b]DENTRO LE SCHEDE[/b] (i tasti disponibili sono sempre nella barra in basso)
  spazio        attiva/disattiva il processo della riga selezionata
  r             lettura immediata (schede dei sensori)
  e / Invio     modifica (Job, Configurazione)
  n             nuovo (Job, Personalizzati)
  x             elimina (Job, Personalizzati)
  c             calibrazione (Spettro, Crescita) / pulisci errori (Log)
  w             scrivi la configurazione su config.yaml

[b]NOTE[/b]
  • Le modifiche a interval / on time di un job attivo valgono dal ciclo successivo.
  • Le modifiche in Configurazione valgono subito; w le rende permanenti.
  • Se la connessione SSH cade la TUI resta in esecuzione come con d.
"""

# Variabile impostata dal launcher quando la TUI gira nella sessione tmux.
TMUX_ENV = 'AEROGREENHOUSE_TMUX'

# Comandi ':' per uscire, oltre ai nomi delle schede.
QUIT_COMMANDS = ('quit', 'q')
EXIT_COMMANDS = ('exit', 'detach')


class AeroTUI(App):

    TITLE = 'AeroGreenHouse'
    # Interfaccia volutamente minima: niente palette dei comandi di Textual
    # (la navigazione per nome c'e' gia' con ':').
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    Screen { layout: vertical; }
    #topbar { height: 1; background: $primary; color: $text; padding: 0 1; }
    #main { height: 1fr; }
    #sidebar { width: 24; border: round $primary-darken-2; }
    #sidebar:focus-within { border: round $accent; }
    #sidebar ListItem { padding: 0 1; }
    #content { width: 1fr; border: round $primary-darken-2; padding: 0 1; }
    #content:focus-within { border: round $accent; }
    .view-title { height: 1; margin-bottom: 1; }
    .subtitle { height: 1; margin-top: 1; }
    DataTable { height: 1fr; }
    LogView RichLog { height: 2fr; border: solid $primary-darken-3; }
    LogView DataTable { height: 1fr; }
    ConfigView #dirty { height: auto; }
    ModalScreen { align: center middle; }
    .dialog { width: 70; height: auto; max-height: 90%; border: thick $accent;
              background: $surface; padding: 1 2; }
    .dialog.wide { width: 100; height: 80%; }
    .dialog.wide DataTable { height: 1fr; min-height: 6; }
    .dialog-title { margin-bottom: 1; }
    .dialog Input, .dialog Select { margin-bottom: 1; }
    .dialog OptionList { height: auto; max-height: 20; }
    .buttons { height: auto; margin-top: 1; align-horizontal: right; }
    .buttons Button { margin-left: 2; }
    .command-bar { dock: bottom; width: 100%; height: 3; background: $surface; }
    """

    BINDINGS = [
        Binding('d', 'detach', 'Esci (processi attivi)'),
        Binding('q', 'quit_app', 'Quit (ferma tutto)'),
        Binding('ctrl+c', 'force_quit', 'Esci', show=False, priority=True),
        Binding('question_mark', 'help', 'Aiuto'),
        Binding('colon', 'command', 'Comando :'),
        Binding('escape', 'focus_sidebar', 'Schede', show=False),
        Binding('j', 'cursor(1)', show=False),
        Binding('k', 'cursor(-1)', show=False),
    ] + [Binding(str((i + 1) % 10), f"show('{key}')", show=False)
         for i, (key, *_rest) in enumerate(SCREENS[:10])]

    def __init__(self, ctrl, simulation=False, detachable=None):
        """
        :param detachable: True se la TUI gira nella sessione tmux del launcher
                           (exit possibile). None = deciso da AEROGREENHOUSE_TMUX.
        """
        super().__init__()
        self.ctrl = ctrl
        self.simulation = simulation
        if detachable is None:
            detachable = os.environ.get(TMUX_ENV) == '1'
        self.detachable = detachable
        self._aliases = {}
        for key, label, _cls, alias in SCREENS:
            for nome in (key, label.lower(), *alias):
                self._aliases[nome] = key

    # ------------------------------------------------------------------
    # Struttura
    # ------------------------------------------------------------------
    def compose(self):
        yield Static('', id='topbar')
        with Horizontal(id='main'):
            yield ListView(*[ListItem(Label(f"{(i + 1) % 10 if i < 10 else ' '}  {label}"),
                                      id=f"nav-{key}")
                             for i, (key, label, _c, _a) in enumerate(SCREENS)],
                           id='sidebar')
            with ContentSwitcher(id='content', initial=SCREENS[0][0]):
                for key, _label, cls, _a in SCREENS:
                    yield cls(id=key)
        yield Footer()

    def on_mount(self):
        self.query_one('#sidebar', ListView).focus()
        self._update_topbar()
        self.set_interval(REFRESH_S, self._tick)
        # SIGTERM (aerogreenhouse stop, spegnimento del sistema) o SIGHUP
        # (terminale chiuso senza tmux, kill-session): uscita pulita, cosi' lo
        # shutdown spegne comunque relè e processi. Nella sessione tmux la
        # caduta dell'SSH non arriva qui: tmux tiene vivo il processo.
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGHUP):
            try:
                loop.add_signal_handler(sig, self.exit)
            except (NotImplementedError, RuntimeError, ValueError):
                pass

    def _tick(self):
        self._update_topbar()
        view = self.current_view()
        if view is not None:
            try:
                view.refresh_data()
            except Exception as e:      # un dato malformato non deve chiudere la TUI
                self.ctrl.logger.error(f"TUI: errore nell'aggiornamento di {view.id}: {e}")

    def _update_topbar(self):
        n = self.ctrl.active_count()
        view = self.current_view()
        parti = ['🌱 [b]AEROGREENHOUSE[/b]']
        if self.simulation:
            parti.append('[reverse] SIMULAZIONE [/reverse]')
        parti.append(view.TITLE if view else '')
        parti.append(f"[b]{n}[/b] process{'o' if n == 1 else 'i'} attiv{'o' if n == 1 else 'i'}")
        if self.ctrl.config_dirty:
            parti.append('[yellow]config non salvata[/yellow]')
        parti.append(datetime.now().strftime('%d/%m/%Y %H:%M:%S'))
        self.query_one('#topbar', Static).update('  │  '.join(parti))

    def current_view(self):
        switcher = self.query_one('#content', ContentSwitcher)
        return switcher.get_child_by_id(switcher.current) if switcher.current else None

    # ------------------------------------------------------------------
    # Navigazione
    # ------------------------------------------------------------------
    def on_list_view_highlighted(self, event):
        """Scorrendo l'elenco la scheda cambia subito (anteprima, come K9S)."""
        if event.item is not None:
            self._switch(event.item.id.removeprefix('nav-'))

    def on_list_view_selected(self, event):
        self._switch(event.item.id.removeprefix('nav-'))
        self.current_view().focus_main()

    def on_key(self, event):
        # → dall'elenco delle schede entra nella scheda corrente
        if event.key == 'right' and self.focused is self.query_one('#sidebar'):
            self.current_view().focus_main()
            event.stop()

    def _switch(self, key):
        switcher = self.query_one('#content', ContentSwitcher)
        if switcher.current != key:
            switcher.current = key
            self._update_topbar()

    def action_show(self, key):
        """Apre la scheda <key> e ci mette il focus."""
        keys = [k for k, *_r in SCREENS]
        if key not in keys:
            return
        sidebar = self.query_one('#sidebar', ListView)
        sidebar.index = keys.index(key)
        self._switch(key)
        self.current_view().focus_main()

    def action_focus_sidebar(self):
        self.query_one('#sidebar', ListView).focus()

    def action_cursor(self, delta):
        """j/k come ↓/↑ (stile vim/K9S) su elenco e tabelle."""
        w = self.focused
        if w is None:
            return
        if delta > 0 and hasattr(w, 'action_cursor_down'):
            w.action_cursor_down()
        elif delta < 0 and hasattr(w, 'action_cursor_up'):
            w.action_cursor_up()

    def action_command(self):
        def vai(nome):
            if not nome:
                return
            if nome in QUIT_COMMANDS:
                self.action_quit_app()
                return
            if nome in EXIT_COMMANDS:
                self.action_detach()
                return
            key = self._aliases.get(nome)
            if key is None:
                # prefisso univoco: ':h2' -> h2o
                match = {v for k, v in self._aliases.items() if k.startswith(nome)}
                key = match.pop() if len(match) == 1 else None
            if key is None:
                self.notify(f"Scheda sconosciuta: '{nome}'", severity='warning')
            else:
                self.action_show(key)

        nomi = sorted({*self._aliases, *QUIT_COMMANDS, *EXIT_COMMANDS})
        self.push_screen(CommandScreen(nomi), vai)

    def action_help(self):
        self.push_screen(TextScreen('Aiuto - AeroGreenHouse TUI', HELP_TEXT))

    # ------------------------------------------------------------------
    # Azioni condivise dalle viste
    # ------------------------------------------------------------------
    def run_bg(self, fn, start_msg=None):
        """
        Esegue fn in un thread (letture, IR, Arduino possono durare secondi)
        e mostra il risultato come notifica senza bloccare l'interfaccia.
        fn ritorna il testo da notificare (None = niente) o solleva un errore.
        """
        if start_msg:
            self.notify(start_msg, timeout=2)

        def lavoro():
            try:
                msg = fn()
                if msg:
                    self.call_from_thread(self.notify, str(msg))
            except Exception as e:
                self.call_from_thread(self.notify, str(e), severity='error', title='Errore')
            self.call_from_thread(self._tick)

        self.run_worker(lavoro, thread=True, exclusive=False)

    def toggle_process(self, key):
        """Attiva/disattiva un processo del catalogo (in un thread)."""
        def lavoro():
            ok, msg = self.ctrl.toggle(key)
            if not ok:
                raise RuntimeError(msg)
            return msg

        self.run_bg(lavoro)

    # ------------------------------------------------------------------
    # Uscita
    # ------------------------------------------------------------------
    # Con una finestra modale aperta i tasti globali (q, numeri, ':', '?')
    # non devono agire sulla schermata sotto.
    _GLOBAL_ACTIONS = ('quit_app', 'detach', 'show', 'command', 'help', 'focus_sidebar')

    def check_action(self, action, parameters):
        if action in self._GLOBAL_ACTIONS and len(self.screen_stack) > 1:
            return False
        return True

    def action_force_quit(self):
        """
        Ctrl+C: funziona ovunque, anche con una finestra aperta. Nella sessione
        tmux fa exit (un Ctrl+C per abitudine non deve fermare la serra).
        """
        while len(self.screen_stack) > 1:
            self.pop_screen()
        if self.detachable:
            self.action_detach()
        else:
            self.action_quit_app()

    def action_detach(self):
        """Exit: chiude l'interfaccia lasciando attivi tutti i processi."""
        if not self.detachable:
            self.notify("L'uscita lasciando attivi i processi funziona solo aprendo la TUI "
                        "con il comando aerogreenhouse. Con q esci e fermi tutto.",
                        severity='warning', timeout=6)
            return
        err = self._tmux_detach()
        if err:
            self.notify(f"Uscita non riuscita: {err}", severity='error', title='Errore')

    def _tmux_detach(self):
        """
        Stacca il terminale dalla sessione tmux: il processo (e con lui job e
        letture) resta vivo. $TMUX, ereditata dal pannello, indica il server
        dedicato del launcher. Ritorna None se riuscito, altrimenti il motivo.
        """
        try:
            r = subprocess.run(['tmux', 'detach-client'], capture_output=True, text=True,
                               timeout=5)
        except (OSError, subprocess.SubprocessError) as e:
            return str(e)
        if r.returncode != 0:
            return (r.stderr or r.stdout).strip() or f"tmux ha risposto {r.returncode}"
        return None

    def action_quit_app(self):
        n = self.ctrl.active_count()
        avvisi = []
        if n:
            avvisi.append(f"{n} process{'o' if n == 1 else 'i'} attiv{'o' if n == 1 else 'i'} "
                          f"verr{'a' if n == 1 else 'anno'} fermat{'o' if n == 1 else 'i'} "
                          "e i relè spenti.")
        if self.ctrl.config_dirty:
            avvisi.append("Ci sono modifiche alla configurazione non scritte su config.yaml "
                          "(andranno perse).")
        if not avvisi:
            self.exit()
            return
        if self.detachable:
            avvisi.append("Per uscire lasciando i processi attivi usa d.")
        self.push_screen(ConfirmScreen('\n\n'.join(avvisi) + '\n\nFermare tutto e uscire?',
                                       'Quit'),
                         lambda ok: ok and self.exit())


def run(ctrl, simulation=False):
    """Avvia la TUI e, comunque finisca, ferma tutto e rilascia l'hardware."""
    try:
        AeroTUI(ctrl, simulation=simulation).run()
    finally:
        ctrl.shutdown()
    print('AeroGreenHouse: tutti i processi fermati. Program Terminated')


def main():
    try:
        ctrl = Controller()
    except Exception as e:
        print(f"Avvio non riuscito: {e}", file=sys.stderr)
        if os.environ.get(TMUX_ENV) == '1':
            # Nella sessione tmux il pannello si chiuderebbe subito con il
            # messaggio: lo si lascia leggere (Invio, o 60 s).
            print("Premi Invio per chiudere.", file=sys.stderr, flush=True)
            try:
                select.select([sys.stdin], [], [], 60)
            except (OSError, ValueError):
                pass
        return 1
    run(ctrl)
    return 0


if __name__ == '__main__':
    sys.exit(main())
