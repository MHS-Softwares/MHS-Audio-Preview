# -*- coding: utf-8 -*-
"""As telas da atualização do MHS Audio Preview (as mesmas do MHS Style Creator): "Atualização disponível" (novidades num campo só de
leitura, baixar e instalar, progresso) e "Novidades da versão" (aparece uma vez por versão nova). A lógica sem tela está em
MHS_PrevAtualizar.py. Os campos têm o rótulo ACIMA e criado antes, para o NVDA lê-lo no Tab."""
import os
import threading

import wx

import MHS_PrevAtualizar as atualizar
import MHS_Speak as speech


class ChangelogDialog(wx.Dialog):
    """O que mudou nesta versão, num campo de texto só de leitura (não numa caixa de mensagem, que trunca texto longo e não deixa
    ler linha a linha com o leitor de telas). O foco já entra nele."""

    def __init__(self, parent, versao, texto):
        super().__init__(parent, title="Novidades da versão %s" % versao, size=(620, 520),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        vbox = wx.BoxSizer(wx.VERTICAL)
        vbox.Add(wx.StaticText(self, label="O que mudou na versão %s:" % versao), 0, wx.ALL, 10)
        self.txt = wx.TextCtrl(self, value=texto, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_BESTWRAP)
        self.txt.SetName("Novidades da versão %s" % versao)
        vbox.Add(self.txt, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        vbox.Add(self.CreateButtonSizer(wx.OK), 0, wx.ALIGN_CENTER | wx.TOP | wx.BOTTOM, 12)
        self.SetSizer(vbox)
        self.SetEscapeId(wx.ID_OK)
        self.txt.SetFocus()
        wx.CallAfter(self.txt.SetFocus)
        wx.CallAfter(self.txt.SetInsertionPoint, 0)


class AtualizacaoDialog(wx.Dialog):
    """"Atualização disponível": mostra as novidades da versão nova e pergunta se quer baixar. Baixa o instalador direto daqui
    (sem abrir página nenhuma), mostra o progresso, confere o SHA-256 e, ao terminar com sucesso, já segue para a instalação, sem
    perguntar de novo: self.resultado = 'instalar' e self.arquivo_baixado traz o caminho."""

    def __init__(self, parent, nome_programa, versao_nova, versao_atual, url_pagina, instalador, novidades="", baixar=None):
        super().__init__(parent, title="Atualização disponível", size=(640, 520))
        self.url_pagina = url_pagina
        self.instalador = instalador
        self.resultado = None
        self.arquivo_baixado = None
        self._baixar = baixar or atualizar.baixar_arquivo
        self._cancelar = threading.Event()
        self._baixando = False
        self._marco_falado = 0

        texto = "Uma nova versão do %s está disponível: %s (você está usando a %s)." % (nome_programa, versao_nova, versao_atual)
        if instalador and instalador.get('tamanho'):
            tamanho = ("%.1f" % (instalador['tamanho'] / 1048576.0)).replace(".", ",")
            texto += "\n\nO instalador tem %s MB e será salvo na sua pasta Downloads." % tamanho
        elif not instalador:
            texto += "\n\nNão encontrei o instalador direto nesta versão - use o botão para abrir a página de download."
        if instalador:
            texto += "\n\nDeseja baixar e instalar agora? O programa será fechado para a instalação."
        self.texto_inicial = texto

        vbox = wx.BoxSizer(wx.VERTICAL)
        vbox.Add(wx.StaticText(self, label=texto), 0, wx.ALL, 15)
        self.txt_novidades = None
        if novidades:
            vbox.Add(wx.StaticText(self, label="&Novidades da versão %s:" % versao_nova), 0, wx.LEFT | wx.RIGHT, 15)
            self.txt_novidades = wx.TextCtrl(self, value=novidades, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2,
                                             name="Novidades da versão %s" % versao_nova)
            vbox.Add(self.txt_novidades, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 15)
        self.lbl_status = wx.StaticText(self, label="")
        vbox.Add(self.lbl_status, 0, wx.LEFT | wx.RIGHT | wx.TOP, 15)
        self.gauge = wx.Gauge(self, range=100, size=(-1, 18))
        self.gauge.Hide()
        vbox.Add(self.gauge, 0, wx.EXPAND | wx.ALL, 15)
        bs = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_baixar = wx.Button(self, label="&Baixar e instalar")
        self.btn_pagina = wx.Button(self, label="Abrir &página de download")
        self.btn_cancelar = wx.Button(self, wx.ID_CANCEL, label="&Agora não")
        if instalador:
            bs.Add(self.btn_baixar, 0, wx.ALL, 5)
        else:
            self.btn_baixar.Hide()
        bs.Add(self.btn_pagina, 0, wx.ALL, 5)
        bs.Add(self.btn_cancelar, 0, wx.ALL, 5)
        vbox.Add(bs, 0, wx.ALIGN_CENTER | wx.BOTTOM, 10)
        self.SetSizer(vbox)

        (self.btn_baixar if instalador else self.btn_pagina).SetDefault()
        self.btn_baixar.Bind(wx.EVT_BUTTON, self.OnBaixar)
        self.btn_pagina.Bind(wx.EVT_BUTTON, self.OnPagina)
        self.btn_cancelar.Bind(wx.EVT_BUTTON, self.OnCancelar)
        self.Bind(wx.EVT_CLOSE, self.OnCancelar)
        fala = texto.replace("\n\n", " ")
        if self.txt_novidades:
            fala += " As novidades estão no campo a seguir; Tab vai para os botões."      # o foco começa nelas
            self.txt_novidades.SetInsertionPoint(0)
        speech.speak(fala)
        primeiro = self.txt_novidades or (self.btn_baixar if instalador else self.btn_pagina)
        primeiro.SetFocus()
        wx.CallAfter(primeiro.SetFocus)

    def OnPagina(self, event):
        import webbrowser
        webbrowser.open(self.url_pagina)
        self.EndModal(wx.ID_CANCEL)

    def OnCancelar(self, event):
        if self._baixando:
            self._cancelar.set()
            speech.speak("Cancelando o download.")
            return
        self.EndModal(wx.ID_CANCEL)

    def OnBaixar(self, event):
        if self._baixando or not self.instalador:
            return
        self._baixando = True
        self._cancelar.clear()
        self.btn_baixar.Disable()
        self.btn_pagina.Disable()
        self.btn_cancelar.SetLabel("&Cancelar download")
        self.gauge.Show()
        self.Layout()
        self.lbl_status.SetLabel("Baixando o instalador...")
        speech.speak("Baixando o instalador, aguarde.")
        threading.Thread(target=self._baixar_thread, daemon=True).start()

    def _baixar_thread(self):
        destino = os.path.join(atualizar.pasta_downloads(), atualizar.nome_seguro(self.instalador['nome']))
        ultimo = {'p': -1}

        def progresso(feito, total):
            pct = int(feito * 100 / total) if total else 0
            if pct != ultimo['p']:
                ultimo['p'] = pct
                wx.CallAfter(self._progresso, feito, total, pct)

        try:
            self._baixar(self.instalador['url'], destino, progresso, self._cancelar, self.instalador.get('sha256'))
        except atualizar.DownloadCancelado:
            wx.CallAfter(self._cancelado)
            return
        except Exception as e:
            wx.CallAfter(self._falhou, str(e))
            return
        wx.CallAfter(self._concluido, destino)

    def _progresso(self, feito, total, pct):
        if not self:
            return
        self.gauge.SetValue(min(100, pct))
        if total:
            self.lbl_status.SetLabel(("Baixando: %.1f de %.1f MB (%d%%)" % (feito / 1048576.0, total / 1048576.0, pct)).replace(".", ","))
        marco = (pct // 25) * 25
        if 0 < marco < 100 and marco > self._marco_falado:
            self._marco_falado = marco
            speech.speak("Baixando, %d por cento." % marco)

    def _voltar_ao_inicio(self):
        self._baixando = False
        self._marco_falado = 0
        self.gauge.SetValue(0)
        self.gauge.Hide()
        self.btn_baixar.Enable()
        self.btn_pagina.Enable()
        self.btn_cancelar.SetLabel("&Agora não")
        self.Layout()
        self.btn_baixar.SetFocus()

    def _cancelado(self):
        if not self:
            return
        self._voltar_ao_inicio()
        self.lbl_status.SetLabel("Download cancelado.")
        speech.speak("Download cancelado.")

    def _falhou(self, motivo):
        if not self:
            return
        self._voltar_ao_inicio()
        msg = ("Não foi possível baixar o instalador. %s" % motivo).strip()
        self.lbl_status.SetLabel(msg)
        speech.speak(msg + " Você pode tentar de novo ou abrir a página de download.")

    def _concluido(self, destino):
        if not self:
            return
        self._baixando = False
        self.arquivo_baixado = destino
        self.gauge.SetValue(100)
        # Quem escolheu "Baixar e instalar" já disse que quer instalar: não pergunta de novo.
        speech.speak("Download concluído. Fechando o programa para instalar a nova versão; ela abre sozinha quando terminar.")
        self.resultado = 'instalar'
        self.EndModal(wx.ID_OK)


def instalar_e_fechar(frame, caminho, novidades_vistas_da_versao=None, abrir_instalador=None, fechar=None):
    """Fecha o programa e só então abre o instalador. 'fechar' devolve False se o fechamento for recusado: aí não instala (por
    padrão, frame.Close(); o Audio Preview passa uma função que sai de verdade, porque o X dele só esconde a janela). O instalador
    fica salvo na pasta Downloads. 'novidades_vistas_da_versao': a versão cujas novidades a pessoa já leu na janela de atualização;
    fica marcada na configuração para a tela de novidades não repetir a mesma lista na primeira abertura."""
    try:
        if not (fechar or frame.Close)():
            speech.speak("A instalação foi cancelada. O instalador ficou salvo na sua pasta Downloads.")
            return False
    except Exception:
        return False
    if novidades_vistas_da_versao and isinstance(getattr(frame, 'config', None), dict):
        try:
            frame.config["changelog_versao_mostrada"] = novidades_vistas_da_versao
            (getattr(frame, 'save_config', None) or frame._salvar_config)()
        except Exception:
            pass
    return (abrir_instalador or atualizar.abrir_instalador)(caminho)


def oferecer_atualizacao(parent_janela, frame, nome_programa, versao_nova, versao_atual, url_pagina, instalador, novidades="",
                         baixar=None, fechar=None):
    """Mostra a janela de atualização. Devolve True se a pessoa pediu para instalar (o fechamento do programa e a abertura do
    instalador ficam agendados para depois que a janela terminar)."""
    dlg = AtualizacaoDialog(parent_janela, nome_programa, versao_nova, versao_atual, url_pagina, instalador, novidades, baixar)
    dlg.ShowModal()
    instalar = dlg.resultado == 'instalar'
    arquivo = dlg.arquivo_baixado
    dlg.Destroy()
    if instalar and arquivo:
        wx.CallAfter(instalar_e_fechar, frame, arquivo, versao_nova if novidades else None, None, fechar)
    return instalar
