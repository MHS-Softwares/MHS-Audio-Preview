# -*- coding: utf-8 -*-
"""O preparo do teclado antes do MIDI tocar no MHS Audio Preview: o mesmo jeito do MHS MIDI Sequencer.

Por que existe: o Preview mandava o arquivo cru, na velocidade máxima. Um MIDI feito para teclado Yamaha (XG) abre com o System On, o
Reverb e o Chorus, o Drum Setup, os bancos e timbres, tudo no instante zero. O teclado leva um tempo para reiniciar e para alocar cada
efeito, e o que chegava nesse intervalo era descartado: os sysex e o Drum Setup "não eram respeitados". O Sequencer resolve assim, e o
Preview agora faz igual:
  1. antes de tudo, solta as notas, manda o reset (GM On + XG System On), espera 0,25 s e zera os controles (CC 121);
  2. manda o que o arquivo ajusta no começo (efeitos, Drum Setup, bancos, timbres, volumes) na ordem do arquivo, com fôlego: 10 ms entre
     um sysex e o seguinte e 0,25 s depois de uma troca de tipo de efeito (Reverb, Chorus, Variation, Inserção);
  3. só então o relógio da música começa. Os resets do arquivo (XG System On e GM On) não tocam de novo no meio da música, nem a cada
     volta do loop, e os sysex do começo (efeitos, Drum Setup) não são reenviados nas voltas seguintes (já estão no teclado).
Sem tela e sem dependência do mido: recebe mensagens com .type/.data e uma função para esperar, para poder ser testado com dublês."""

LIMITE_DO_PREPARO = 0.5        # o que o arquivo ajusta nos primeiros 0,5 s entra no preparo (como no Sequencer)
FOLEGO_DO_RESET = 0.25         # depois do XG System On (o teclado reinicia)
FOLEGO_DO_EFEITO = 0.25        # depois de uma troca de tipo de efeito
FOLEGO_ENTRE_SYSEX = 0.01
FOLEGO_FINAL = 0.05            # depois do último sysex do preparo, antes de a música começar

GM_ON = (0x7E, 0x7F, 0x09, 0x01)
XG_ON = (0x43, 0x10, 0x4C, 0x00, 0x00, 0x7E, 0x00)
CABECALHO_XG_SISTEMA = (0x43, 0x10, 0x4C, 0x00)


def _dados(msg):
    return tuple(getattr(msg, "data", ()) or ()) if getattr(msg, "type", "") == "sysex" else None


def eh_reset(msg):
    """XG System On, outros ajustes de sistema do XG (endereço 00) e GM System On: o Sequencer não os toca no meio da música."""
    d = _dados(msg)
    if d is None:
        return False
    return d[0:4] == CABECALHO_XG_SISTEMA or d == GM_ON


def eh_efeito(msg):
    """Reverb, Chorus, Variation e Inserção do XG (endereços 02 e 03)."""
    d = _dados(msg)
    return d is not None and len(d) >= 4 and d[0:3] == (0x43, 0x10, 0x4C) and d[3] in (0x02, 0x03)


def troca_de_tipo_de_efeito(msg):
    """O sysex que escolhe o TIPO de um efeito: o teclado precisa de 0,25 s para alocá-lo antes de aceitar o resto."""
    d = _dados(msg)
    if d is None or len(d) < 6 or d[0:3] != (0x43, 0x10, 0x4C):
        return False
    if d[3] == 0x02 and d[4] == 0x01 and d[5] in (0x00, 0x20, 0x40):
        return True
    return d[3] == 0x03 and d[5] == 0x00


def eh_nota(msg):
    return getattr(msg, "type", "") in ("note_on", "note_off")


def dividir(agenda):
    """Separa a agenda (lista de (instante, mensagem), ordenada) em (preparo, primeira volta, voltas seguintes):
    - preparo: o que o arquivo ajusta no começo (efeitos até 0,5 s; e, antes da primeira nota, qualquer controle, timbre ou sysex), sem os resets;
    - primeira volta: o resto da agenda (o preparo já foi mandado), sem os resets;
    - voltas seguintes: tudo menos os resets e os sysex que o preparo já mandou (efeitos, Drum Setup: já estão no teclado, e mandá-los de novo,
      colados, no fim do loop faria o teclado descartá-los); bancos, timbres e controles do começo voltam no instante certo."""
    primeira_nota = None
    for t, m in agenda:
        if getattr(m, "type", "") == "note_on" and getattr(m, "velocity", 1) > 0:
            primeira_nota = t
            break
    limite = LIMITE_DO_PREPARO if primeira_nota is None else min(LIMITE_DO_PREPARO, primeira_nota)
    preparo, primeira, demais = [], [], []
    for t, m in agenda:
        if eh_reset(m):
            continue
        no_preparo = (not eh_nota(m)) and ((eh_efeito(m) and t <= LIMITE_DO_PREPARO) or t <= limite)
        if no_preparo:
            preparo.append((t, m))
        else:
            primeira.append((t, m))
        if not (no_preparo and getattr(m, "type", "") == "sysex"):       # o que o preparo já mandou em sysex está no teclado: não repete
            demais.append((t, m))
    return preparo, primeira, demais


def porta_e_gm_gs_da_microsoft(nome_da_porta):
    """O sintetizador do Windows (Microsoft GS Wavetable) não entende o XG e o Sequencer não o reinicia: sem o reset do Yamaha."""
    return "microsoft" in str(nome_da_porta or "").lower()


def preparar(enviar, mensagem, esperar, preparo, nome_da_porta=""):
    """Faz o preparo, em ordem. 'enviar(msg)' manda para a porta; 'mensagem(tipo, **campos)' cria uma mensagem (mido.Message);
    'esperar(segundos)' devolve True se pediram para parar no meio (aí o preparo termina na hora). Devolve False se foi interrompido."""
    def tentar(msg):
        try:
            enviar(msg)
        except Exception:
            pass

    for c in range(16):                                    # notas soltas (como o all_notes_off do Sequencer)
        for controle, valor in ((123, 0), (64, 0), (1, 0)):
            tentar(mensagem("control_change", channel=c, control=controle, value=valor))
        tentar(mensagem("pitchwheel", channel=c, pitch=0))
    ms = porta_e_gm_gs_da_microsoft(nome_da_porta)
    if not ms:
        tentar(mensagem("sysex", data=list(GM_ON)))
        if esperar(FOLEGO_ENTRE_SYSEX):
            return False
        tentar(mensagem("sysex", data=list(XG_ON)))
        if esperar(FOLEGO_DO_RESET):
            return False
    for c in range(16):
        tentar(mensagem("control_change", channel=c, control=121, value=0))
    mandou_sysex = False
    for _, msg in preparo:
        tentar(msg)
        if getattr(msg, "type", "") == "sysex":
            mandou_sysex = True
            if esperar(FOLEGO_DO_EFEITO if troca_de_tipo_de_efeito(msg) else FOLEGO_ENTRE_SYSEX):
                return False
    if mandou_sysex and esperar(FOLEGO_FINAL):
        return False
    return True
