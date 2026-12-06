import wx
import wx.adv
import ctypes
import os
import time
import json
import sys
import threading
import winreg
import win32gui
import win32com.client
import pythoncom
import keyboard

import MHS_PrevAtualizar as atualizar
import MHS_PrevDialogosAtualizar as dlg_atualizar
import MHS_PrevMidia as midia
import MHS_PrevNovidades as novidades
import MHS_PrevPlayer as motor
import MHS_Speak as speech
from MHS_PrevMidia import achar_porta_certa  # noqa: F401  (a mesma função de sempre; agora mora no módulo de mídia)
from MHS_PrevPainel import PainelSom

# Extensões que o Explorador reconhece (a v4.0 toca tudo pelo ffmpeg e o MIDI pela porta MIDI; sem o pygame, os módulos
# .mod, .xm e .it deixaram de tocar: o ffmpeg que vai junto não os decodifica)
MIDI_EXTS = midia.MIDI_EXTS
FFMPEG_EXTS = midia.FFMPEG_EXTS
ALL_EXTS = midia.TODAS_EXTS

# O GPS: Força o programa a salvar/ler o config na mesma pasta do executável
DIRETORIO_APP = os.path.dirname(os.path.abspath(sys.argv[0]))
CONFIG_FILE = os.path.join(DIRETORIO_APP, "config.json")

REG_STARTUP_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
REG_APP_NAME = "MHSAudioPreview"

APP_VERSION = "4.1.1"
INTERVALO_BUSCA_MS = 12 * 60 * 60 * 1000      # o programa fica dias aberto em segundo plano: procura de novo a cada 12 horas


VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C


def modificador_pressionado():
    """True se Ctrl, Shift, Alt ou a tecla Windows estiver apertado AGORA (estado real do teclado, lido do Windows,
    nao o que a biblioteca keyboard acha). A barra de espaco so liga/desliga o preview quando apertada sozinha:
    Ctrl+Espaco, Shift+Espaco e Alt+Espaco sao do Explorador (selecionar, estender selecao...)."""
    get_state = ctypes.windll.user32.GetAsyncKeyState
    return any(get_state(vk) & 0x8000 for vk in (VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN))


class TrayIcon(wx.adv.TaskBarIcon):
    def __init__(self, frame):
        super().__init__()
        self.frame = frame
        
        bmp = wx.ArtProvider.GetBitmap(wx.ART_EXECUTABLE_FILE, wx.ART_OTHER, (16, 16))
        self.SetIcon(wx.Icon(bmp), f"MHS Audio Preview v{APP_VERSION}")
        
        self.Bind(wx.adv.EVT_TASKBAR_LEFT_DCLICK, self.on_restore)

    def CreatePopupMenu(self):
        menu = wx.Menu()
        restore_item = menu.Append(wx.ID_ANY, "Restaurar MHS Audio Preview")
        exit_item = menu.Append(wx.ID_ANY, "Sair completamente")
        
        self.Bind(wx.EVT_MENU, self.on_restore, restore_item)
        self.Bind(wx.EVT_MENU, self.on_exit, exit_item)
        return menu

    def on_restore(self, event):
        self.frame.Show()
        self.frame.Restore()
        self.frame.Raise()

    def on_exit(self, event):
        self.frame.real_exit()


