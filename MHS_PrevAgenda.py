# -*- coding: utf-8 -*-
"""O relógio do MIDI do MHS Audio Preview: transforma o arquivo numa agenda (instante, mensagem) feita UMA vez e toca essa agenda
com precisão de ~1 ms, sem depender da resolução do relógio do Windows.

Por que existe: o laço antigo percorria o arquivo com 'for msg in mid' (o mido junta e ordena as faixas só na hora da primeira
mensagem, o que atrasa a partida de um MIDI grande) e esperava cada nota com Event.wait, que no Windows acorda só de 15,6 em
15,6 ms quando ninguém pede um relógio melhor: a nota saía até ~15 ms fora do lugar, de um jeito diferente a cada nota. Aqui:
  - a agenda sai pronta antes de abrir a porta (nada de ordenar faixa com a música tocando);
  - a espera longa é grossa (acorda com folga) e os últimos milissegundos são finos, então a nota cai no instante certo;
  - cada volta do loop continua o relógio da anterior (soma a duração), sem emenda e sem acumular erro;
  - no mesmo instante, o note off sai antes do note on (a nota repetida não é engolida) e os controles antes das notas.
Sem tela e sem dependência do mido: só recebe mensagens com .type/.is_meta/.velocity/.time, para poder ser testado com dublês."""
import sys
import threading
import time

MARGEM_MINIMA = 0.003          # a espera grossa acorda pelo menos 3 ms antes do instante; o resto é espera fina
MARGEM_MAXIMA = 0.025
VOLTA_MINIMA = 0.25            # um arquivo sem duração não pode virar um laço sem pausa
ATRASO_INICIAL = 0.03          # folga entre "começar" e a primeira mensagem (a porta acabou de abrir)


def prioridade(msg):
    """Ordem das mensagens no MESMO instante: 0 = note off, 1 = controles, programa, pitch, sysex, 2 = note on."""
    tipo = getattr(msg, "type", "")
    if tipo == "note_off" or (tipo == "note_on" and getattr(msg, "velocity", 1) == 0):
        return 0
    if tipo == "note_on":
        return 2
    return 1


def preparar_agenda(mensagens):
    """'mensagens' é o que o mido devolve ao iterar o arquivo (cada uma com .time = segundos desde a anterior, já com os
    andamentos aplicados). Devolve (agenda, duração): a agenda é uma lista de (instante em segundos, mensagem) ordenada, sem as
    mensagens meta; a duração é o instante da última mensagem do arquivo (inclui o end_of_track), o ponto onde o loop recomeça."""
    brutas = []
    acumulado = 0.0
    for ordem, msg in enumerate(mensagens):
        acumulado += msg.time
        if getattr(msg, "is_meta", False):
            continue
        brutas.append((acumulado, prioridade(msg), ordem, msg))
    brutas.sort(key=lambda e: (e[0], e[1], e[2]))
    return [(t, msg) for t, _, _, msg in brutas], max(acumulado, VOLTA_MINIMA)


def ajustar_thread_para_tempo_real():
    """Pede ao Windows o relógio de 1 ms para este processo e prioridade alta para esta thread (como o MHS MIDI Sequencer faz).
    Devolve a função que desfaz o pedido. Fora do Windows, ou se falhar, não faz nada."""
    if sys.platform != "win32":
        return lambda: None
    try:
        import ctypes
        winmm = ctypes.windll.winmm
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentThread.restype = ctypes.c_void_p
        kernel.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
        pediu = winmm.timeBeginPeriod(1) == 0
        antes = None
        try:
            kernel.GetThreadPriority.argtypes = [ctypes.c_void_p]
            manipulador = kernel.GetCurrentThread()
            antes = kernel.GetThreadPriority(manipulador)
            kernel.SetThreadPriority(manipulador, 2)             # THREAD_PRIORITY_HIGHEST
        except Exception:
            manipulador = None

        def desfazer():
            try:
                if manipulador is not None and antes is not None and antes != 0x7FFFFFFF:
                    kernel.SetThreadPriority(manipulador, antes)
            except Exception:
                pass
            try:
                if pediu:
                    winmm.timeEndPeriod(1)
            except Exception:
                pass
        return desfazer
    except Exception:
        return lambda: None


