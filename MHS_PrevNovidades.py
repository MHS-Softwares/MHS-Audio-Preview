# -*- coding: utf-8 -*-
"""O texto das novidades de cada versão do MHS Audio Preview. Embutido no código (e não lido do manual) de propósito: a tela de
novidades é a PRIMEIRA coisa que a pessoa vê depois de atualizar e não pode depender de um arquivo que talvez não tenha ido junto
no instalador. A cada versão nova, acrescente uma entrada em CHANGELOG_TEXTS: curta e direta, pensada para ser OUVIDA."""

CHANGELOG_TEXTS = {
    "4.1.1": (
        "- MIDI no ritmo certo: as notas saíam até 16 milissegundos fora do lugar, de um jeito diferente a cada nota, porque o programa esperava cada uma com o relógio grosso do Windows. Agora o programa prepara o arquivo antes de tocar, mede a precisão do relógio do computador na hora e coloca cada nota no instante exato. O loop continua o mesmo relógio, sem emenda, e quando duas notas caem juntas o fim de uma sai antes do começo da outra."
    ),
    "4.1": (
        "- Atualização por dentro do programa, como no MHS Style Creator: o Audio Preview procura sozinho uma versão nova no GitHub "
        "ao abrir e a cada 12 horas (ele fica em segundo plano por dias). Se houver, e a janela estiver escondida na bandeja, ele "
        "avisa por voz e por uma notificação da bandeja e deixa a janela de atualização para quando você abri-lo; com a janela aberta, "
        "mostra na hora. A janela mostra as novidades (o foco começa nelas; leia com as setas e use Tab para chegar aos botões). Ao "
        "escolher \"Baixar e instalar\", ele baixa o instalador, confere o arquivo, sai de verdade (o X só esconde a janela), instala "
        "a versão nova sozinho, sem as telas do instalador, e abre a nova em primeiro plano.\n"
        "- Na janela principal: \"Procurar atualizações agora\", \"Novidades desta versão\" e a caixa \"Verificar atualizações ao "
        "iniciar\" que liga e desliga a busca automática."
    ),
    "4.0": (
        "- O pygame saiu do programa: o som sai pelo PortAudio, a mesma saída do MHS Style Creator, com o ffmpeg decodificando tudo.\n"
        "- Todas as configurações de som na janela principal: sistema de som, placa, canais do ASIO, buffer, porta MIDI, teste da "
        "saída e atualização dos dispositivos. Placas e teclados ligados depois de o programa abrir são percebidos sozinhos.\n"
        "- Os módulos .mod, .xm e .it deixaram de tocar."
    ),
}
