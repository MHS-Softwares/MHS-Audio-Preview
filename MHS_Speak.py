# -*- coding: utf-8 -*-
"""Fala para o leitor de tela (mesmo esquema do MHS MIDI Sequencer: accessible_output2 numa fila, sem travar a janela)."""
import queue
import threading

enabled = True          # os testes desligam
LOG = []                # tudo que foi "falado" (util para testes)

try:
    from accessible_output2.outputs.auto import Auto
    _speaker = Auto()
except Exception:                      # sem leitor de tela ou sem o pacote: fica mudo, sem erro
    _speaker = None

_fila = queue.Queue()


def _worker():
    while True:
        item = _fila.get()
        if item is None:
            break
        text, interrupt = item
        try:
            _speaker.output(text, interrupt)
        except Exception:
            pass
        _fila.task_done()


if _speaker is not None:
    threading.Thread(target=_worker, daemon=True).start()


def speak(text, interrupt=True):
    """Fala `text`. interrupt=True corta o que estava sendo falado (como o falar(imediato=True) do Sequencer)."""
    LOG.append(text)
    del LOG[:-200]
    if not enabled or _speaker is None:
        return
    if interrupt:
        with _fila.mutex:
            _fila.queue.clear()
    _fila.put((text, interrupt))
