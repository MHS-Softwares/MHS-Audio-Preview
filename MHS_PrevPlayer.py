# -*- coding: utf-8 -*-
"""O motor de reprodução do MHS Audio Preview. Áudio e vídeo (só o som): o ffmpeg decodifica para PCM e a saída do PortAudio
(MHS_PrevSaida, o mesmo desenho do MHS Style Creator) toca pela placa escolhida. MIDI: mido/rtmidi. Tudo em loop (é um
preview).

O relógio do MIDI (agenda pronta antes de tocar, espera precisa, loop sem emenda) está em MHS_PrevAgenda.

Sem tela e sem print: os erros vão para a função 'ao_errar', que a janela liga à fala. Sem o sounddevice,
'ERRO_BIBLIOTECAS' diz o motivo e AudioPlayer() não cria."""
import os
import subprocess
import sys
import threading

import MHS_PrevAgenda as agenda_midi
import MHS_PrevMidia as midia
import MHS_PrevPreparo as preparo_midi
import MHS_PrevSaida as saida

ERRO_BIBLIOTECAS = saida.ERRO_BIBLIOTECA
try:
    import mido
    import mido.backends.rtmidi  # noqa: F401  (o Nuitka precisa ver o backend)
    import rtmidi  # noqa: F401
    ERRO_MIDI = None
except Exception as _e:            # sem o mido/rtmidi só o MIDI deixa de tocar
    mido = None
    ERRO_MIDI = "%s: %s" % (_e.__class__.__name__, _e)


def disponivel():
    return ERRO_BIBLIOTECAS is None


