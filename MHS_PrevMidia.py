# -*- coding: utf-8 -*-
"""O que o MHS Audio Preview precisa saber sobre mídia, sem tocar nada (sem som, sem tela): quais arquivos tocam (áudio e
vídeo pelo ffmpeg, MIDI), qual porta MIDI é a que a pessoa escolheu mesmo que o Windows tenha trocado o número no fim do
nome, onde está o ffmpeg e o volume dentro dos limites."""
import os
import re
import shutil
import sys

# Áudio e vídeo (só o som) passam pelo ffmpeg; MIDI vai direto para a porta MIDI. Os módulos (.mod, .xm, .it) que o pygame tocava
# até a v3.1 deixaram de tocar: o ffmpeg que vai junto não os decodifica.
MIDI_EXTS = ['.mid', '.midi']
FFMPEG_EXTS = ['.mp3', '.wav', '.ogg', '.flac', '.m4a', '.opus', '.aac', '.wma', '.mp4', '.mkv', '.avi', '.webm', '.mov',
               '.aif', '.aiff', '.aifc']
TODAS_EXTS = MIDI_EXTS + FFMPEG_EXTS

PASTA_APP = os.path.dirname(os.path.abspath(sys.argv[0]))
VOLUME_PADRAO = 70

# Escolhas da saída de som (as mesmas do MHS Style Creator)
LATENCIAS = [("A mais baixa que o driver aceitar", 0), ("Curta, 10 milissegundos", 10),
             ("Média, 30 milissegundos", 30), ("Longa, 100 milissegundos", 100)]
LATENCIA_PADRAO_MS = 100          # pré-ouvir não precisa de latência baixa; quanto maior o buffer, menos engasga
NOME_AUTOMATICO = "Automático: saída padrão do Windows"
PASSO_VOLUME = 5
RESERVA_SEM_MIDI = "(nenhuma porta MIDI encontrada)"
DESCONECTADO = "%s (não conectado)"


def extensao(caminho):
    return os.path.splitext(caminho)[1].lower()


def eh_midia(caminho):
    return extensao(caminho) in TODAS_EXTS


def motor_de(caminho):
    """'ffmpeg' (áudio e vídeo), 'midi'; None se não toca por dentro."""
    ext = extensao(caminho)
    if ext in MIDI_EXTS:
        return "midi"
    if ext in FFMPEG_EXTS:
        return "ffmpeg"
    return None


def limitar_volume(valor):
    try:
        return max(0, min(100, int(valor)))
    except (TypeError, ValueError):
        return VOLUME_PADRAO


def achar_porta_certa(nome_salvo, portas_disponiveis):
    """A porta MIDI que a pessoa escolheu, mesmo que o Windows tenha trocado o número final do nome a cada logon
    ("Digital Keyboard-1 4" virando "Digital Keyboard-1 5"). O "-1"/"-2" faz parte da identidade da porta: só o número
    depois de um ESPAÇO é ignorado, nunca o traço. None se nenhuma bate."""
    if not nome_salvo:
        return None
    if nome_salvo in portas_disponiveis:
        return nome_salvo
    base_salva = re.sub(r'\s+\d+$', '', str(nome_salvo)).strip() or str(nome_salvo)
    for p in portas_disponiveis:
        if base_salva == re.sub(r'\s+\d+$', '', p).strip():
            return p
    for p in portas_disponiveis:
        if base_salva in p or p in base_salva:
            return p
    return None


def achar_ffmpeg(ffmpeg_config="", pasta_app=PASTA_APP, which=shutil.which):
    """O ffmpeg.exe: o escolhido pela pessoa, o que vai junto com o programa ou o do PATH. None se não achar."""
    for c in (ffmpeg_config, os.path.join(pasta_app, "ffmpeg.exe")):
        if c and os.path.isfile(c):
            return c
    return which("ffmpeg")
