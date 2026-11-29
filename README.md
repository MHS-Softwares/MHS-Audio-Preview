# MHS Audio Preview

Programa de segundo plano que deixa você **ouvir áudio, vídeo (só o som) e MIDI direto no
Explorador de Arquivos do Windows**, sem abrir player nenhum: você anda pelos arquivos com as
setas e, com o preview ligado, cada arquivo em que você para toca sozinho. Feito para funcionar
**100% por teclado**, pensado para quem usa leitor de telas (NVDA) e para pessoas cegas ou com
baixa visão.

## Como usar no Explorador

- **Barra de Espaço** (sozinha): liga e desliga o preview.
- **F7 e F8**: diminuem e aumentam o volume, de 5 em 5.
- **F2** (renomear): o som para e solta o arquivo na hora (o Windows não deixa renomear um arquivo
  que está tocando) e volta sozinho quando você confirma ou cancela.
- Formatos: mp3, wav, ogg, flac, m4a, opus, aac, wma, mp4, mkv, avi, webm, mov, aif, aiff, aifc e
  MIDI (mid, midi).

## Configurações na tela principal

Sistema de som (Automático, MME, DirectSound, ASIO, WASAPI, WDM-KS), placa, canais de saída do
ASIO, tamanho do buffer, porta MIDI, volume, teste da saída e atualização dos dispositivos. Tudo
vale na hora, sem botão OK. O programa percebe sozinho uma placa de som ou um teclado ligado
depois e a nova saída padrão do Windows.

O manual completo é o `Manual do MHS Audio Preview.txt`.

## Instalação

Baixe o instalador na página de
[Releases](https://github.com/MHS-Softwares/MHS-Audio-Preview/releases) e execute. Ele já leva o
FFmpeg e tudo o que o programa precisa.

### Atualização

O programa procura sozinho uma versão nova ao abrir e a cada 12 horas (dá para desligar na janela principal). Com a janela
escondida na bandeja ele só avisa por voz e por notificação; a janela de atualização baixa o instalador, confere o arquivo,
sai, instala e abre a versão nova.

### Rodando pelo código-fonte

Requer Windows, Python 3 e as dependências em `requirements.txt`:

```bash
pip install -r requirements.txt
python Audio_Preview.py
```

Para tocar áudio e vídeo pelo código-fonte, coloque o `ffmpeg.exe` na pasta do programa. Sem ele
só o MIDI toca.

## Observação sobre o FFmpeg

O instalador distribui o `ffmpeg.exe` (versão 3.4.1, build com GPL) apenas para decodificar o som
do preview. O FFmpeg é um projeto separado, com seu código em <https://ffmpeg.org>, e não faz
parte deste repositório.

## Autor

Michel Henrique da Silva, [MHS Softwares](https://github.com/MHS-Softwares).