class AudioPlayer(object):
    def __init__(self, ffmpeg_path=None, ao_errar=None):
        if ERRO_BIBLIOTECAS is not None:
            raise RuntimeError(ERRO_BIBLIOTECAS)
        try:
            # O callback da placa é Python: se outra thread (a janela) está com o GIL, ele espera até 5 ms (o padrão) e
            # pode perder o bloco. 0,5 ms deixa o callback entrar quase na hora (o mesmo ajuste do Style Creator).
            sys.setswitchinterval(0.0005)
        except Exception:
            pass
        self.ffmpeg_path = ffmpeg_path
        self.ao_errar = ao_errar
        self.arquivo_atual = None
        self.escolha = ("", "", 0, midia.LATENCIA_PADRAO_MS)      # (sistema de som, placa, canal inicial, buffer em ms)
        self.midi_device_name = None
        self.volume_level = 0.7
        self.midi_thread = None
        self.midi_port = None
        self.ffmpeg_thread = None
        self.ffmpeg_process = None
        self.play_token = 0
        self._parar = None                     # aviso de parada da reprodução atual (threading.Event)
        self._saida = None                     # a saída aberta na placa (MHS_PrevSaida.Saida)
        self._avisou_saida = False
        self._teste = None

    def _erro(self, texto):
        if self.ao_errar is not None:
            try:
                self.ao_errar(texto)
            except Exception:
                pass

    # -- configuração
    def dispositivos_midi(self):
        try:
            return list(mido.get_output_names())
        except Exception:
            return []

    def definir_saida(self, host, nome, canais, latencia_ms):
        """A placa do áudio. host "" = a saída padrão do Windows. Mudou: fecha a que estava aberta (a próxima abre a nova)."""
        nova = (host or "", nome or "", int(canais or 0), int(latencia_ms or 0))
        if nova != self.escolha:
            self.escolha = nova
            self._avisou_saida = False
            if self._saida is not None:
                self._saida.fechar()
                self._saida = None

    def definir_saida_midi(self, nome):
        self.midi_device_name = nome or None

    def definir_volume(self, volume_int):
        self.volume_level = midia.limitar_volume(volume_int) / 100.0
        if self._saida is not None:
            self._saida.definir_volume(self.volume_level)

    def _nova_saida(self, indice, canais, latencia_ms):
        s = saida.Saida(indice, canais, latencia_ms)
        s.definir_volume(self.volume_level)
        s.abrir()
        return s

    def _obter_saida(self):
        """A saída aberta: a de antes (reabre se o tempo ocioso a fechou) ou uma nova na placa escolhida. Se a placa
        escolhida não existe mais ou não abre, cai na saída padrão do Windows e avisa uma vez."""
        if self._saida is not None:
            self._saida.abrir()
            return self._saida
        host, nome, canais, latencia = self.escolha
        indice, aviso = saida.indice_da_escolha(host, nome)
        if aviso and not self._avisou_saida:
            self._avisou_saida = True
            self._erro(aviso + " Tocando pela padrão do Windows.")
        try:
            self._saida = self._nova_saida(indice, canais if not aviso else 0, latencia)
        except Exception as e:
            if not host:
                raise
            if not self._avisou_saida:
                self._avisou_saida = True
                self._erro("A saída de áudio escolhida não abriu (%s). Tocando pela padrão do Windows." % e)
            self._saida = self._nova_saida(saida.saida_padrao_wasapi(), 0, latencia)
        return self._saida

    # -- tocar e parar
    def tocar(self, caminho):
        self.parar()
        self.arquivo_atual = caminho
        motor = midia.motor_de(caminho)
        self.play_token += 1
        meu_token = self.play_token
        self._parar = threading.Event()
        meu_parar = self._parar
        if motor == "ffmpeg":
            if not self.ffmpeg_path or not os.path.exists(self.ffmpeg_path):
                self.arquivo_atual = None
                self._erro("ffmpeg.exe não encontrado. O áudio e o vídeo precisam dele na pasta do programa.")
                return
            try:
                saida_atual = self._obter_saida()
            except Exception as e:
                self.arquivo_atual = None
                self._erro("Não consegui abrir a saída de áudio: %s" % e)
                return
            saida_atual.comecar()
            self.ffmpeg_thread = threading.Thread(target=self._loop_ffmpeg, args=(caminho, meu_token, meu_parar, saida_atual),
                                                  daemon=True)
            self.ffmpeg_thread.start()
        elif motor == "midi":
            self.midi_thread = threading.Thread(target=self._loop_midi, args=(caminho, meu_token, meu_parar), daemon=True)
            self.midi_thread.start()
        else:
            self.arquivo_atual = None

    def comando_ffmpeg(self, caminho, taxa=saida.TAXA):
        return [self.ffmpeg_path, "-nostdin", "-loglevel", "quiet", "-i", caminho,
                "-vn", "-ac", "2", "-ar", str(taxa), "-f", "s16le", "-"]

    def _abrir_ffmpeg(self, caminho, taxa):
        info = subprocess.STARTUPINFO()                   # esconde a janela preta do CMD
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        return subprocess.Popen(self.comando_ffmpeg(caminho, taxa), startupinfo=info, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)

    def alimentar(self, leitura, destino, meu_token, parar):
        """Lê PCM de 'leitura' (devolve até N bytes; b'' no fim) e põe na fila da saída, sempre em quadros inteiros.
        Devolve (chegou ao fim do arquivo, quantos bytes passaram). False no primeiro valor = pararam no meio."""
        total, sobra = 0, b""
        while True:
            dados = leitura(saida.PEDACO)
            if self.play_token != meu_token or parar.is_set():
                return False, total
            if not dados:
                return True, total
            dados = sobra + dados
            corte = len(dados) - len(dados) % saida.BYTES_POR_FRAME
            dados, sobra = dados[:corte], dados[corte:]
            if not dados:
                continue
            if not destino.fila.escrever(dados, parar):
                return False, total
            total += len(dados)

    def _loop_ffmpeg(self, caminho, meu_token, parar, destino):
        try:
            while self.play_token == meu_token and not parar.is_set():
                processo = self._abrir_ffmpeg(caminho, destino.taxa)
                self.ffmpeg_process = processo
                try:
                    chegou_ao_fim, total = self.alimentar(processo.stdout.read, destino, meu_token, parar)
                finally:
                    for passo in (processo.kill, processo.stdout.close, lambda: processo.wait(timeout=1.0)):
                        try:
                            passo()
                        except Exception:
                            pass
                    if self.ffmpeg_process is processo:
                        self.ffmpeg_process = None
                if not chegou_ao_fim:
                    break
                if total == 0:                          # nada saiu do ffmpeg: arquivo estragado; não fica recomeçando à toa
                    self._erro("Não consegui decodificar %s." % os.path.basename(caminho))
                    break
                # fim do arquivo: o que já está na fila cobre o tempo de recomeçar (loop sem falha)
        except Exception as e:
            if self.play_token == meu_token:
                self._erro("Erro ao tocar pelo ffmpeg: %s" % e)

    def _abrir_porta_midi(self, nome_porta, meu_token, parar):
        """Placas como o Microsoft GS Wavetable Synth só deixam UM programa por vez: se a porta ainda está sendo fechada
        (troca rápida de arquivo) ou ocupada, tenta de novo por até 2 s."""
        ultimo_erro = None
        for _ in range(40):
            if self.play_token != meu_token or parar.is_set():
                return None
            try:
                return mido.open_output(nome_porta)
            except Exception as e:
                ultimo_erro = e
                if parar.wait(0.05):
                    return None
        self._erro("Não consegui abrir a saída MIDI: %s" % ultimo_erro)
        return None

    def _loop_midi(self, caminho, meu_token, parar):
        # A porta é DESTA thread: só ela envia, reseta e fecha (parar() espera a thread terminar antes de seguir).
        porta = None
        try:
            if mido is None:
                self._erro("O MIDI não está disponível neste computador (%s)." % ERRO_MIDI)
                return
            nome = midia.achar_porta_certa(self.midi_device_name, self.dispositivos_midi()) if self.midi_device_name else None
            mid = mido.MidiFile(caminho)
            # A agenda sai pronta ANTES de abrir a porta: juntar e ordenar as faixas de um MIDI grande leva dezenas de ms, e feito
            # com a música tocando atrasava e amontoava as primeiras notas (ver MHS_PrevAgenda).
            agenda, duracao = agenda_midi.preparar_agenda(mid)
            preparo, primeira_volta, demais_voltas = preparo_midi.dividir(agenda)
            porta = self._abrir_porta_midi(nome, meu_token, parar)
            if porta is None:
                return
            self.midi_port = porta
            # O teclado precisa de tempo para reiniciar e alocar efeitos: o reset, os efeitos e o Drum Setup do começo do arquivo
            # saem com fôlego ANTES de o relógio da música começar (como no MHS MIDI Sequencer); ver MHS_PrevPreparo.
            terminou = preparo_midi.preparar(porta.send, lambda tipo, **campos: mido.Message(tipo, **campos),
                                             lambda s: parar.wait(s) or self.play_token != meu_token, preparo,
                                             getattr(porta, "name", nome))
            if not terminou:
                return
            desfazer_relogio = agenda_midi.ajustar_thread_para_tempo_real()
            try:
                agenda_midi.Agenda(demais_voltas, duracao, porta.send, parar, lambda: self.play_token == meu_token,
                                   primeira_volta=primeira_volta).tocar()
            finally:
                desfazer_relogio()
        except Exception as e:
            if self.play_token == meu_token:
                self._erro("Erro ao tocar o MIDI: %s" % e)
        finally:
            if porta:
                for passo in (porta.reset, porta.close):       # All Notes Off ANTES de fechar, nesta mesma thread
                    try:
                        passo()
                    except Exception:
                        pass
                if self.midi_port is porta:
                    self.midi_port = None

    def parar(self):
        """Para na hora e SOLTA o arquivo (o Windows não deixa renomear um arquivo que está tocando). A placa fica aberta
        por um tempo, para a troca de arquivo ser rápida."""
        self.play_token += 1
        if self._parar is not None:
            self._parar.set()
        processo = self.ffmpeg_process
        if processo:
            try:
                processo.kill()
                processo.wait(timeout=1.0)          # só segue quando o ffmpeg soltou o arquivo de verdade
            except Exception:
                pass
            self.ffmpeg_process = None
        atual = threading.current_thread()
        for t in (self.midi_thread, self.ffmpeg_thread):
            if t is not None and t.is_alive() and t is not atual:
                t.join(timeout=2.0)
        if self._saida is not None:
            self._saida.parar()
        self.arquivo_atual = None

    # -- teste da saída (botão da janela principal)
    def testar(self, host, nome, canais, latencia_ms):
        """Três toques pela saída que está na tela de configurações (ainda não salva). Devolve a latência (em segundos)
        que o driver informa. Levanta a exceção se a saída não abrir."""
        self.parar_teste()
        indice, aviso = saida.indice_da_escolha(host, nome)
        if aviso:
            raise RuntimeError(aviso)
        s = saida.Saida(indice, int(canais or 0), int(latencia_ms or 0))
        s.definir_volume(self.volume_level)
        s.abrir()
        s.comecar()
        s.fila.escrever(saida.pcm_de_teste(), threading.Event())
        self._teste = s
        return s.latencia_s

    def parar_teste(self):
        s, self._teste = self._teste, None
        if s is not None:
            s.fechar()

    def liberar_saida(self):
        """Fecha a saída aberta (e a do teste) sem mexer no resto: é o que se faz antes de reiniciar o PortAudio. Quem chama
        garante que nada está tocando."""
        self.parar_teste()
        if self._saida is not None:
            self._saida.fechar()
            self._saida = None
        self._avisou_saida = False

    def encerrar(self):
        self.parar()
        self.liberar_saida()