class MainFrame(wx.Frame):
    def __init__(self, pasta_dados=None, tocador=None, teclado=True, bandeja=True, relogios=True):
        """pasta_dados/tocador/teclado/bandeja/relogios existem para os testes (config fora da pasta real, som de mentira, sem
        gancho global de teclado, sem ícone na bandeja, sem relógios). No uso normal: MainFrame()."""
        super().__init__(parent=None, title=f"MHS Audio Preview v{APP_VERSION}", size=(540, 720))
        self.pasta_dados = pasta_dados or DIRETORIO_APP
        self.config_path = os.path.join(self.pasta_dados, "config.json")
        self.config = self.load_config()
        self.ffmpeg = midia.achar_ffmpeg("", self.pasta_dados)
        self.player = tocador or motor.AudioPlayer(self.ffmpeg, self.ao_errar)
        self.provedor = motor.Provedor(self.player)
        self.migrar_config_antiga()
        self.is_enabled = True
        self.last_file = None
        self.previewing_session = False
        # renomeacao em andamento: enquanto durar, o preview NAO volta a tocar o arquivo (ele esta sendo renomeado);
        # ao terminar (Enter ou Esc) tudo volta ao que era: sessao ligada continua tocando, parada continua parada
        self.renomeando = False
        self.viu_edicao = False
        self.limite_renomear = 0.0
        self._shell = None  # cache do COM Shell.Application - ver check_explorer_focus
        self._teclado = teclado
        self.atualizacao_pendente = None      # versão nova achada enquanto a janela estava escondida na bandeja
        self._versao_avisada = None           # a versão nova de que a pessoa já foi avisada (não avisa de novo a cada busca)
        self._changelog_pendente = False

        self.init_ui()
        self.tray_icon = TrayIcon(self) if bandeja else None

        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_key)
        self.Bind(wx.EVT_SHOW, self.on_show)
        self.Bind(wx.EVT_ICONIZE, self.on_iconize)

        if teclado:
            keyboard.on_press_key("space", self.on_space_pressed)
            keyboard.on_press_key("f8", self.on_f8_pressed)
            keyboard.on_press_key("f7", self.on_f7_pressed)
            keyboard.on_press_key("f2", self.on_f2_pressed)

        # COM inicializado UMA VEZ pro resto da vida do programa (nesta
        # mesma thread principal, onde o timer de 300ms sempre roda) - em
        # vez de inicializar/desinicializar a cada rodada (4x por
        # segundo), o que só gerava churn desnecessário e engordava a
        # chance de um hiccup do COM.
        pythoncom.CoInitialize()

        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.check_explorer_focus, self.timer)
        self.device_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_device_timer, self.device_timer)
        self.timer_atualizacao = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_timer_atualizacao, self.timer_atualizacao)
        if relogios:
            self.timer.Start(300)
            self.device_timer.Start(3000)

    def ao_errar(self, texto):
        """Erros do motor de som (placa que não abre, ffmpeg que falta...). O programa fica em segundo plano com o Explorador na
        frente: o aviso sai pela voz do leitor de telas, sem janela que roube o foco."""
        speech.speak(texto, interrupt=False)

    def migrar_config_antiga(self):
        """A v3.1 guardava só o NOME da placa de som ('device_name', do pygame). Na primeira abertura da v4.0 vira a escolha
        de sistema de som + placa (ou o Automático, se era a padrão do Windows). O 'device_name' antigo fica no arquivo."""
        if "audio_host" in self.config:
            return
        host, nome = motor.migrar_dispositivo_antigo(self.config.get("device_name", ""))
        self.config["audio_host"], self.config["audio_saida"] = host, nome
        self.save_config()

    def init_ui(self):
        painel = wx.ScrolledWindow(self)
        painel.SetScrollRate(0, 20)
        self.scroll = painel
        vbox = wx.BoxSizer(wx.VERTICAL)

        self.chk_enable = wx.CheckBox(painel, label="Ativar MHS Audio Preview (Requer Barra de Espaço)")
        self.chk_enable.SetValue(self.is_enabled)
        self.chk_enable.Bind(wx.EVT_CHECKBOX, self.on_toggle_enable)
        vbox.Add(self.chk_enable, flag=wx.ALL, border=12)

        self.chk_startup = wx.CheckBox(painel, label="Iniciar junto com o Windows (Minimizado)")
        saved_startup = self.config.get("startup", False)
        self.chk_startup.SetValue(saved_startup)
        self.chk_startup.Bind(wx.EVT_CHECKBOX, self.on_toggle_startup)
        vbox.Add(self.chk_startup, flag=wx.LEFT | wx.RIGHT | wx.BOTTOM, border=12)

        # o som (sistema, placa, canais, buffer, MIDI, ffmpeg, testar, atualizar): as mesmas escolhas do Style Creator e do Renamer
        self.painel_som = PainelSom(painel, self.config, self.provedor, self.ffmpeg, self.on_som_mudou)
        vbox.Add(self.painel_som, flag=wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, border=12)
        self.aplicar_som(self.painel_som.Resultado())

        lbl_volume = wx.StaticText(painel, label="Volume do Preview (F7/F8 no Explorer; Setas no app):")
        vbox.Add(lbl_volume, flag=wx.LEFT | wx.RIGHT, border=12)

        saved_volume = midia.limitar_volume(self.config.get("volume", 70))
        self.slider_volume = wx.Slider(painel, value=saved_volume, minValue=0, maxValue=100,
                                       style=wx.SL_HORIZONTAL | wx.SL_LABELS, name="Volume do Preview")
        self.player.definir_volume(saved_volume)
        self.slider_volume.Bind(wx.EVT_SLIDER, self.on_slider_scroll)

        self.slider_volume.Bind(wx.EVT_KEY_DOWN, self.on_slider_key)

        vbox.Add(self.slider_volume, flag=wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, border=12)

        # atualização do programa (o mesmo esquema do MHS Style Creator)
        self.chk_atualizacoes = wx.CheckBox(painel, label="Verificar atualizações ao &iniciar")
        self.chk_atualizacoes.SetValue(bool(self.config.get("verificar_atualizacoes", True)))
        self.chk_atualizacoes.Bind(wx.EVT_CHECKBOX, self.on_toggle_atualizacoes)
        vbox.Add(self.chk_atualizacoes, flag=wx.LEFT | wx.RIGHT | wx.TOP, border=12)
        linha_atualizar = wx.WrapSizer(wx.HORIZONTAL)
        self.btn_procurar = wx.Button(painel, label="Procurar atualizações a&gora")
        self.btn_procurar.Bind(wx.EVT_BUTTON, lambda e: self.procurar_atualizacoes_agora())
        self.btn_novidades = wx.Button(painel, label="No&vidades desta versão")
        self.btn_novidades.Bind(wx.EVT_BUTTON, lambda e: self.mostrar_novidades_agora())
        linha_atualizar.Add(self.btn_procurar, 0, wx.ALL, 4)
        linha_atualizar.Add(self.btn_novidades, 0, wx.ALL, 4)
        vbox.Add(linha_atualizar, flag=wx.LEFT | wx.RIGHT, border=8)

        btn_exit = wx.Button(painel, label="Sair Completamente")
        btn_exit.Bind(wx.EVT_BUTTON, lambda e: self.real_exit())
        vbox.Add(btn_exit, flag=wx.ALL | wx.ALIGN_RIGHT, border=12)

        painel.SetSizer(vbox)
        vbox.FitInside(painel)
        self.Center()

    def load_config(self):
        padrao = {"device_name": "", "midi_device_name": "", "volume": 70, "startup": False,
                  "verificar_atualizacoes": True, "changelog_versao_mostrada": ""}
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    for chave, valor in padrao.items():
                        if chave not in data:
                            data[chave] = valor
                    if not isinstance(data["verificar_atualizacoes"], bool):
                        data["verificar_atualizacoes"] = True
                    if not isinstance(data["changelog_versao_mostrada"], str):
                        data["changelog_versao_mostrada"] = ""
                    return data
            except Exception:
                pass
        return padrao

    def save_config(self):
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(self.config, f, indent=4, ensure_ascii=False)
        except Exception as e:
            self.ao_errar(f"Não consegui salvar a configuração: {e}")

    def aplicar_som(self, v):
        """Põe no motor a escolha de saída de áudio e de porta MIDI que está na tela."""
        self.player.definir_saida(v["audio_host"], v["audio_saida"], v["audio_canais"], v["audio_latencia_ms"])
        self.player.definir_saida_midi(v["midi_device_name"])

    def on_som_mudou(self, v):
        """Mudou algo no painel de som (ou o relógio achou uma porta MIDI nova): grava, aplica, e se o preview estava tocando,
        recomeça o arquivo já na saída nova."""
        self.config.update(v)
        self.save_config()
        self.aplicar_som(v)
        if self.previewing_session and self.last_file:
            self.player.tocar(self.last_file)

    def on_device_timer(self, event):
        if self.previewing_session or self.player.arquivo_atual is not None:
            return
        self.painel_som.refrescar()

    def is_explorer_active(self):
        hwnd = win32gui.GetForegroundWindow()
        class_name = win32gui.GetClassName(hwnd)
        return class_name in ('CabinetWClass', 'ExploreWClass')

    def is_explorer_editing(self):
        if not self.is_explorer_active():
            return False
        try:
            import ctypes
            from ctypes import wintypes
            import win32process
            
            hwnd = win32gui.GetForegroundWindow()
            thread_id, _ = win32process.GetWindowThreadProcessId(hwnd)
            
            class GUITHREADINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", ctypes.c_uint),
                    ("flags", ctypes.c_uint),
                    ("hwndActive", wintypes.HWND),
                    ("hwndFocus", wintypes.HWND),
                    ("hwndCapture", wintypes.HWND),
                    ("hwndMenuOwner", wintypes.HWND),
                    ("hwndMoveSize", wintypes.HWND),
                    ("hwndCaret", wintypes.HWND),
                    ("rcCaret", wintypes.RECT)
                ]
                
            gti = GUITHREADINFO()
            gti.cbSize = ctypes.sizeof(GUITHREADINFO)
            
            if ctypes.windll.user32.GetGUIThreadInfo(thread_id, ctypes.byref(gti)):
                if gti.hwndFocus:
                    classe = win32gui.GetClassName(gti.hwndFocus)
                    if 'Edit' in classe:
                        return True
        except Exception:
            pass
        return False

    def on_space_pressed(self, event):
        if not self.is_enabled:
            return
        if modificador_pressionado():
            return          # Ctrl+Espaco (selecionar), Shift+Espaco, Alt+Espaco...: nao liga nem desliga o preview
        if self.is_explorer_active() and not self.is_explorer_editing():
            wx.CallAfter(self.toggle_preview)

    def on_f2_pressed(self, event):
        # F2 = renomear no Explorador: para o som e solta o arquivo ANTES, senao o Windows nao deixa renomear
        if modificador_pressionado():
            return
        if self.is_explorer_active() and not self.is_explorer_editing():
            wx.CallAfter(self.iniciar_renomeacao)

    def iniciar_renomeacao(self):
        """F2: solta o arquivo e fica esperando a renomeacao acabar. A SESSAO de preview nao e mexida: se estava ligada
        volta a tocar sozinha no fim (o arquivo com foco, com o nome novo se mudou); se estava parada, continua parada."""
        self.renomeando = True
        self.viu_edicao = False
        self.limite_renomear = time.time() + 3.0       # se o F2 nao abrir caixa nenhuma, desiste de esperar
        return self.liberar_arquivo()

    def liberar_arquivo(self):
        """Para o som e descarrega o arquivo (o player solta o handle). Nao encerra a sessao de preview.
        Devolve True se algo estava tocando."""
        tocando = self.player.arquivo_atual is not None
        self.last_file = None            # o nome antigo pode deixar de valer (o arquivo vai mudar de nome)
        self.player.parar()
        return tocando

    def on_f8_pressed(self, event):
        if self.is_enabled and self.is_explorer_active() and not self.is_explorer_editing():
            wx.CallAfter(self.adjust_volume, 5)

    def on_f7_pressed(self, event):
        if self.is_enabled and self.is_explorer_active() and not self.is_explorer_editing():
            wx.CallAfter(self.adjust_volume, -5)

    def on_slider_key(self, event):
        key = event.GetKeyCode()
        if key == wx.WXK_UP:
            self.adjust_volume(5)
        elif key == wx.WXK_DOWN:
            self.adjust_volume(-5)
        else:
            event.Skip()

    def adjust_volume(self, amount):
        current = self.slider_volume.GetValue()
        new_volume = max(0, min(100, current + amount))
        self.slider_volume.SetValue(new_volume)
        self.player.definir_volume(new_volume)
        self.config["volume"] = new_volume
        self.save_config()

    def toggle_preview(self):
        if not self.previewing_session:
            self.previewing_session = True
            if self.last_file:
                self.player.tocar(self.last_file)
        else:
            self.previewing_session = False
            self.player.parar()

    def on_slider_scroll(self, event):
        val = self.slider_volume.GetValue()
        self.player.definir_volume(val)
        self.config["volume"] = val
        self.save_config()

    def on_toggle_enable(self, event):
        self.is_enabled = self.chk_enable.GetValue()
        if not self.is_enabled:
            self.player.parar()
            self.last_file = None
            self.previewing_session = False

    def on_toggle_startup(self, event):
        enable = self.chk_startup.GetValue()
        self.config["startup"] = enable
        self.save_config()
        
        app_path = os.path.abspath(sys.argv[0])
        cmd = f'"{app_path}" --minimized'
        
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_STARTUP_PATH, 0, winreg.KEY_SET_VALUE | winreg.KEY_WRITE)
            if enable:
                winreg.SetValueEx(key, REG_APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, REG_APP_NAME)
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
        except Exception as e:
            wx.MessageBox(f"Não foi possível alterar o registro:\n{e}", "Erro", wx.OK | wx.ICON_ERROR)

    # ------------------------------------------------------------ atualização do programa (esquema do MHS Style Creator)
    def avisar(self, texto, titulo="Atualizações", icone=wx.ICON_INFORMATION):
        speech.speak(texto)
        wx.MessageBox(texto, titulo, wx.OK | icone, self)

    def on_show(self, event):
        if event.IsShown():
            wx.CallAfter(self.tratar_pendencias)
        event.Skip()

    def on_iconize(self, event):
        if not event.IsIconized():
            wx.CallAfter(self.tratar_pendencias)
        event.Skip()

    def iniciar_atualizacoes(self):
        """Chamado só pelo __main__ (nunca pelo __init__: os testes não podem tocar a rede). Marca as novidades como pendentes
        para a primeira vez que a janela estiver visível, e começa a procurar versão nova: agora e a cada 12 horas."""
        self._changelog_pendente = self.config.get("changelog_versao_mostrada") != APP_VERSION
        self.tratar_pendencias()
        if self.config.get("verificar_atualizacoes", True):
            self.verificar_atualizacoes_em_segundo_plano()
            self.timer_atualizacao.Start(INTERVALO_BUSCA_MS)

    def on_timer_atualizacao(self, event):
        if self.config.get("verificar_atualizacoes", True):
            self.verificar_atualizacoes_em_segundo_plano()

    def verificar_atualizacoes_em_segundo_plano(self):
        threading.Thread(target=self._verificar_silenciosa, daemon=True).start()

    def _verificar_silenciosa(self):
        info = atualizar.verificar_nova_versao(APP_VERSION)
        if info and info["tem"]:
            wx.CallAfter(self.avisar_atualizacao_disponivel, info)

    def avisar_atualizacao_disponivel(self, info):
        """Versão nova achada pela busca automática. Com a janela aberta, mostra a janela de atualização. Escondida na bandeja (o
        normal para este programa), NÃO rouba o foco do que a pessoa está fazendo: avisa por voz e por notificação da bandeja, e
        deixa a janela de atualização para quando ela abrir o programa."""
        if self._versao_avisada == info["versao"]:
            return
        self._versao_avisada = info["versao"]
        if self.IsShown() and not self.IsIconized():
            self.oferecer(info)
            return
        self.atualizacao_pendente = info
        texto = "Há uma versão nova do MHS Audio Preview, a %s. Abra o programa pela bandeja e use Procurar atualizações agora." % info["versao"]
        speech.speak(texto, interrupt=False)
        if self.tray_icon is not None:
            try:
                self.tray_icon.ShowBalloon("MHS Audio Preview", "Há uma versão nova: %s. Abra o programa pela bandeja." % info["versao"])
            except Exception:
                pass

    def tratar_pendencias(self):
        """O que ficou esperando a janela aparecer: as novidades da versão nova (uma vez) e a atualização achada em segundo plano."""
        if not self.IsShown() or self.IsIconized():
            return
        if self._changelog_pendente:
            self._changelog_pendente = False
            texto = novidades.CHANGELOG_TEXTS.get(APP_VERSION)
            if texto:
                self.mostrar_novidades(texto)
            self.config["changelog_versao_mostrada"] = APP_VERSION
            self.save_config()
        info, self.atualizacao_pendente = self.atualizacao_pendente, None
        if info:
            self.oferecer(info)

    def mostrar_novidades(self, texto):
        dlg = dlg_atualizar.ChangelogDialog(self, APP_VERSION, texto)
        speech.speak("Novidades da versão %s. O texto está no campo; leia com as setas." % APP_VERSION)
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()

    def mostrar_novidades_agora(self):
        texto = novidades.CHANGELOG_TEXTS.get(APP_VERSION)
        if texto:
            self.mostrar_novidades(texto)
        else:
            speech.speak("Nenhuma novidade cadastrada para esta versão.")

    def oferecer(self, info):
        """A janela de atualização: baixa o instalador daqui, sai de verdade e abre o instalador."""
        dlg_atualizar.oferecer_atualizacao(self, self, "MHS Audio Preview", info["versao"], APP_VERSION, info["url_pagina"],
                                           info["instalador"], info.get("novidades", ""), fechar=self.fechar_para_atualizar)

    def fechar_para_atualizar(self):
        """O X deste programa só esconde a janela: para atualizar ele precisa SAIR de verdade (o instalador espera o processo acabar)."""
        self.real_exit()
        return True

    def procurar_atualizacoes_agora(self):
        speech.speak("Procurando atualizações...")
        threading.Thread(target=self._verificar_manual, daemon=True).start()

    def _verificar_manual(self):
        info = atualizar.verificar_nova_versao(APP_VERSION)
        wx.CallAfter(self.resultado_da_busca, info)

    def resultado_da_busca(self, info):
        if info is None:
            self.avisar("Não foi possível verificar atualizações agora. Confira sua conexão com a internet.", icone=wx.ICON_WARNING)
        elif info["tem"]:
            self._versao_avisada = info["versao"]
            self.atualizacao_pendente = None
            self.oferecer(info)
        else:
            self.avisar("Você já está com a versão mais recente (%s)." % APP_VERSION)

    def on_toggle_atualizacoes(self, event):
        ligado = self.chk_atualizacoes.GetValue()
        self.config["verificar_atualizacoes"] = ligado
        self.save_config()
        if ligado:
            self.timer_atualizacao.Start(INTERVALO_BUSCA_MS)
        else:
            self.timer_atualizacao.Stop()
        speech.speak("Procurar atualizações ao iniciar: %s." % ("ligado" if ligado else "desligado"))

    def on_close(self, event):
        if event.CanVeto():
            event.Veto()
            self.Hide()
        else:
            self.real_exit()

    def on_key(self, event):
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            self.Hide()
        else:
            event.Skip()

    def real_exit(self):
        self.timer.Stop()
        self.device_timer.Stop()
        self.timer_atualizacao.Stop()
        self.player.encerrar()
        if self._teclado:
            keyboard.unhook_all()
        if self.tray_icon is not None:
            self.tray_icon.Destroy()
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass
        self.Destroy()

    def _item_focado_no_explorer(self, hwnd):
        # Devolve (caminho, extensão) do item focado na janela do
        # Explorer em primeiro plano, ou None se não der pra confirmar
        # com certeza NESTA rodada (janela ainda não apareceu na lista do
        # Shell, seleção momentaneamente vazia, hiccup do COM). None
        # NUNCA deve ser lido como "o usuário saiu do arquivo" - é só um
        # "não sei dizer agora, tento de novo em 300ms" - ver o comentário
        # em check_explorer_focus sobre o preview "descarregando sozinho".
        try:
            if self._shell is None:
                self._shell = win32com.client.Dispatch("Shell.Application")
            for window in self._shell.Windows():
                try:
                    if window.HWND != hwnd:
                        continue
                    focused_item = window.Document.FocusedItem
                except Exception:
                    continue
                if not focused_item:
                    return None
                filepath = focused_item.Path
                return filepath, os.path.splitext(filepath)[1].lower()
            return None
        except Exception:
            # O Shell.Application em cache pode ter ficado inválido (ex:
            # o explorer.exe reiniciou) - descarta e recria na próxima
            # rodada, em vez de continuar falhando pra sempre.
            self._shell = None
            return None

    def check_explorer_focus(self, event):
        if not self.is_enabled:
            return

        # IMPORTANTE: só chamamos self.player.parar() quando temos CERTEZA
        # de que o usuário saiu do arquivo (foco em outra janela que não
        # o Explorer, ou focou algo sem preview) - nunca só porque esta
        # rodada específica não conseguiu confirmar o item focado (COM
        # instável, seleção momentaneamente vazia entre navegações). Uma
        # falha transitória de detecção não pode ser tratada como "saiu
        # do arquivo" - isso era o que fazia o preview "descarregar
        # sozinho" no meio de uma pasta, mesmo com o mesmo arquivo ainda
        # selecionado.
        try:
            hwnd = win32gui.GetForegroundWindow()
            class_name = win32gui.GetClassName(hwnd)

            if class_name not in ('CabinetWClass', 'ExploreWClass'):
                if self.last_file is not None:
                    self.player.parar()
                    self.last_file = None
                return

            if self.is_explorer_editing():
                # renomeando um arquivo (F2, menu, clique lento): solta o arquivo se ainda estiver tocando
                self.renomeando = True
                self.viu_edicao = True
                if self.player.arquivo_atual is not None:
                    self.liberar_arquivo()
                return
            if self.renomeando:
                if self.viu_edicao or time.time() > self.limite_renomear:
                    self.renomeando = False       # acabou (Enter ou Esc): segue o fluxo normal e volta a tocar se a sessao estava ligada
                else:
                    return                        # F2 recem-apertado: espera a caixa de renomear aparecer (nao toca de novo antes)

            resultado = self._item_focado_no_explorer(hwnd)
            if resultado is None:
                return  # não deu pra confirmar nesta rodada - não mexe em nada

            filepath, ext = resultado
            if ext in ALL_EXTS:
                if filepath != self.last_file:
                    self.last_file = filepath
                    if self.previewing_session:
                        self.player.tocar(filepath)
            elif self.last_file is not None:
                self.player.parar()
                self.last_file = None

        except Exception:
            pass  # falha inesperada nesta rodada - não mexe em nada, tenta de novo em 300ms

if __name__ == '__main__':
    app = wx.App(False)
    checker = wx.SingleInstanceChecker("MHS_Audio_Preview_Lock")

    if checker.IsAnotherRunning():
        wx.MessageBox("O MHS Audio Preview já está rodando em segundo plano!", "Aviso", wx.OK | wx.ICON_INFORMATION)
    elif not motor.disponivel():
        wx.MessageBox("A biblioteca de som (sounddevice/PortAudio) não está disponível neste computador:\n%s" % motor.ERRO_BIBLIOTECAS,
                      "MHS Audio Preview", wx.OK | wx.ICON_ERROR)
    else:
        frame = MainFrame()
        if "--minimized" not in sys.argv:
            frame.Show()
        wx.CallAfter(frame.iniciar_atualizacoes)
        app.MainLoop()
