# -*- coding: utf-8 -*-
"""A atualização do MHS Audio Preview por dentro do programa, no mesmo esquema do MHS Style Creator: consulta a Release mais recente
no GitHub, baixa o instalador (conferindo o SHA-256) e o abre em modo silencioso depois que o programa fecha. Sem tela e sem som.

A rede só é tocada pelas funções daqui, e todas aceitam a função de abrir o endereço como parâmetro ('abrir'), para os testes
nunca usarem a internet de verdade. Nenhuma delas leva dado nenhum da pessoa: só o nome genérico do cliente."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.request

DONO_GITHUB = "MHS-Softwares"
REPO_GITHUB = "MHS-Audio-Preview"
PREFIXO_DOWNLOAD = "https://github.com/%s/" % DONO_GITHUB      # só se baixa de dentro do GitHub da MHS


class DownloadCancelado(Exception):
    pass


def versao_para_tupla(texto_versao):
    """'1.10.2' -> (1, 10, 2); pedaço que não é número (ex.: '3-beta') vale o número do começo, ou 0; zeros no fim não contam
    ('1.4.0' == '1.4'). Nunca levanta exceção."""
    partes = []
    for pedaco in str(texto_versao).split('.'):
        num = ''
        for c in pedaco:
            if c.isdigit():
                num += c
            else:
                break
        partes.append(int(num) if num else 0)
    while partes and partes[-1] == 0:          # 1.4 e 1.4.0 são a mesma versão
        partes.pop()
    return tuple(partes)


def novidades_da_release(texto):
    """O texto de cada Release pode começar com as instruções de instalação e seguir com 'Novidades desta versão:': só a lista de
    novidades interessa na janela de atualização. Sem esse título, vale o texto todo."""
    texto = (texto or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    marca = texto.lower().find("novidades desta vers")
    if marca != -1:
        texto = texto[marca:]
    return texto.strip()


def verificar_nova_versao(versao_atual, repo=REPO_GITHUB, timeout=5, abrir=None):
    """Consulta a Release mais recente. Nunca levanta exceção: devolve None se não deu para consultar (sem internet, tempo esgotado,
    resposta inesperada). Em caso de sucesso, um dict: tem (bool), versao, url_pagina, novidades e instalador (None ou dict com
    nome, url, tamanho e sha256 do .exe da Release)."""
    abrir = abrir or urllib.request.urlopen
    url_api = "https://api.github.com/repos/%s/%s/releases/latest" % (DONO_GITHUB, repo)
    try:
        req = urllib.request.Request(url_api, headers={"User-Agent": "MHS-App-UpdateCheck"})
        with abrir(req, timeout=timeout) as resp:
            dados = json.loads(resp.read().decode('utf-8'))
        versao_remota = (dados.get('tag_name', '') or '').lstrip('vV') or None
        if versao_remota is None:
            return None
        url_pagina = dados.get('html_url') or "https://github.com/%s/%s/releases/latest" % (DONO_GITHUB, repo)
        exes = [a for a in (dados.get('assets') or []) if str(a.get('name', '')).lower().endswith('.exe')]
        escolhido = next((a for a in exes if 'instalador' in str(a.get('name', '')).lower()), exes[0] if exes else None)
        instalador = None
        if escolhido:
            url_asset = escolhido.get('browser_download_url') or ''
            if url_asset.startswith(PREFIXO_DOWNLOAD):
                digest = str(escolhido.get('digest') or '')
                instalador = {
                    'nome': escolhido.get('name') or 'instalador.exe',
                    'url': url_asset,
                    'tamanho': int(escolhido.get('size') or 0),
                    'sha256': digest.split(':', 1)[1].lower() if digest.lower().startswith('sha256:') else None,
                }
        return {
            'tem': versao_para_tupla(versao_remota) > versao_para_tupla(versao_atual),
            'versao': versao_remota,
            'url_pagina': url_pagina,
            'instalador': instalador,
            'novidades': novidades_da_release(dados.get('body') or ''),
        }
    except Exception:
        return None


def pasta_downloads_do_windows():
    """A pasta Downloads como o Windows a conhece (respeita quem mudou o local dela), ou None se não conseguir perguntar."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                        ("Data4", ctypes.c_ubyte * 8)]

        fid = GUID(0x374DE290, 0x123F, 0x4565, (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
        shell32 = ctypes.windll.shell32
        shell32.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE,
                                                 ctypes.POINTER(ctypes.c_wchar_p)]
        saida = ctypes.c_wchar_p()
        if shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(saida)) != 0 or not saida.value:
            return None
        caminho = saida.value
        ctypes.windll.ole32.CoTaskMemFree(saida)
        return caminho
    except Exception:
        return None