def medir_atraso_de_acordar(esperar, repeticoes=6, alvo=0.002, relogio=time.perf_counter):
    """O quanto uma espera de 'alvo' segundos passa do tempo no pior de algumas tentativas (0,2 ms quando o relógio do Windows está
    em 1 ms; ~14 ms quando está nos 15,6 ms de fábrica). É daqui que sai a folga da espera grossa."""
    pior = 0.0
    for _ in range(repeticoes):
        t = relogio()
        esperar(alvo)
        pior = max(pior, relogio() - t - alvo)
    return pior


class Agenda(object):
    """Toca a agenda em loop. 'enviar(msg)' manda para a porta; 'parar' é um threading.Event; 'continua()' devolve False quando
    esta reprodução deixou de valer (outro arquivo foi pedido). 'nova_espera' cria um Event só para medir a precisão do relógio
    (o mesmo tipo do 'parar'); 'relogio' e 'dormir' existem para os testes."""

    def __init__(self, agenda, duracao, enviar, parar, continua=None, relogio=time.perf_counter, dormir=time.sleep,
                 nova_espera=threading.Event, primeira_volta=None):
        self.agenda = agenda
        self.primeira_volta = agenda if primeira_volta is None else primeira_volta       # a 1ª volta pode ter menos (o preparo já foi mandado)
        self.duracao = max(duracao, VOLTA_MINIMA)
        self.enviar = enviar
        self.parar = parar
        self.continua = continua or (lambda: True)
        self.relogio = relogio
        self.dormir = dormir
        self.nova_espera = nova_espera
        self.voltas = 0
        self.margem = MARGEM_MINIMA              # quanto antes do instante a espera grossa acorda
        self.dorme_fino = True                   # o sono de ~0,5 ms é confiável (senão só cede a vez e olha o relógio)

    def calibrar(self):
        """Mede, nesta máquina e agora, o quanto as esperas passam do tempo, e escolhe a folga da espera grossa: se o relógio do
        Windows está grosso (15,6 ms), a espera grossa acorda cedo o bastante e os últimos ms são de espera fina."""
        atraso = medir_atraso_de_acordar(self.nova_espera().wait, relogio=self.relogio)
        self.margem = min(MARGEM_MAXIMA, max(MARGEM_MINIMA, atraso + 0.002))
        self.dorme_fino = medir_atraso_de_acordar(lambda s: self.dormir(0.0005), alvo=0.0005, relogio=self.relogio) < 0.0015

    def _ativa(self):
        return self.continua() and not self.parar.is_set()

    def esperar_ate(self, alvo):
        """Espera até 'alvo' (relógio absoluto). False se pediram para parar no meio."""
        while True:
            falta = alvo - self.relogio()
            if falta <= 0:
                return self._ativa()
            if not self._ativa():
                return False
            if falta > self.margem + 0.001:
                self.parar.wait(falta - self.margem)            # grossa: acorda na hora se pedirem para parar
            elif self.dorme_fino and falta > 0.0015:
                self.dormir(0.0005)                             # fina: ~1 ms
            else:
                self.dormir(0)                                  # os últimos instantes: só cede a vez e olha o relógio de novo

    def tocar(self):
        self.calibrar()
        inicio = self.relogio() + ATRASO_INICIAL
        while self._ativa():
            for t, msg in (self.primeira_volta if self.voltas == 0 else self.agenda):
                if not self.esperar_ate(inicio + t):
                    return
                self.enviar(msg)
            if not self.esperar_ate(inicio + self.duracao):     # o fim do arquivo (o end_of_track) conta: o loop respeita o compasso final
                return
            inicio += self.duracao                              # a próxima volta continua o MESMO relógio: sem emenda, sem erro acumulado
            self.voltas += 1
