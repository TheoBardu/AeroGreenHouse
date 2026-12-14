#!/usr/bin/env bash
# Installa il comando `aerogreenhouse` per l'utente corrente.
#
#   bash tui/install.sh
#
# Crea il link ~/.local/bin/aerogreenhouse -> tui/aerogreenhouse.
# Non tocca nient'altro: per disinstallare basta rm ~/.local/bin/aerogreenhouse

set -e

TUI_DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$TUI_DIR")"
BIN_DIR="$HOME/.local/bin"

chmod +x "$TUI_DIR/aerogreenhouse"
mkdir -p "$BIN_DIR"
ln -sf "$TUI_DIR/aerogreenhouse" "$BIN_DIR/aerogreenhouse"
echo "Installato: $BIN_DIR/aerogreenhouse -> $TUI_DIR/aerogreenhouse"

case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *)
        echo
        echo "ATTENZIONE: $BIN_DIR non e' nel PATH. Aggiungi a ~/.bashrc:"
        echo "    export PATH=\"\$HOME/.local/bin:\$PATH\""
        echo "e riapri il terminale (o esegui: source ~/.bashrc)."
        ;;
esac

# Textual e' l'unica dipendenza in piu' rispetto alla GUI.
PYTHON=python3
for venv in venv .venv; do
    if [ -x "$PROJECT_DIR/$venv/bin/python" ]; then
        PYTHON="$PROJECT_DIR/$venv/bin/python"
        break
    fi
done
if ! "$PYTHON" -c "import textual" 2>/dev/null; then
    echo
    echo "Manca la libreria Textual per $PYTHON. Installala con uno di questi:"
    echo "    $PYTHON -m pip install -r $TUI_DIR/requirements.txt"
    echo "    $PYTHON -m pip install --break-system-packages -r $TUI_DIR/requirements.txt   # Raspberry Pi OS Bookworm senza venv"
fi

# tmux tiene vivi i processi quando la TUI viene chiusa con "exit" (tasto d)
# o quando cade la connessione SSH.
if ! command -v tmux >/dev/null 2>&1; then
    echo
    echo "Manca tmux, necessario per lasciare i processi attivi a TUI chiusa. Installalo con:"
    echo "    sudo apt install tmux"
fi

echo
echo "Avvia con: aerogreenhouse   (aerogreenhouse --help per gli altri comandi)"