class Provedor(object):
    """O que a tela de configurações pergunta ao som: sistemas, placas, canais, portas MIDI e o teste de saída."""

    def __init__(self, tocador):
        self.tocador = tocador

    def sistemas(self):
        return saida.listar_sistemas()

    def saidas(self, sistema):
        return saida.listar_saidas(sistema)

    def achar(self, sistema, nome):
        return saida.achar_saida(sistema, nome)

    def padrao(self):
        """O nome da placa do modo Automático (a saída padrão do Windows), ou None."""
        return saida.nome_da_padrao()

    def pares(self, indice):
        return saida.pares_de_canais(indice)

    def midis(self):
        return self.tocador.dispositivos_midi()

    def testar(self, valores):
        return self.tocador.testar(valores["audio_host"], valores["audio_saida"], valores["audio_canais"],
                                   valores["audio_latencia_ms"])

    def parar_teste(self):
        self.tocador.parar_teste()

    def reiniciar(self):
        """Relê as placas de som (uma ligada depois, ou outra que virou a padrão do Windows). Fecha a saída antes."""
        self.tocador.liberar_saida()
        return saida.reiniciar_portaudio()

    def impressao(self):
        return saida.impressao_dos_dispositivos()


# Os sistemas de som onde procurar, em ordem, a placa que a versão antiga do programa (pygame) tinha guardado só pelo nome
SISTEMAS_DA_MIGRACAO = ("Windows WASAPI", "Windows DirectSound", "MME")


def migrar_dispositivo_antigo(nome):
    """A v3.1 guardava só o NOME da placa (config 'device_name', do pygame). Devolve (audio_host, audio_saida): ("", "") se era a
    padrão do Windows (o Automático acompanha a padrão), a mesma placa no primeiro sistema que a tiver, ou ("", "") se não achar."""
    if not nome:
        return "", ""
    baixa = nome.strip().lower()
    padrao = saida.nome_da_padrao()
    if padrao and (padrao.lower() == baixa or padrao.lower().startswith(baixa) or baixa.startswith(padrao.lower())):
        return "", ""
    for sistema in SISTEMAS_DA_MIGRACAO:
        indice = saida.achar_saida(sistema, nome)
        if indice is not None:
            for i, n in saida.listar_saidas(sistema):
                if i == indice:
                    return sistema, n
    return "", ""