def pasta_downloads(candidatas=None):
    """A pasta Downloads, se der para gravar nela; senão a 'Downloads' da pasta do usuário; e se nenhuma servir, a pasta temporária
    do Windows (o instalador ainda abre de lá)."""
    candidatas = candidatas if candidatas is not None else [pasta_downloads_do_windows(), os.path.join(os.path.expanduser("~"), "Downloads")]
    for pasta in candidatas:
        if not pasta:
            continue
        try:
            os.makedirs(pasta, exist_ok=True)
            teste = os.path.join(pasta, ".teste_escrita_mhs")
            with open(teste, "w") as f:
                f.write("ok")
            os.remove(teste)
            return pasta
        except Exception:
            continue
    return tempfile.gettempdir()


def nome_seguro(nome):
    """O nome do instalador sem caracteres que o Windows não aceita em nome de arquivo."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(nome)) or "instalador.exe"


def baixar_arquivo(url, destino, progresso=None, cancelar=None, sha256_esperado=None, timeout=30, bloco=64 * 1024, abrir=None):
    """Baixa para 'destino.part' e só renomeia no fim (nunca fica um arquivo pela metade com o nome certo). progresso(baixado, total
    ou 0); cancelar é um threading.Event. Confere o SHA-256 quando informado. Levanta DownloadCancelado se cancelado, ValueError se
    o arquivo veio incompleto ou não confere, e as exceções de rede normais. Só baixa de dentro do GitHub da MHS."""
    if not str(url).startswith(PREFIXO_DOWNLOAD):
        raise ValueError("Endereço de download não permitido.")
    abrir = abrir or urllib.request.urlopen
    pasta = os.path.dirname(destino)
    if pasta:
        os.makedirs(pasta, exist_ok=True)
    parcial = destino + ".part"
    sha = hashlib.sha256()
    feito = 0
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "MHS-App-Update", "Accept": "application/octet-stream"})
        with abrir(req, timeout=timeout) as resp, open(parcial, "wb") as f:
            total = int(resp.headers.get("Content-Length") or 0)
            while True:
                if cancelar is not None and cancelar.is_set():
                    raise DownloadCancelado()
                dados = resp.read(bloco)
                if not dados:
                    break
                f.write(dados)
                sha.update(dados)
                feito += len(dados)
                if progresso:
                    progresso(feito, total)
            if total and feito != total:
                raise ValueError("O download veio incompleto.")
        if sha256_esperado and sha.hexdigest().lower() != sha256_esperado.lower():
            raise ValueError("O arquivo baixado não confere com o original (SHA-256 diferente).")
    except BaseException:
        try:
            os.remove(parcial)
        except OSError:
            pass
        raise
    os.replace(parcial, destino)
    return destino


def abrir_instalador(caminho, pid=None, popen=subprocess.Popen, abrir_arquivo=None):
    """Os instaladores gerados pelo MHS Manager aceitam linha de comando: /S instala sem janela nenhuma, /RUN abre o programa em
    primeiro plano no fim e /WAITPID espera ESTE programa terminar de fechar antes de trocar os arquivos. A pasta de destino o
    instalador acha sozinho (onde o programa já está instalado). Um instalador mais antigo ignora as opções e abre a janela de
    sempre. Devolve True se o instalador foi aberto."""
    pid = os.getpid() if pid is None else pid
    try:
        popen([caminho, "/S", "/RUN", "/WAITPID=%d" % pid], close_fds=True,
              creationflags=0x08000000 | 0x00000200)       # sem janela de console | grupo de processos próprio
        return True
    except Exception:
        pass
    try:
        (abrir_arquivo or os.startfile)(caminho)
        return True
    except Exception:
        return False
