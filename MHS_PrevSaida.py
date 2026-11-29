# -*- coding: utf-8 -*-
"""A saída de som do MHS Audio Preview, portada do MHS Style Creator (MHS_AudioSaida.py): um fluxo contínuo do PortAudio
(sounddevice) na placa e no sistema de som escolhidos (ASIO, WASAPI, DirectSound, MME ou WDM-KS), alimentado por uma fila
de PCM. A placa PEDE o áudio pelo relógio dela, em vez de o programa empurrar pedaços de 1 segundo como o mixer do pygame
fazia (era isso que engasgava). Sem a sincronia com MIDI do Style Creator, que o Audio Preview não precisa.

Sem tela. Sem print: os erros vão para quem chamou. 'sd is None' quando o sounddevice não está instalado."""
import array
import os
import sys
import threading
import time
import warnings

from MHS_PrevMidia import LATENCIAS, LATENCIA_PADRAO_MS, NOME_AUTOMATICO  # noqa: F401

# O sounddevice (PortAudio) só mostra o ASIO se esta variável existir ANTES do primeiro "import sounddevice".
os.environ.setdefault("SD_ENABLE_ASIO", "1")
ERRO_BIBLIOTECA = None
try:
    import _sounddevice_data  # noqa: F401  (os .dll do PortAudio: o compilador só os leva se ele aparecer aqui)
    import sounddevice as sd
except Exception as _e:        # sem a biblioteca ou sem o PortAudio
    sd = None
    ERRO_BIBLIOTECA = "%s: %s" % (_e.__class__.__name__, _e)

try:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        import audioop         # volume em C; sumiu no Python 3.13 (aí cai na conta em Python puro)
except ImportError:
    audioop = None

TAXA = 44100
BYTES_POR_FRAME = 4                      # 16 bits, estéreo
PEDACO = 16384                           # o que se lê do ffmpeg de cada vez (~93 ms)
FILA_MAXIMA_S = 1.0                      # quanto de áudio já decodificado espera na fila
PRE_ENCHER_S = 0.25                      # começa a sair quando a fila chega a isto (evita falha no início)
OCIOSO_SEGUNDOS = 20.0                   # sem tocar por tanto tempo, fecha a saída (o ASIO prende a interface de outros programas)



def disponivel():
    return sd is not None


def aplicar_volume(dados, fator):
    """O PCM (16 bits) com o volume de 0.0 a 1.0 aplicado."""
    if fator >= 0.999:
        return dados
    if fator <= 0.0:
        return bytes(len(dados))
    if audioop is not None:
        return audioop.mul(dados, 2, fator)
    amostras = array.array('h')
    amostras.frombytes(dados[:len(dados) - len(dados) % 2])
    return array.array('h', [int(x * fator) for x in amostras]).tobytes()


# ---------------------------------------------------------------- placas e sistemas de som

def _no_principal(funcao, espera=4.0):
    """Os drivers ASIO só carregam (e descarregam) na thread principal, a que tem o COM da janela: aberto de dentro de
    outra thread, o PortAudio devolve "Failed to load ASIO driver". Quem chama de outra thread pede à janela e espera."""
    try:
        import wx
        app = wx.GetApp()
        if app is None or wx.IsMainThread():
            return funcao()
    except Exception:
        return funcao()
    pronto = threading.Event()
    caixa = {}

    def executar():
        try:
            caixa['valor'] = funcao()
        except BaseException as e:
            caixa['erro'] = e
        finally:
            pronto.set()
    wx.CallAfter(executar)
    if not pronto.wait(espera):
        raise RuntimeError("a janela principal não respondeu a tempo para abrir a saída de áudio")
    if 'erro' in caixa:
        raise caixa['erro']
    return caixa.get('valor')


def listar_sistemas():
    if sd is None:
        return []
    return [h['name'] for h in sd.query_hostapis()]


def listar_saidas(sistema):
    """[(índice no PortAudio, nome)] das placas com saída dentro do sistema de som."""
    if sd is None:
        return []
    saida = []
    for i, d in enumerate(sd.query_devices()):
        if d['max_output_channels'] > 0 and sd.query_hostapis(d['hostapi'])['name'] == sistema:
            saida.append((i, d['name']))
    return saida


def achar_saida(sistema, nome):
    """O Windows às vezes renumera ou encurta o nome da placa: tenta o nome igual e depois o começo dele."""
    saidas = listar_saidas(sistema)
    for i, n in saidas:
        if n == nome:
            return i
    base = (nome or "").strip().lower()
    for i, n in saidas:
        if base and (n.lower().startswith(base) or base.startswith(n.lower())):
            return i
    return None


def pares_de_canais(indice):
    """[(canal inicial, "1 e 2")...]: o ASIO deixa escolher em qual par de saídas o áudio sai."""
    n = int(sd.query_devices(indice)['max_output_channels'])
    pares = [(c, "%d e %d" % (c + 1, c + 2)) for c in range(0, n - 1, 2)]
    return pares or [(0, "1")]


