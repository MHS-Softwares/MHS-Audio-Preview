# -*- coding: utf-8 -*-
"""A parte da tela principal do MHS Audio Preview que configura o som: sistema de som, placa, canais (ASIO), buffer, saída MIDI,
FFmpeg, teste da saída e atualização dos dispositivos. As escolhas de áudio são as mesmas do MHS Style Creator e do MHS
Renamer Pro. Cada mudança vale na hora (não há botão OK): o painel chama 'ao_mudar(valores)' e a janela grava e aplica.

Todo rótulo é criado ANTES do campo e fica ACIMA dele: é assim que o NVDA liga o rótulo ao campo quando se anda com o Tab."""
import wx

import MHS_PrevMidia as midia
import MHS_Speak as speech


def plural(n, um, varios):
    return "%d %s" % (n, um if n == 1 else varios)


class PainelSom(wx.Panel):
    def __init__(self, parent, config, provedor, ffmpeg, ao_mudar):
        super().__init__(parent)
        self.provedor = provedor
        self.ao_mudar = ao_mudar
        self.sistemas = [""] + list(provedor.sistemas())          # "" = Automático
        self.padrao = provedor.padrao()                            # a placa que o Automático usa (a saída padrão do Windows)
        self.itens_saida, self.pares = [], []                      # [(índice no PortAudio ou None, nome)], [(canal, rótulo)]
        self.canal_guardado = 0
        self.valores_midi = [""]
        self._midi_vistas = []                                     # as portas MIDI da última leitura
        self._impressao = provedor.impressao()                     # a "impressão digital" das placas da última leitura
        self._quieto = True                                        # enquanto preenche, não avisa a janela
        sz = wx.BoxSizer(wx.VERTICAL)
        lbl_host = wx.StaticText(self, label="&Sistema de som:")
        self.cb_host = wx.Choice(self, choices=[self.RotuloAutomatico()] + self.sistemas[1:], name="Sistema de som")
        lbl_saida = wx.StaticText(self, label="&Placa de som (saída):")
        self.cb_saida = wx.Choice(self, name="Placa de som, saída")
        lbl_canais = wx.StaticText(self, label="Ca&nais de saída (só no ASIO):")
        self.cb_canais = wx.Choice(self, name="Canais de saída, só no ASIO")
        lbl_buffer = wx.StaticText(self, label="&Buffer (tamanho; no ASIO vale o do driver):")
        self.cb_buffer = wx.Choice(self, choices=[n for n, _ in midia.LATENCIAS], name="Tamanho do buffer")
        lbl_midi = wx.StaticText(self, label="Saída &MIDI (arquivos .mid):")
        self.cmb_midi = wx.ComboBox(self, style=wx.CB_READONLY, name="Saída MIDI")
        lbl_ff = wx.StaticText(self, label="&FFmpeg (decodifica o áudio e o vídeo; sem ele nada toca por dentro):")
        achou = ("Encontrado: %s" % ffmpeg) if ffmpeg else \
            "NÃO encontrado. Coloque o ffmpeg.exe na pasta do programa; sem ele só o MIDI toca por dentro."
        self.txt_ff = wx.TextCtrl(self, value=achou, style=wx.TE_READONLY, name="FFmpeg")
        self.btn_testar = wx.Button(self, wx.ID_ANY, "Testa&r a saída de áudio")
        self.btn_atualizar = wx.Button(self, wx.ID_ANY, "&Atualizar dispositivos")
        for w in (lbl_host, self.cb_host, lbl_saida, self.cb_saida, lbl_canais, self.cb_canais, lbl_buffer, self.cb_buffer,
                  lbl_midi, self.cmb_midi, lbl_ff, self.txt_ff):
            sz.Add(w, 0, wx.TOP | wx.EXPAND, 8 if isinstance(w, wx.StaticText) else 2)
        linha = wx.WrapSizer(wx.HORIZONTAL)
        linha.Add(self.btn_testar, 0, wx.ALL, 4)
        linha.Add(self.btn_atualizar, 0, wx.ALL, 4)
        sz.Add(linha, 0, wx.TOP, 6)
        self.SetSizer(sz)
        host = config.get("audio_host", "")
        self.cb_host.SetSelection(self.sistemas.index(host) if host in self.sistemas else 0)
        ms = config.get("audio_latencia_ms", midia.LATENCIA_PADRAO_MS)
        self.cb_buffer.SetSelection(next((i for i, (_, v) in enumerate(midia.LATENCIAS) if v == ms), 0))
        self.PreencherSaidas(config.get("audio_saida", ""), config.get("audio_canais", 0))
        self.PreencherMidi(config.get("midi_device_name", ""))
        self.cb_host.Bind(wx.EVT_CHOICE, self._host_mudou)
        self.cb_saida.Bind(wx.EVT_CHOICE, self._saida_mudou)
        self.cb_canais.Bind(wx.EVT_CHOICE, self._mudou)
        self.cb_buffer.Bind(wx.EVT_CHOICE, self._mudou)
        self.cmb_midi.Bind(wx.EVT_COMBOBOX, self._mudou)
        self.btn_testar.Bind(wx.EVT_BUTTON, lambda e: self.Testar())
        self.btn_atualizar.Bind(wx.EVT_BUTTON, lambda e: self.Atualizar())
        self._quieto = False

    # ------------------------------------------------------------ eventos

    def _host_mudou(self, event):
        self.PreencherSaidas("", 0)
        self._mudou()

    def _saida_mudou(self, event):
        self.PreencherCanais(0)
        self._mudou()

    def _mudou(self, event=None):
        if not self._quieto:
            self.ao_mudar(self.Resultado())

    # ------------------------------------------------------------ preenchimento

    def RotuloAutomatico(self):
        """Diz qual é a placa do modo Automático, para a pessoa saber onde o som vai sair sem abrir mais nada."""
        if self.padrao:
            return "%s (agora: %s)" % (midia.NOME_AUTOMATICO, self.padrao)
        return "%s (nenhuma saída padrão encontrada)" % midia.NOME_AUTOMATICO

    def Sistema(self):
        return self.sistemas[max(0, self.cb_host.GetSelection())]

    def PreencherSaidas(self, nome_salvo, canal_salvo=0):
        """As placas do sistema de som escolhido. Uma placa salva que não está conectada continua na lista."""
        sistema = self.Sistema()
        self.itens_saida = list(self.provedor.saidas(sistema)) if sistema else []
        rotulos = [n for _, n in self.itens_saida]
        alvo = self.provedor.achar(sistema, nome_salvo) if (sistema and nome_salvo) else None
        if sistema and nome_salvo and alvo is None:
            self.itens_saida.append((None, nome_salvo))
            rotulos.append(midia.DESCONECTADO % nome_salvo)
        if not sistema:                                            # Automático: mostra a placa que será usada, sem escolha
            self.cb_saida.SetItems(["Saída padrão do Windows: %s" % self.padrao] if self.padrao else
                                   ["Nenhuma saída padrão do Windows encontrada"])
            self.cb_saida.SetSelection(0)
            self.cb_saida.Enable(False)
            self.PreencherCanais(canal_salvo)
            return
        self.cb_saida.SetItems(rotulos)
        if rotulos:
            self.cb_saida.SetSelection(next((i for i, (ix, n) in enumerate(self.itens_saida)
                                             if (ix == alvo if alvo is not None else n == nome_salvo)), 0))
        self.cb_saida.Enable(bool(rotulos))
        self.PreencherCanais(canal_salvo)

    def PreencherCanais(self, canal_salvo):
        self.cb_canais.Clear()
        self.pares = []
        self.canal_guardado = int(canal_salvo or 0)                # vale se a placa não está conectada e não dá para listar
        sel = self.cb_saida.GetSelection()
        indice = self.itens_saida[sel][0] if self.Sistema() == "ASIO" and 0 <= sel < len(self.itens_saida) else None
        if indice is not None:
            self.pares = list(self.provedor.pares(indice))
            self.cb_canais.SetItems([r for _, r in self.pares])
            self.cb_canais.SetSelection(next((i for i, (c, _) in enumerate(self.pares) if c == int(canal_salvo or 0)), 0))
        self.cb_canais.Enable(bool(self.pares))

    def PreencherMidi(self, salvo):
        """As portas MIDI de agora; a salva que não está conectada continua na lista."""
        midi = list(self.provedor.midis())
        self._midi_vistas = midi
        certa = midia.achar_porta_certa(salvo, midi)
        rotulos, self.valores_midi = list(midi), list(midi)
        if salvo and certa is None:
            rotulos.append(midia.DESCONECTADO % salvo)
            self.valores_midi.append(salvo)
        if not rotulos:
            rotulos, self.valores_midi = [midia.RESERVA_SEM_MIDI], [""]
        self.cmb_midi.SetItems(rotulos)
        escolhida = certa or salvo
        self.cmb_midi.SetSelection(self.valores_midi.index(escolhida) if escolhida in self.valores_midi else 0)

    # ------------------------------------------------------------ atualizar e testar

    def Atualizar(self, reiniciar=True, falar=True):
        """Relê as placas de som (reiniciando o PortAudio, que só as lê uma vez) e as portas MIDI, sem perder a escolha atual.
        Devolve a frase que resume o que há agora."""
        atual = self.Resultado()
        if reiniciar:
            self.provedor.reiniciar()
            self._impressao = self.provedor.impressao()
        self._quieto = True
        try:
            self.padrao = self.provedor.padrao()
            self.cb_host.SetString(0, self.RotuloAutomatico())
            self.PreencherSaidas(atual["audio_saida"] if atual["audio_host"] else "", atual["audio_canais"])
            self.PreencherMidi(atual["midi_device_name"])
        finally:
            self._quieto = False
        portas = plural(len([v for v in self.valores_midi if v]), "porta MIDI", "portas MIDI")
        if not self.Sistema():
            quem = ("A saída padrão do Windows é %s." % self.padrao) if self.padrao else \
                "Não encontrei nenhuma saída padrão do Windows."
            frase = "Dispositivos atualizados. %s %s." % (quem, portas)
        else:
            placas = plural(len([1 for ix, _ in self.itens_saida if ix is not None]), "placa de som", "placas de som")
            frase = "Dispositivos atualizados. %s neste sistema de som e %s." % (placas, portas)
        if falar:
            speech.speak(frase)
        return frase

    def refrescar(self):
        """Chamado pelo relógio da janela, SÓ quando nada está tocando: percebe sozinho uma placa de som ligada ou desligada, outra
        placa que virou a padrão do Windows e portas MIDI novas (o teclado ligado depois do programa). Silencioso.
        Devolve True se algo mudou."""
        mudou = False
        impressao = self.provedor.impressao()
        if impressao is not None and impressao != self._impressao:
            self.Atualizar(reiniciar=True, falar=False)
            mudou = True
        if list(self.provedor.midis()) != self._midi_vistas:
            self._quieto = True
            try:
                self.PreencherMidi(self.Resultado()["midi_device_name"])
            finally:
                self._quieto = False
            mudou = True
            self._mudou()                    # a porta escolhida pode ter voltado (ou mudado de número): o motor precisa saber
        return mudou

    def Testar(self):
        """Três toques pela saída que está na tela, para ouvir se abriu e saber a latência."""
        try:
            latencia = self.provedor.testar(self.Resultado())
        except Exception as e:
            speech.speak("Não foi possível abrir esta saída de áudio. %s" % e)
            return
        sel = self.cb_saida.GetSelection()
        onde = self.padrao if not self.Sistema() else (self.itens_saida[sel][1] if 0 <= sel < len(self.itens_saida) else "")
        speech.speak("Tocando três toques%s." % ((" em %s" % onde) if onde else "") +
                     ((" O driver informa latência de %.0f milissegundos." % (latencia * 1000)) if latencia else ""))
        wx.CallLater(1400, self.provedor.parar_teste)

    def Resultado(self):
        sistema = self.Sistema()
        sel = self.cb_saida.GetSelection()
        nome = self.itens_saida[sel][1] if sistema and 0 <= sel < len(self.itens_saida) else ""
        csel = self.cb_canais.GetSelection()
        lsel = self.cb_buffer.GetSelection()
        j = self.cmb_midi.GetSelection()
        return {"audio_host": sistema if nome else "", "audio_saida": nome,
                "audio_canais": self.pares[csel][0] if self.pares and 0 <= csel < len(self.pares) else self.canal_guardado,
                "audio_latencia_ms": midia.LATENCIAS[lsel if lsel >= 0 else 0][1],
                "midi_device_name": self.valores_midi[j] if 0 <= j < len(self.valores_midi) else ""}