def saida_padrao_wasapi():
    """Índice da saída padrão do Windows dentro do WASAPI, ou None."""
    if sd is None:
        return None
    try:
        for h in sd.query_hostapis():
            if h['name'] == 'Windows WASAPI' and h.get('default_output_device', -1) >= 0:
                return h['default_output_device']
    except Exception:
        pass
    return None


def nome_da_padrao():
    """O nome da placa que o modo Automático usa (a saída padrão do Windows no WASAPI), ou None se não há."""
    indice = saida_padrao_wasapi()
    if indice is None:
        return None
    try:
        return sd.query_devices(indice)['name']
    except Exception:
        return None


def indice_da_escolha(host, nome):
    """O índice da placa para a configuração (audio_host, audio_saida): ("" , _) é a saída padrão do Windows (WASAPI).
    Devolve (índice ou None, explicação se a placa escolhida não foi achada)."""
    if not host:
        return saida_padrao_wasapi(), None
    indice = achar_saida(host, nome)
    if indice is None:
        return saida_padrao_wasapi(), "A saída de áudio %s (%s) não está disponível." % (nome or "?", host)
    return indice, None


def pcm_de_teste():
    """Três toques curtos (1 kHz) em um segundo, para ouvir a saída escolhida."""
    import math
    amostras = array.array('h', bytes(TAXA * BYTES_POR_FRAME))
    tamanho = TAXA // 25
    for inicio in (0, TAXA // 3, 2 * TAXA // 3):
        for i in range(tamanho):
            v = int(9000 * math.sin(2 * math.pi * 1000 * i / TAXA) * (1 - i / tamanho))
            amostras[2 * (inicio + i)] = v
            amostras[2 * (inicio + i) + 1] = v
    return amostras.tobytes()


def reiniciar_portaudio():
    """O PortAudio só lê as placas de som UMA vez, quando inicia: uma placa ligada depois (o teclado em USB), ou outra que virou a
    padrão do Windows, só aparece depois de reiniciá-lo. Só chamar com TODAS as saídas fechadas. Devolve True se reiniciou."""
    if sd is None:
        return False
    try:
        sd._terminate()
    except Exception:
        pass
    try:
        sd._initialize()
        return True
    except Exception:
        return False


def impressao_dos_dispositivos():
    """Algo barato que muda quando uma placa de som entra, sai ou vira a padrão do Windows. Lê pelo winmm (sem mexer no
    PortAudio, que não deve ser reiniciado à toa: o ASIO prende a interface). None se não deu para ler."""
    try:
        import ctypes

        class _Caps(ctypes.Structure):
            _fields_ = [("wMid", ctypes.c_ushort), ("wPid", ctypes.c_ushort), ("vDriverVersion", ctypes.c_uint),
                        ("szPname", ctypes.c_wchar * 32), ("dwFormats", ctypes.c_uint), ("wChannels", ctypes.c_ushort),
                        ("wReserved1", ctypes.c_ushort), ("dwSupport", ctypes.c_uint)]

        winmm = ctypes.windll.winmm
        nomes = []
        for i in range(winmm.waveOutGetNumDevs()):
            caps = _Caps()
            if winmm.waveOutGetDevCapsW(ctypes.c_size_t(i), ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                nomes.append(caps.szPname)
        padrao = ctypes.c_uint(0xFFFFFFFF)
        sinais = ctypes.c_uint(0)
        winmm.waveOutMessage.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        if winmm.waveOutMessage(0xFFFFFFFF, 0x2015, ctypes.addressof(padrao), ctypes.addressof(sinais)) != 0:
            padrao = ctypes.c_uint(0xFFFFFFFF)          # DRVM_MAPPER_PREFERRED_GET não respondeu: só os nomes contam
        return (tuple(nomes), padrao.value)
    except Exception:
        return None


# ---------------------------------------------------------------- a fila de PCM entre o ffmpeg e a placa

class FilaDePcm(object):
    """Bytes de PCM esperando a placa pedir. Quem decodifica escreve (e espera se a fila encheu); a placa lê pelo
    callback, sem nunca esperar: se faltar áudio, devolve menos e o callback completa com silêncio."""

    def __init__(self, maximo):
        self.maximo = maximo
        self._dados = bytearray()
        self._trava = threading.Condition()

    def tamanho(self):
        with self._trava:
            return len(self._dados)

    def escrever(self, dados, parar):
        """Põe 'dados' na fila, esperando haver lugar. Devolve False se pediram para parar antes."""
        with self._trava:
            while len(self._dados) + len(dados) > self.maximo and self._dados:
                if parar.is_set():
                    return False
                self._trava.wait(0.02)
            if parar.is_set():
                return False
            self._dados += dados
            return True

    def ler(self, n):
        with self._trava:
            tirar = min(n, len(self._dados))
            saida = bytes(self._dados[:tirar])
            del self._dados[:tirar]
            self._trava.notify_all()
            return saida

    def limpar(self):
        with self._trava:
            self._dados.clear()
            self._trava.notify_all()


# ---------------------------------------------------------------- o fluxo de saída

class Saida(object):
    """Um fluxo aberto na placa escolhida. Fica aberto entre um arquivo e outro (abrir um driver ASIO leva uma fração de
    segundo) e fecha sozinho depois de OCIOSO_SEGUNDOS parado."""

    def __init__(self, indice=None, canal_inicial=0, latencia_ms=0):
        self.indice = indice
        self.canal_inicial = canal_inicial
        self.latencia_ms = latencia_ms
        self.taxa = TAXA
        self.latencia_s = 0.0
        self.volume = 0.7
        self.erro = None
        self.faltas = 0                         # quantas vezes a placa pediu áudio e a fila estava vazia
        self.fila = FilaDePcm(int(TAXA * BYTES_POR_FRAME * FILA_MAXIMA_S))
        self._fluxo = None
        self._tocando = False
        self._iniciou = False
        self._timer = None
        self._trava = threading.Lock()

    @property
    def aberta(self):
        return self._fluxo is not None

    def abrir(self):
        """Abre a placa (na thread principal, por causa do ASIO). Levanta a exceção se não abrir."""
        if self._fluxo is not None:
            return
        self._cancelar_timer()
        _no_principal(self._abrir_aqui)

    def _abrir_aqui(self):
        if self._fluxo is not None:
            return
        indice = self.indice if self.indice is not None else sd.default.device[1]
        info = sd.query_devices(indice)
        sistema = sd.query_hostapis(info['hostapi'])['name']
        extra = None
        if sistema == 'ASIO':
            extra = sd.AsioSettings(channel_selectors=[self.canal_inicial, self.canal_inicial + 1])
        elif sistema == 'Windows WASAPI':
            extra = sd.WasapiSettings(auto_convert=True)
        latencia = 'low' if not self.latencia_ms else self.latencia_ms / 1000.0
        taxas = [TAXA]
        padrao = int(info['default_samplerate'])
        if padrao != TAXA:
            taxas.append(padrao)
        ultimo_erro = None
        for taxa in taxas:
            try:
                fluxo = sd.RawOutputStream(samplerate=taxa, channels=2, dtype='int16', device=indice,
                                           latency=latencia, callback=self._cb, extra_settings=extra)
                fluxo.start()
            except Exception as e:
                ultimo_erro = e
                continue
            self._fluxo = fluxo
            self.taxa = taxa
            try:
                self.latencia_s = float(fluxo.latency)
            except Exception:
                self.latencia_s = 0.0
            return
        raise ultimo_erro

    def _cb(self, saida, frames, tempo, status):
        """A placa pede 'frames' frames. Nunca espera: sem áudio na fila, sai silêncio."""
        n = frames * BYTES_POR_FRAME
        if not self._tocando:
            saida[:n] = bytes(n)
            return
        if not self._iniciou:
            if self.fila.tamanho() < int(self.taxa * BYTES_POR_FRAME * PRE_ENCHER_S):
                saida[:n] = bytes(n)
                return
            self._iniciou = True
        dados = self.fila.ler(n)
        if len(dados) < n:
            self.faltas += 1
            dados += bytes(n - len(dados))
        saida[:n] = aplicar_volume(dados, self.volume)

    def comecar(self):
        """Uma música nova vai entrar na fila: zera e libera a saída."""
        self._cancelar_timer()
        self.fila.limpar()
        self._iniciou = False
        self.faltas = 0
        self._tocando = True

    def parar(self):
        """Para de sair som e esvazia a fila; a placa continua aberta por um tempo (troca rápida de arquivo)."""
        self._tocando = False
        self.fila.limpar()
        if self._fluxo is not None:
            with self._trava:
                if self._timer is None:
                    self._timer = threading.Timer(OCIOSO_SEGUNDOS, self._fechar_ocioso)
                    self._timer.daemon = True
                    self._timer.start()

    def definir_volume(self, fator):
        self.volume = max(0.0, min(1.0, float(fator)))

    def _cancelar_timer(self):
        with self._trava:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None

    def _fechar_ocioso(self):
        """Roda numa thread do Timer: quem fecha o driver (ASIO) é a janela principal."""
        try:
            import wx
            wx.CallAfter(self._fechar_se_parada)
        except Exception:
            self._fechar_se_parada()

    def _fechar_se_parada(self):
        if not self._tocando:
            self.fechar()

    def fechar(self):
        self._tocando = False
        self._cancelar_timer()
        fluxo, self._fluxo = self._fluxo, None
        if fluxo is not None:
            try:
                fluxo.stop()
                fluxo.close()
            except Exception:
                pass
        self.fila.limpar()
