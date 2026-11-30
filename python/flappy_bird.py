import json
import random
import re
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from statistics import median

import pygame
import serial

# ============================================================
# 1. CONEXAO COM O ARDUINO E LEITURA DO SENSOR
# ============================================================

PORTA = "COM6"  # Altere para a porta exibida em Ferramentas > Porta.
BAUD_RATE = 9600

# A porta aberta nao significa que o sensor ja esta enviando dados.
# O jogo so considera o Arduino ativo depois de receber uma distancia valida.
arduino = None
PORTA_SERIAL_ABERTA = False
STATUS_ARDUINO = "DESCONECTADO"
ULTIMA_LEITURA_VALIDA = 0.0
ULTIMA_ATIVIDADE_SERIAL = 0.0
TEMPO_MAXIMO_SEM_LEITURA = 2.5
INTERVALO_TENTATIVA_CONEXAO = 3.0
PROXIMA_TENTATIVA_CONEXAO = 0.0

# O Arduino deve enviar uma linha por leitura, por exemplo: 23.5\n
distancia_cm = 27.5
buffer_serial = ""
leituras_sensor = deque(maxlen=5)
ultima_mensagem_serial = ""


def conectar_arduino(aguardar_reinicializacao=False):
    """Abre a porta. O status so muda para ATIVO apos receber distancia valida."""
    global arduino, PORTA_SERIAL_ABERTA, STATUS_ARDUINO
    global PROXIMA_TENTATIVA_CONEXAO, ULTIMA_ATIVIDADE_SERIAL

    try:
        arduino = serial.Serial(
            port=PORTA,
            baudrate=BAUD_RATE,
            timeout=0,
            write_timeout=0.2
        )
        PORTA_SERIAL_ABERTA = True
        STATUS_ARDUINO = "AGUARDANDO"
        ULTIMA_ATIVIDADE_SERIAL = time.monotonic()
        PROXIMA_TENTATIVA_CONEXAO = time.monotonic() + INTERVALO_TENTATIVA_CONEXAO

        # Na primeira abertura, aguarda o Uno reiniciar. Nas reconexoes,
        # nao bloqueia o loop do jogo: os dados serao lidos assim que chegarem.
        if aguardar_reinicializacao:
            time.sleep(2)
            try:
                arduino.reset_input_buffer()
            except (serial.SerialException, OSError):
                pass

        print(f"Porta {PORTA} aberta. Aguardando dados do sensor...")
        print("Formato aceito: uma distancia em centimetros por linha, por exemplo 23.5")

    except (serial.SerialException, OSError) as erro:
        arduino = None
        PORTA_SERIAL_ABERTA = False
        STATUS_ARDUINO = "DESCONECTADO"
        PROXIMA_TENTATIVA_CONEXAO = time.monotonic() + INTERVALO_TENTATIVA_CONEXAO
        print(f"Nao foi possivel abrir {PORTA}: {erro}")
        print("Feche o Monitor Serial, confira a porta COM e tente novamente.")
        print("O jogo abrira em modo teclado: W/S ou setas para controlar.")


def interpretar_distancia(linha):
    """Aceita tanto '23.5' quanto mensagens como 'Distancia: 23.5 cm'."""
    numeros = re.findall(r"[-+]?(?:\d+[.,]?\d*|[.,]\d+)", linha)
    if not numeros:
        return None

    try:
        return float(numeros[-1].replace(",", "."))
    except ValueError:
        return None


def atualizar_sensor():
    """Consome a serial, valida as leituras e detecta dados que pararam."""
    global distancia_cm, buffer_serial, STATUS_ARDUINO
    global ULTIMA_LEITURA_VALIDA, ULTIMA_ATIVIDADE_SERIAL
    global ultima_mensagem_serial, PORTA_SERIAL_ABERTA, arduino

    agora = time.monotonic()

    if arduino is None or not PORTA_SERIAL_ABERTA or not arduino.is_open:
        STATUS_ARDUINO = "DESCONECTADO"
        if agora >= PROXIMA_TENTATIVA_CONEXAO:
            conectar_arduino(aguardar_reinicializacao=False)
        return

    try:
        quantidade = arduino.in_waiting
        if quantidade > 0:
            dados = arduino.read(quantidade)
            buffer_serial += dados.decode("utf-8", errors="ignore")
            ULTIMA_ATIVIDADE_SERIAL = agora

        # Alguns sketches terminam linhas com CR, outros com LF.
        buffer_serial = buffer_serial.replace("\r", "\n")
        if len(buffer_serial) > 500:
            buffer_serial = buffer_serial[-250:]

        while "\n" in buffer_serial:
            linha, buffer_serial = buffer_serial.split("\n", 1)
            linha = linha.strip()
            if not linha:
                continue

            ultima_mensagem_serial = linha[:80]
            valor = interpretar_distancia(linha)

            if valor is None:
                STATUS_ARDUINO = "FORMATO_INVALIDO"
                continue

            # -1, 0 ou valores acima de 60 indicam ausencia/fora da faixa
            # para este controle. Ainda assim, a comunicacao serial existe.
            if 2.0 <= valor <= 60.0:
                leituras_sensor.append(valor)
                distancia_cm = median(leituras_sensor)
                ULTIMA_LEITURA_VALIDA = agora
                STATUS_ARDUINO = "ATIVO"
            else:
                STATUS_ARDUINO = "SEM_ECO"

        # Se pararem de chegar valores validos, nao fingir que o sensor funciona.
        if STATUS_ARDUINO == "ATIVO" and agora - ULTIMA_LEITURA_VALIDA > TEMPO_MAXIMO_SEM_LEITURA:
            STATUS_ARDUINO = "SEM_DADOS"
        elif STATUS_ARDUINO == "AGUARDANDO" and agora - ULTIMA_ATIVIDADE_SERIAL > 5.0:
            STATUS_ARDUINO = "SEM_DADOS"

    except (serial.SerialException, OSError) as erro:
        print(f"A comunicacao com o Arduino foi interrompida: {erro}")
        try:
            arduino.close()
        except Exception:
            pass
        arduino = None
        PORTA_SERIAL_ABERTA = False
        STATUS_ARDUINO = "DESCONECTADO"
        PROXIMA_TENTATIVA_CONEXAO = time.monotonic() + INTERVALO_TENTATIVA_CONEXAO


def sensor_esta_ativo():
    """Retorna True somente se uma distancia valida chegou recentemente."""
    return (
        STATUS_ARDUINO == "ATIVO"
        and time.monotonic() - ULTIMA_LEITURA_VALIDA <= TEMPO_MAXIMO_SEM_LEITURA
    )


def reconectar_arduino():
    """Permite reiniciar a comunicacao serial pressionando C."""
    global arduino, PORTA_SERIAL_ABERTA, STATUS_ARDUINO
    global PROXIMA_TENTATIVA_CONEXAO, ULTIMA_LEITURA_VALIDA, buffer_serial

    if arduino is not None:
        try:
            if arduino.is_open:
                arduino.close()
        except (serial.SerialException, OSError):
            pass

    arduino = None
    PORTA_SERIAL_ABERTA = False
    STATUS_ARDUINO = "DESCONECTADO"
    ULTIMA_LEITURA_VALIDA = 0.0
    buffer_serial = ""
    PROXIMA_TENTATIVA_CONEXAO = 0.0
    conectar_arduino(aguardar_reinicializacao=False)


conectar_arduino(aguardar_reinicializacao=True)


# ============================================================
# 2. RANKING PERSISTENTE
# ============================================================

# O arquivo sera criado automaticamente na mesma pasta deste .py.
PASTA_JOGO = Path(__file__).resolve().parent
ARQUIVO_RANKING = PASTA_JOGO / "ranking_flappy.json"
LIMITE_RANKING = 10


def carregar_ranking():
    """Carrega o ranking salvo. Se o arquivo nao existir, inicia vazio."""
    if not ARQUIVO_RANKING.exists():
        return []

    try:
        with ARQUIVO_RANKING.open("r", encoding="utf-8") as arquivo:
            dados = json.load(arquivo)

        if not isinstance(dados, list):
            return []

        ranking_carregado = []
        for item in dados:
            if not isinstance(item, dict):
                continue

            nome = str(item.get("nome", "Jogador")).strip()[:16]
            try:
                pontos = int(item.get("pontuacao", 0))
            except (TypeError, ValueError):
                continue

            if nome:
                ranking_carregado.append({
                    "nome": nome,
                    "pontuacao": max(0, pontos),
                    "data": str(item.get("data", ""))
                })

        ranking_carregado.sort(
            key=lambda item: (-item["pontuacao"], item["nome"].casefold())
        )
        return ranking_carregado

    except (OSError, json.JSONDecodeError) as erro:
        print(f"Nao foi possivel ler o ranking: {erro}")
        return []


def salvar_ranking(ranking):
    """Salva o ranking em JSON para continuar disponivel em outras execucoes."""
    try:
        with ARQUIVO_RANKING.open("w", encoding="utf-8") as arquivo:
            json.dump(ranking, arquivo, ensure_ascii=False, indent=4)
    except OSError as erro:
        print(f"Nao foi possivel salvar o ranking: {erro}")


def melhor_pontuacao(nome):
    """Retorna a maior pontuacao registrada para determinado jogador."""
    nome_normalizado = nome.strip().casefold()
    for item in ranking:
        if item["nome"].casefold() == nome_normalizado:
            return item["pontuacao"]
    return 0


def registrar_pontuacao(nome, pontos):
    """Atualiza somente o recorde pessoal de cada nome e ordena o ranking."""
    nome = nome.strip()[:16] or "Jogador"
    pontos = max(0, int(pontos))
    nome_normalizado = nome.casefold()
    data_atual = datetime.now().strftime("%d/%m/%Y %H:%M")
    recorde_superado = False

    jogador_existente = None
    for item in ranking:
        if item["nome"].casefold() == nome_normalizado:
            jogador_existente = item
            break

    if jogador_existente is None:
        ranking.append({
            "nome": nome,
            "pontuacao": pontos,
            "data": data_atual
        })
        recorde_superado = True
    elif pontos > jogador_existente["pontuacao"]:
        jogador_existente["nome"] = nome
        jogador_existente["pontuacao"] = pontos
        jogador_existente["data"] = data_atual
        recorde_superado = True

    ranking.sort(
        key=lambda item: (-item["pontuacao"], item["nome"].casefold())
    )
    salvar_ranking(ranking)
    return recorde_superado


ranking = carregar_ranking()


# ============================================================
# 3. CONFIGURACOES DO PYGAME E DA TELA
# ============================================================

pygame.init()
pygame.font.init()

LARGURA = 1366
ALTURA = 768
CHAO_ALTURA = 52
ALTURA_TAMPA = 28
ALTURA_AREA_JOGO = ALTURA - CHAO_ALTURA

pygame.display.set_caption("Flappy Bird - Arduino Ultrassonico")

try:
    tela = pygame.display.set_mode((LARGURA, ALTURA), pygame.FULLSCREEN)
except pygame.error as erro:
    print(f"Nao foi possivel abrir a tela cheia: {erro}")
    print("Verifique se o monitor suporta 1366 x 768 pixels.")
    if arduino is not None and arduino.is_open:
        arduino.close()
    pygame.quit()
    raise SystemExit(1)

relogio = pygame.time.Clock()

fonte_titulo = pygame.font.SysFont("verdana", 48, bold=True)
fonte_subtitulo = pygame.font.SysFont("verdana", 21, bold=True)
fonte_menu = pygame.font.SysFont("verdana", 17, bold=True)
fonte_menu_menor = pygame.font.SysFont("verdana", 13, bold=True)
fonte_hud_titulo = pygame.font.SysFont("consolas", 16, bold=True)
fonte_hud_valor = pygame.font.SysFont("consolas", 27, bold=True)
fonte_game_over = pygame.font.SysFont("verdana", 42, bold=True)
fonte_game_over_menor = pygame.font.SysFont("verdana", 20, bold=True)
fonte_ranking = pygame.font.SysFont("verdana", 15, bold=True)
fonte_ranking_pontos = pygame.font.SysFont("verdana", 16, bold=True)
fonte_rotulo = pygame.font.SysFont("verdana", 12, bold=True)

BRANCO = (255, 255, 255)
AMARELO = (255, 215, 65)
AZUL_ESCURO = (10, 39, 78)
AZUL_BORDA = (90, 185, 235)
CINZA_CLARO = (215, 225, 238)


# ============================================================
# 4. PERSONAGENS E MAPAS SELECIONAVEIS
# ============================================================

PERSONAGENS = {
    "classico": {
        "nome": "Classico",
        "corpo": (255, 193, 40),
        "asa": (235, 132, 35),
        "bico": (255, 120, 35),
        "barriga": (255, 245, 220),
        "contorno": (45, 39, 43),
        "tipo": "passaro"
    },
    "azul": {
        "nome": "Azul",
        "corpo": (55, 165, 235),
        "asa": (25, 105, 190),
        "bico": (255, 165, 45),
        "barriga": (220, 245, 255),
        "contorno": (20, 42, 70),
        "tipo": "passaro"
    },
    "roxo": {
        "nome": "Roxo",
        "corpo": (170, 105, 225),
        "asa": (115, 55, 175),
        "bico": (255, 175, 65),
        "barriga": (245, 225, 255),
        "contorno": (50, 30, 70),
        "tipo": "passaro"
    },
    "pinguim": {
        "nome": "Pinguim",
        "corpo": (48, 58, 78),
        "asa": (28, 38, 58),
        "bico": (255, 165, 35),
        "barriga": (245, 250, 255),
        "contorno": (20, 25, 38),
        "tipo": "pinguim"
    }
}

MAPAS = {
    "dia": "Dia",
    "noite": "Noite",
    "neve": "Neve"
}

# Paleta de canos por mapa: contorno, corpo, brilho, meio, sombra,
# contorno da tampa, interior da tampa, brilho e detalhe da tampa.
CORES_CANOS = {
    "dia": (
        (12, 62, 42), (25, 155, 65), (133, 244, 88), (75, 205, 65),
        (12, 105, 53), (8, 55, 37), (30, 170, 70), (160, 250, 95),
        (80, 215, 70)
    ),
    "noite": (
        (35, 24, 75), (92, 65, 155), (178, 150, 245), (128, 95, 205),
        (55, 38, 112), (30, 20, 68), (112, 82, 180), (205, 185, 255),
        (150, 120, 220)
    ),
    "neve": (
        (40, 90, 125), (100, 190, 220), (225, 250, 255), (155, 220, 240),
        (55, 130, 175), (35, 80, 115), (125, 205, 230), (245, 255, 255),
        (175, 230, 245)
    )
}

CORES_CHAO = {
    "dia": {
        "base": (125, 73, 42), "topo": (65, 180, 60),
        "brilho": (155, 235, 75), "padrao1": (160, 95, 50),
        "padrao2": (90, 48, 32)
    },
    "noite": {
        "base": (36, 31, 62), "topo": (65, 63, 100),
        "brilho": (125, 115, 165), "padrao1": (70, 58, 95),
        "padrao2": (25, 22, 48)
    },
    "neve": {
        "base": (190, 220, 235), "topo": (235, 250, 255),
        "brilho": (255, 255, 255), "padrao1": (165, 205, 225),
        "padrao2": (210, 235, 245)
    }
}

personagem_atual = "classico"
mapa_atual = "dia"


# ============================================================
# 5. CONTROLE DO PASSARO PELO SENSOR
# ============================================================

PASSARO_X = int(LARGURA * 0.22)
PASSARO_RAIO = 15
passaro_y = ALTURA // 2

DISTANCIA_MIN = 5.0
DISTANCIA_MAX = 50.0
ALTURA_MIN = 55
ALTURA_MAX = ALTURA_AREA_JOGO - 38
FATOR_SUAVIZACAO = 0.08


def controlar_passaro():
    """Converte a distancia da mao em altura, com movimento gradual."""
    global passaro_y

    distancia = max(DISTANCIA_MIN, min(DISTANCIA_MAX, distancia_cm))

    # Controle invertido: mao perto = passaro desce; mao longe = sobe.
    proporcao = 1 - (
        (distancia - DISTANCIA_MIN) /
        (DISTANCIA_MAX - DISTANCIA_MIN)
    )

    altura_desejada = ALTURA_MIN + proporcao * (ALTURA_MAX - ALTURA_MIN)
    passaro_y += (altura_desejada - passaro_y) * FATOR_SUAVIZACAO


# ============================================================
# 6. CONFIGURACOES DOS CANOS
# ============================================================

LARGURA_CANO = 82
ESPACO_CANOS = 190
VELOCIDADE = 230.0
INTERVALO_CANOS = 1.8


def criar_cano():
    """Cria um par de canos com abertura em uma posicao aleatoria."""
    centro_minimo = 180
    centro_maximo = ALTURA_AREA_JOGO - 180
    centro = random.randint(centro_minimo, centro_maximo)

    return {
        "x": float(LARGURA),
        "centro": centro,
        "pontuado": False
    }


# ============================================================
# 7. CENARIOS: DIA, NOITE E NEVE
# ============================================================


def desenhar_nuvem(superficie, x, y, escala=1.0, cor=(248, 253, 255)):
    sombra = tuple(max(0, componente - 35) for componente in cor)

    pygame.draw.ellipse(
        superficie, sombra,
        (int(x), int(y + 10 * escala), int(90 * escala), int(25 * escala))
    )

    partes = [(15, 8, 35, 30), (35, -5, 40, 40), (60, 8, 35, 30)]
    for px, py, largura, altura in partes:
        pygame.draw.ellipse(
            superficie, cor,
            (int(x + px * escala), int(y + py * escala),
             int(largura * escala), int(altura * escala))
        )


def desenhar_fundo_dia(superficie):
    """Cenario original: ceu azul, nuvens, predios e vegetacao."""
    for y in range(ALTURA):
        proporcao = y / max(1, ALTURA - 1)
        cor = (
            int(35 + 85 * proporcao),
            int(145 + 85 * proporcao),
            int(220 + 25 * proporcao)
        )
        pygame.draw.line(superficie, cor, (0, y), (LARGURA, y))

    nuvens = [
        (int(LARGURA * 0.02), 115, 0.90),
        (int(LARGURA * 0.19), 190, 0.75),
        (int(LARGURA * 0.37), 85, 0.70),
        (int(LARGURA * 0.54), 145, 0.85),
        (int(LARGURA * 0.72), 75, 0.75),
        (int(LARGURA * 0.86), 185, 0.90),
        (int(LARGURA * 0.94), 95, 0.65)
    ]
    for x, y, escala in nuvens:
        desenhar_nuvem(superficie, x, y, escala)

    base_predios = ALTURA_AREA_JOGO - 82
    for indice, x in enumerate(range(-5, LARGURA, 58)):
        largura = 39
        altura = 65 + (indice * 37 % 100)
        topo = base_predios - altura
        pygame.draw.rect(superficie, (55, 125, 180), (x, topo, largura, altura))

        for wx in range(x + 8, x + largura - 4, 12):
            for wy in range(topo + 12, base_predios - 5, 19):
                pygame.draw.rect(superficie, (125, 190, 220), (wx, wy, 5, 8))

    for indice, x in enumerate(range(-60, LARGURA + 60, 105)):
        cor = (35 + (indice % 2) * 12, 143, 94)
        pygame.draw.ellipse(
            superficie, cor,
            (x, ALTURA_AREA_JOGO - 122, 130, 100)
        )
        pygame.draw.ellipse(
            superficie, (75, 190, 105),
            (x + 19, ALTURA_AREA_JOGO - 112, 75, 55)
        )


def desenhar_fundo_noite(superficie):
    """Cenario noturno com lua, estrelas e silhuetas de edificios."""
    for y in range(ALTURA):
        proporcao = y / max(1, ALTURA - 1)
        cor = (
            int(8 + 18 * proporcao),
            int(12 + 18 * proporcao),
            int(42 + 42 * proporcao)
        )
        pygame.draw.line(superficie, cor, (0, y), (LARGURA, y))

    gerador = random.Random(42)
    for _ in range(105):
        x = gerador.randint(0, LARGURA)
        y = gerador.randint(20, ALTURA_AREA_JOGO - 150)
        raio = gerador.choice((1, 1, 2, 2, 3))
        pygame.draw.circle(superficie, (230, 235, 255), (x, y), raio)

    # Lua e brilho suave.
    pygame.draw.circle(superficie, (90, 100, 155), (1115, 135), 66)
    pygame.draw.circle(superficie, (245, 240, 195), (1100, 125), 53)
    pygame.draw.circle(superficie, (220, 220, 190), (1082, 108), 8)
    pygame.draw.circle(superficie, (220, 220, 190), (1120, 145), 6)

    # Morros escuros ao fundo.
    pygame.draw.polygon(
        superficie, (28, 37, 78),
        [(0, 565), (190, 430), (360, 565), (560, 455),
         (780, 570), (1010, 445), (1210, 565), (1366, 475),
         (1366, ALTURA_AREA_JOGO), (0, ALTURA_AREA_JOGO)]
    )

    base = ALTURA_AREA_JOGO - 8
    gerador_predios = random.Random(17)
    for x in range(-10, LARGURA + 60, 75):
        largura = gerador_predios.randint(42, 65)
        altura = gerador_predios.randint(75, 190)
        topo = base - altura
        pygame.draw.rect(superficie, (20, 27, 58), (x, topo, largura, altura))

        for wx in range(x + 9, x + largura - 4, 17):
            for wy in range(topo + 14, base - 10, 24):
                if gerador_predios.random() > 0.35:
                    pygame.draw.rect(superficie, (245, 205, 115), (wx, wy, 6, 9))


def desenhar_pinheiro(superficie, x, base, escala=1.0):
    """Desenha uma arvore coberta de neve."""
    largura = int(48 * escala)
    altura = int(100 * escala)
    pygame.draw.rect(
        superficie, (95, 72, 55),
        (int(x - 4 * escala), int(base - 15 * escala),
         int(8 * escala), int(20 * escala))
    )
    pygame.draw.polygon(
        superficie, (35, 105, 105),
        [(int(x), int(base - altura)),
         (int(x - largura // 2), int(base - 40 * escala)),
         (int(x + largura // 2), int(base - 40 * escala))]
    )
    pygame.draw.polygon(
        superficie, (225, 245, 250),
        [(int(x), int(base - altura)),
         (int(x - largura // 2 + 8 * escala), int(base - 53 * escala)),
         (int(x - 5 * escala), int(base - 65 * escala))]
    )
    pygame.draw.polygon(
        superficie, (225, 245, 250),
        [(int(x), int(base - altura + 28 * escala)),
         (int(x + largura // 2 - 5 * escala), int(base - 40 * escala)),
         (int(x + 5 * escala), int(base - 54 * escala))]
    )


def desenhar_fundo_neve(superficie):
    """Cenario gelado com montanhas, pinheiros e neve."""
    for y in range(ALTURA):
        proporcao = y / max(1, ALTURA - 1)
        cor = (
            int(105 + 85 * proporcao),
            int(175 + 65 * proporcao),
            int(220 + 35 * proporcao)
        )
        pygame.draw.line(superficie, cor, (0, y), (LARGURA, y))

    # Nuvens frias.
    desenhar_nuvem(superficie, 80, 115, 1.0, (245, 252, 255))
    desenhar_nuvem(superficie, 470, 190, 0.75, (238, 249, 255))
    desenhar_nuvem(superficie, 930, 105, 0.9, (245, 252, 255))

    # Montanhas em camadas.
    pygame.draw.polygon(
        superficie, (160, 205, 225),
        [(0, 540), (190, 285), (390, 540), (610, 330),
         (850, 555), (1080, 295), (1366, 560),
         (1366, ALTURA_AREA_JOGO), (0, ALTURA_AREA_JOGO)]
    )
    pygame.draw.polygon(
        superficie, (240, 250, 255),
        [(190, 285), (130, 365), (175, 350), (205, 390),
         (235, 350), (270, 375)]
    )
    pygame.draw.polygon(
        superficie, (245, 253, 255),
        [(610, 330), (540, 415), (595, 400), (635, 445),
         (670, 405), (710, 440)]
    )
    pygame.draw.polygon(
        superficie, (245, 253, 255),
        [(1080, 295), (1005, 385), (1065, 370), (1095, 415),
         (1130, 365), (1170, 405)]
    )

    # Pinheiros em diferentes distancias.
    base = ALTURA_AREA_JOGO - 4
    for x, escala in [(-10, 1.0), (115, 0.75), (300, 0.9),
                      (520, 0.7), (760, 0.95), (970, 0.75),
                      (1190, 1.0), (1330, 0.8)]:
        desenhar_pinheiro(superficie, x, base, escala)


def criar_fundos():
    fundos = {}
    for chave, funcao in (
        ("dia", desenhar_fundo_dia),
        ("noite", desenhar_fundo_noite),
        ("neve", desenhar_fundo_neve)
    ):
        superficie = pygame.Surface((LARGURA, ALTURA))
        funcao(superficie)
        fundos[chave] = superficie
    return fundos


fundos = criar_fundos()

# Particulas de neve animadas; so aparecem quando o mapa Neve esta selecionado.
gerador_neve = random.Random(91)
particulas_neve = [
    {
        "x": gerador_neve.randint(0, LARGURA),
        "y": gerador_neve.randint(0, ALTURA),
        "velocidade": gerador_neve.uniform(35, 105),
        "raio": gerador_neve.choice((1, 2, 2, 3))
    }
    for _ in range(85)
]


def atualizar_neve(dt):
    for particula in particulas_neve:
        particula["y"] += particula["velocidade"] * dt
        particula["x"] += 12 * dt
        if particula["y"] > ALTURA_AREA_JOGO:
            particula["y"] = -5
            particula["x"] = random.randint(0, LARGURA)
        if particula["x"] > LARGURA:
            particula["x"] = 0


def desenhar_neve(superficie):
    for particula in particulas_neve:
        pygame.draw.circle(
            superficie,
            (245, 252, 255),
            (int(particula["x"]), int(particula["y"])),
            particula["raio"]
        )


# ============================================================
# 8. DESENHO DOS CANOS
# ============================================================


def desenhar_corpo_cano(superficie, x, y, altura):
    altura = int(altura)
    if altura <= 6:
        return

    cores = CORES_CANOS[mapa_atual]
    contorno, corpo, brilho, meio, sombra = cores[:5]

    pygame.draw.rect(
        superficie, contorno,
        (x + 8, y, LARGURA_CANO - 16, altura)
    )
    pygame.draw.rect(
        superficie, corpo,
        (x + 11, y + 3, LARGURA_CANO - 22, altura - 6)
    )
    pygame.draw.rect(
        superficie, brilho,
        (x + 14, y + 3, 11, altura - 6)
    )
    pygame.draw.rect(
        superficie, meio,
        (x + 29, y + 3, 10, altura - 6)
    )
    pygame.draw.rect(
        superficie, sombra,
        (x + LARGURA_CANO - 25, y + 3, 10, altura - 6)
    )


def desenhar_tampa_cano(superficie, x, y):
    cores = CORES_CANOS[mapa_atual]
    contorno, interior, brilho, detalhe = cores[5], cores[6], cores[7], cores[8]

    pygame.draw.rect(
        superficie, contorno,
        (x, y, LARGURA_CANO, ALTURA_TAMPA)
    )
    pygame.draw.rect(
        superficie, interior,
        (x + 3, y + 3, LARGURA_CANO - 6, ALTURA_TAMPA - 6)
    )
    pygame.draw.rect(
        superficie, brilho,
        (x + 8, y + 5, 15, ALTURA_TAMPA - 10)
    )
    pygame.draw.rect(
        superficie, detalhe,
        (x + 28, y + 5, 14, ALTURA_TAMPA - 10)
    )


def desenhar_cano_superior(superficie, x, limite):
    altura_corpo = max(0, limite - ALTURA_TAMPA)
    desenhar_corpo_cano(superficie, x, 0, altura_corpo)
    desenhar_tampa_cano(superficie, x, limite - ALTURA_TAMPA)


def desenhar_cano_inferior(superficie, x, inicio):
    desenhar_tampa_cano(superficie, x, inicio)
    y_corpo = inicio + ALTURA_TAMPA
    altura_corpo = ALTURA_AREA_JOGO - y_corpo
    desenhar_corpo_cano(superficie, x, y_corpo, altura_corpo)


# ============================================================
# 9. DESENHO DOS PERSONAGENS, CHAO E HUD
# ============================================================


def desenhar_passaro(superficie, x, y, escala=1.0, personagem=None):
    """Desenha o personagem selecionado, com asa animada."""
    chave = personagem or personagem_atual
    dados = PERSONAGENS[chave]
    cx, cy = int(x), int(y)
    fase = (pygame.time.get_ticks() // 130) % 3
    posicoes_asas = [-9, 0, 8]
    asa_y = posicoes_asas[fase]
    s = escala

    def ponto(dx, dy):
        return (int(cx + dx * s), int(cy + dy * s))

    def retangulo(dx, dy, largura, altura):
        return pygame.Rect(
            int(cx + dx * s), int(cy + dy * s),
            max(1, int(largura * s)), max(1, int(altura * s))
        )

    contorno = dados["contorno"]
    corpo = dados["corpo"]
    asa = dados["asa"]
    bico = dados["bico"]
    barriga = dados["barriga"]

    # Cauda.
    pygame.draw.polygon(
        superficie, contorno,
        [ponto(-15, 0), ponto(-29, -8), ponto(-25, 9)]
    )
    pygame.draw.polygon(
        superficie, asa,
        [ponto(-17, 0), ponto(-26, -5), ponto(-23, 6)]
    )

    # Asa animada.
    pygame.draw.polygon(
        superficie, contorno,
        [ponto(-8, 2), ponto(-16, asa_y),
         ponto(1, asa_y - 2), ponto(5, 7)]
    )
    pygame.draw.polygon(
        superficie, asa,
        [ponto(-7, 2), ponto(-14, asa_y),
         ponto(-1, asa_y), ponto(2, 6)]
    )

    # Corpo: o pinguim tem uma silhueta um pouco mais arredondada.
    if dados["tipo"] == "pinguim":
        pygame.draw.ellipse(superficie, contorno, retangulo(-20, -19, 40, 39))
        pygame.draw.ellipse(superficie, corpo, retangulo(-17, -16, 34, 33))
        pygame.draw.ellipse(superficie, barriga, retangulo(-10, -1, 23, 19))
        pygame.draw.circle(superficie, bico, ponto(-4, 20), max(2, int(4 * s)))
        pygame.draw.circle(superficie, bico, ponto(9, 20), max(2, int(4 * s)))
    else:
        pygame.draw.ellipse(superficie, contorno, retangulo(-20, -17, 40, 35))
        pygame.draw.ellipse(superficie, corpo, retangulo(-17, -14, 34, 29))
        pygame.draw.ellipse(superficie, barriga, retangulo(-8, 3, 22, 11))
        pygame.draw.rect(superficie, asa, retangulo(-10, -12, 8, 4))

    # Olho.
    pygame.draw.circle(superficie, contorno, ponto(9, -7), max(4, int(8 * s)))
    pygame.draw.circle(superficie, BRANCO, ponto(9, -7), max(3, int(6 * s)))
    pygame.draw.circle(superficie, (25, 30, 40), ponto(11, -7), max(2, int(3 * s)))

    # Bico.
    pygame.draw.polygon(
        superficie, contorno,
        [ponto(14, -1), ponto(29, 3), ponto(14, 9)]
    )
    pygame.draw.polygon(
        superficie, bico,
        [ponto(16, 0), ponto(26, 3), ponto(16, 6)]
    )


def desenhar_chao(superficie, deslocamento):
    y = ALTURA_AREA_JOGO
    cores = CORES_CHAO[mapa_atual]

    pygame.draw.rect(
        superficie, cores["base"],
        (0, y + 9, LARGURA, CHAO_ALTURA - 9)
    )
    pygame.draw.rect(
        superficie, cores["topo"],
        (0, y, LARGURA, 11)
    )
    pygame.draw.rect(
        superficie, cores["brilho"],
        (0, y, LARGURA, 4)
    )

    deslocamento = int(deslocamento % 26)
    for x in range(-26, LARGURA + 26, 26):
        xx = x - deslocamento
        pygame.draw.rect(
            superficie, cores["padrao1"],
            (xx + 3, y + 16, 14, 8)
        )
        pygame.draw.rect(
            superficie, cores["padrao2"],
            (xx + 12, y + 31, 10, 7)
        )


def desenhar_painel(superficie, x, titulo, valor, largura):
    painel = pygame.Rect(x, 18, largura, 76)
    pygame.draw.rect(superficie, AZUL_ESCURO, painel, border_radius=12)
    pygame.draw.rect(superficie, AZUL_BORDA, painel, 2, border_radius=12)

    texto_titulo = fonte_hud_titulo.render(titulo, True, (190, 225, 255))
    texto_valor = fonte_hud_valor.render(str(valor), True, AMARELO)
    superficie.blit(
        texto_titulo,
        (painel.centerx - texto_titulo.get_width() // 2, painel.y + 8)
    )
    superficie.blit(
        texto_valor,
        (painel.centerx - texto_valor.get_width() // 2, painel.y + 36)
    )


def desenhar_hud(superficie):
    largura_distancia = 190
    largura_pontos = 170
    largura_recorde = 190
    margem = 28

    valor_sensor = f"{distancia_cm:.1f} cm" if sensor_esta_ativo() else "SEM SINAL"
    desenhar_painel(
        superficie, margem, "DISTANCIA DA MAO",
        valor_sensor, largura_distancia
    )
    desenhar_painel(
        superficie, (LARGURA - largura_pontos) // 2,
        "PONTOS", pontuacao, largura_pontos
    )
    desenhar_painel(
        superficie, LARGURA - largura_recorde - margem,
        "RECORDE", recorde, largura_recorde
    )


# ============================================================
# 10. MENU PRINCIPAL E INTERFACE
# ============================================================

# O menu foi organizado em tres paineis: jogador/personagem, mapas e ranking.
PAINEL_JOGADOR = pygame.Rect(42, 142, 404, 475)
PAINEL_MAPAS = pygame.Rect(462, 142, 404, 475)
PAINEL_RANKING = pygame.Rect(882, 142, 442, 475)

RECT_NOME = pygame.Rect(68, 235, 352, 48)
RECT_PERSONAGENS = [
    ("classico", pygame.Rect(68, 326, 168, 86)),
    ("azul", pygame.Rect(252, 326, 168, 86)),
    ("roxo", pygame.Rect(68, 430, 168, 86)),
    ("pinguim", pygame.Rect(252, 430, 168, 86))
]
RECT_PERSONAGEM_ALEATORIO = pygame.Rect(68, 543, 352, 44)

RECT_MAPAS = [
    ("dia", pygame.Rect(488, 224, 352, 88)),
    ("noite", pygame.Rect(488, 329, 352, 88)),
    ("neve", pygame.Rect(488, 434, 352, 88))
]
RECT_MAPA_ALEATORIO = pygame.Rect(488, 543, 352, 44)
RECT_RANKING = pygame.Rect(906, 224, 394, 370)

RECT_SURPRESA = pygame.Rect(68, 648, 285, 58)
RECT_COMECAR = pygame.Rect(456, 642, 455, 66)
RECT_SAIR = pygame.Rect(1013, 648, 285, 58)

# Botoes da tela de fim de jogo.
RECT_REINICIAR = pygame.Rect(LARGURA // 2 - 270, 500, 245, 62)
RECT_VOLTAR_MENU = pygame.Rect(LARGURA // 2 + 25, 500, 245, 62)

COR_TEXTO = (242, 247, 255)
COR_TEXTO_SUAVE = (169, 190, 213)
COR_DESTAQUE = (255, 211, 91)
COR_AZUL = (82, 184, 225)
COR_VERDE = (81, 205, 151)
COR_PAINEL = (6, 20, 43, 224)
COR_CARTAO = (15, 38, 68)
COR_CARTAO_HOVER = (25, 57, 91)


def desenhar_texto_central(superficie, texto, fonte, cor, centro_x, y):
    imagem = fonte.render(texto, True, cor)
    superficie.blit(imagem, (centro_x - imagem.get_width() // 2, y))


def desenhar_painel_menu(superficie, retangulo, acento=(83, 171, 215)):
    """Desenha um painel translúcido com contorno discreto."""
    camada = pygame.Surface(retangulo.size, pygame.SRCALPHA)
    pygame.draw.rect(camada, COR_PAINEL, camada.get_rect(), border_radius=22)
    pygame.draw.rect(
        camada, (*acento, 105), camada.get_rect(), width=2, border_radius=22
    )
    # Pequeno detalhe colorido no topo do painel.
    pygame.draw.line(camada, (*acento, 210), (24, 3), (retangulo.width - 24, 3), 3)
    superficie.blit(camada, retangulo.topleft)


def desenhar_rotulo_secao(superficie, numero, titulo, subtitulo, x, y):
    pygame.draw.circle(superficie, (36, 100, 143), (x + 15, y + 14), 15)
    pygame.draw.circle(superficie, COR_AZUL, (x + 15, y + 14), 15, 2)
    texto_numero = fonte_rotulo.render(str(numero), True, BRANCO)
    superficie.blit(
        texto_numero,
        (x + 15 - texto_numero.get_width() // 2,
         y + 14 - texto_numero.get_height() // 2)
    )
    texto_titulo = fonte_subtitulo.render(titulo, True, COR_TEXTO)
    superficie.blit(texto_titulo, (x + 42, y - 1))
    texto_sub = fonte_menu_menor.render(subtitulo, True, COR_TEXTO_SUAVE)
    superficie.blit(texto_sub, (x + 42, y + 27))


def desenhar_botao(superficie, retangulo, texto, mouse_pos,
                   cor=(22, 70, 112), cor_borda=(100, 190, 240),
                   tamanho_fonte=17):
    hover = retangulo.collidepoint(mouse_pos)
    cor_fundo = tuple(min(255, c + 22) for c in cor) if hover else cor
    cor_linha = COR_DESTAQUE if hover else cor_borda
    deslocamento = 2 if hover else 0
    area = retangulo.move(0, -deslocamento)

    pygame.draw.rect(superficie, (3, 12, 28), retangulo.move(0, 3), border_radius=15)
    pygame.draw.rect(superficie, cor_fundo, area, border_radius=15)
    pygame.draw.rect(superficie, cor_linha, area, 2, border_radius=15)

    fonte = pygame.font.SysFont("verdana", tamanho_fonte, bold=True)
    imagem = fonte.render(texto, True, BRANCO)
    superficie.blit(
        imagem,
        (area.centerx - imagem.get_width() // 2,
         area.centery - imagem.get_height() // 2)
    )


def desenhar_cartao_personagem(superficie, chave, retangulo, mouse_pos):
    selecionado = chave == personagem_atual
    hover = retangulo.collidepoint(mouse_pos)
    fundo_cartao = COR_CARTAO_HOVER if hover else COR_CARTAO
    borda = COR_DESTAQUE if selecionado else ((83, 171, 215) if hover else (48, 83, 119))

    pygame.draw.rect(superficie, (3, 12, 27), retangulo.move(0, 3), border_radius=15)
    pygame.draw.rect(superficie, fundo_cartao, retangulo, border_radius=15)
    pygame.draw.rect(
        superficie, borda, retangulo,
        3 if selecionado else 1, border_radius=15
    )

    # Pequeno fundo circular para destacar o personagem.
    centro_avatar = (retangulo.x + 43, retangulo.centery)
    pygame.draw.circle(superficie, (28, 61, 91), centro_avatar, 31)
    desenhar_passaro(
        superficie, centro_avatar[0], centro_avatar[1],
        escala=0.92, personagem=chave
    )

    texto = fonte_menu.render(PERSONAGENS[chave]["nome"], True, COR_TEXTO)
    superficie.blit(texto, (retangulo.x + 82, retangulo.y + 27))

    if selecionado:
        pygame.draw.circle(superficie, COR_VERDE, (retangulo.right - 17, retangulo.y + 17), 7)
        pygame.draw.circle(superficie, (8, 35, 37), (retangulo.right - 17, retangulo.y + 17), 7, 2)
        marca = fonte_rotulo.render("ESCOLHIDO", True, COR_DESTAQUE)
        superficie.blit(marca, (retangulo.x + 82, retangulo.y + 51))
    else:
        dica = fonte_rotulo.render("SELECIONAR", True, COR_TEXTO_SUAVE)
        superficie.blit(dica, (retangulo.x + 82, retangulo.y + 51))


def desenhar_previa_mapa(superficie, chave, retangulo):
    area = pygame.Rect(retangulo.x + 10, retangulo.y + 10, 116, 68)
    if chave == "dia":
        superficie.fill((80, 175, 230), area)
        pygame.draw.circle(superficie, (255, 226, 115), (area.right - 23, area.y + 20), 13)
        pygame.draw.ellipse(superficie, (235, 250, 255), (area.x + 12, area.y + 16, 40, 15))
        pygame.draw.rect(superficie, (45, 143, 91), (area.x, area.bottom - 16, area.width, 16))
        pygame.draw.rect(superficie, (92, 190, 105), (area.x, area.bottom - 16, area.width, 4))
    elif chave == "noite":
        superficie.fill((17, 25, 72), area)
        pygame.draw.circle(superficie, (246, 239, 190), (area.right - 25, area.y + 21), 14)
        pygame.draw.circle(superficie, (17, 25, 72), (area.right - 31, area.y + 16), 13)
        for i in range(13):
            sx = area.x + 9 + (i * 19) % (area.width - 16)
            sy = area.y + 7 + (i * 13) % 39
            pygame.draw.circle(superficie, (240, 242, 255), (sx, sy), 1 if i % 3 else 2)
        pygame.draw.rect(superficie, (55, 64, 112), (area.x, area.bottom - 14, area.width, 14))
    else:
        superficie.fill((143, 203, 233), area)
        pygame.draw.circle(superficie, (250, 253, 255), (area.right - 24, area.y + 17), 10)
        pygame.draw.polygon(
            superficie, (235, 247, 255),
            [(area.x - 3, area.bottom), (area.x + 31, area.y + 11),
             (area.x + 58, area.bottom), (area.x + 83, area.y + 17),
             (area.right + 4, area.bottom)]
        )
        pygame.draw.polygon(
            superficie, (185, 220, 239),
            [(area.x + 31, area.y + 11), (area.x + 39, area.y + 37),
             (area.x + 49, area.y + 37)]
        )
        pygame.draw.rect(superficie, (225, 244, 253), (area.x, area.bottom - 10, area.width, 10))

    pygame.draw.rect(superficie, (205, 229, 246), area, 1, border_radius=8)


def desenhar_cartao_mapa(superficie, chave, retangulo, mouse_pos):
    selecionado = chave == mapa_atual
    hover = retangulo.collidepoint(mouse_pos)
    fundo_cartao = COR_CARTAO_HOVER if hover else COR_CARTAO
    borda = COR_DESTAQUE if selecionado else ((83, 171, 215) if hover else (48, 83, 119))

    pygame.draw.rect(superficie, (3, 12, 27), retangulo.move(0, 3), border_radius=15)
    pygame.draw.rect(superficie, fundo_cartao, retangulo, border_radius=15)
    pygame.draw.rect(superficie, borda, retangulo, 3 if selecionado else 1, border_radius=15)
    desenhar_previa_mapa(superficie, chave, retangulo)

    # Descricoes em duas linhas para nunca ultrapassarem o cartao.
    textos = {
        "dia": ("DIA", ("Ceu aberto e", "paisagem verde")),
        "noite": ("NOITE", ("Lua, estrelas e", "cidade iluminada")),
        "neve": ("NEVE", ("Montanhas e", "flocos de neve"))
    }
    titulo, descricao_linhas = textos[chave]
    imagem_titulo = fonte_menu.render(titulo, True, COR_TEXTO)
    superficie.blit(imagem_titulo, (retangulo.x + 143, retangulo.y + 14))

    # Recorta a area de texto como protecao adicional em telas menores.
    area_texto = pygame.Rect(
        retangulo.x + 143, retangulo.y + 42,
        retangulo.width - 153, 39
    )
    recorte_anterior = superficie.get_clip()
    superficie.set_clip(area_texto)
    for indice, linha in enumerate(descricao_linhas):
        imagem_linha = fonte_menu_menor.render(linha, True, COR_TEXTO_SUAVE)
        superficie.blit(imagem_linha, (area_texto.x, area_texto.y + indice * 15))
    superficie.set_clip(recorte_anterior)

    if selecionado:
        pygame.draw.circle(superficie, COR_VERDE, (retangulo.right - 19, retangulo.centery), 7)
        pygame.draw.circle(superficie, (8, 35, 37), (retangulo.right - 19, retangulo.centery), 7, 2)


def desenhar_ranking_menu(superficie):
    # Tabela interna do ranking.
    cabecalho = fonte_menu_menor.render("JOGADOR", True, COR_TEXTO_SUAVE)
    cabecalho_pontos = fonte_menu_menor.render("PONTOS", True, COR_TEXTO_SUAVE)
    superficie.blit(cabecalho, (RECT_RANKING.x + 18, RECT_RANKING.y + 13))
    superficie.blit(
        cabecalho_pontos,
        (RECT_RANKING.right - cabecalho_pontos.get_width() - 18, RECT_RANKING.y + 13)
    )
    pygame.draw.line(
        superficie, (61, 94, 130),
        (RECT_RANKING.x + 16, RECT_RANKING.y + 39),
        (RECT_RANKING.right - 16, RECT_RANKING.y + 39), 1
    )

    if not ranking:
        desenhar_texto_central(
            superficie, "Ainda sem pontuacoes", fonte_menu, COR_TEXTO,
            RECT_RANKING.centerx, RECT_RANKING.y + 143
        )
        desenhar_texto_central(
            superficie, "Jogue uma partida para entrar no ranking!",
            fonte_menu_menor, COR_TEXTO_SUAVE,
            RECT_RANKING.centerx, RECT_RANKING.y + 174
        )
    else:
        for indice, item in enumerate(ranking[:7]):
            y = RECT_RANKING.y + 51 + indice * 38
            linha = pygame.Rect(RECT_RANKING.x + 10, y, RECT_RANKING.width - 20, 32)
            cor_fundo = (24, 47, 76) if indice % 2 == 0 else (13, 34, 61)
            pygame.draw.rect(superficie, cor_fundo, linha, border_radius=9)

            if indice == 0:
                cor_posicao = (255, 211, 91)
            elif indice == 1:
                cor_posicao = (205, 220, 235)
            elif indice == 2:
                cor_posicao = (220, 157, 111)
            else:
                cor_posicao = COR_TEXTO_SUAVE

            posicao = fonte_menu.render(f"{indice + 1:02d}", True, cor_posicao)
            nome = fonte_ranking.render(item["nome"][:16], True, COR_TEXTO)
            pontos = fonte_ranking_pontos.render(str(item["pontuacao"]), True, COR_DESTAQUE)
            superficie.blit(posicao, (linha.x + 10, linha.centery - posicao.get_height() // 2))
            superficie.blit(nome, (linha.x + 51, linha.centery - nome.get_height() // 2))
            superficie.blit(
                pontos,
                (linha.right - pontos.get_width() - 13,
                 linha.centery - pontos.get_height() // 2)
            )

    # Recorde pessoal do nome digitado.
    melhor = melhor_pontuacao(nome_jogador) if nome_jogador.strip() else 0
    caixa_melhor = pygame.Rect(RECT_RANKING.x + 10, RECT_RANKING.bottom - 48,
                               RECT_RANKING.width - 20, 38)
    pygame.draw.rect(superficie, (29, 66, 86), caixa_melhor, border_radius=10)
    rotulo = fonte_menu_menor.render("SEU MELHOR", True, (164, 219, 221))
    valor = fonte_ranking_pontos.render(str(melhor), True, COR_DESTAQUE)
    superficie.blit(rotulo, (caixa_melhor.x + 13, caixa_melhor.centery - rotulo.get_height() // 2))
    superficie.blit(valor, (caixa_melhor.right - valor.get_width() - 14,
                            caixa_melhor.centery - valor.get_height() // 2))


def desenhar_status_arduino(superficie):
    """Exibe o estado real da leitura, nao apenas a porta COM aberta."""
    estados = {
        "ATIVO": (f"SENSOR ATIVO  |  {distancia_cm:.1f} cm", (36, 120, 91), COR_VERDE),
        "AGUARDANDO": ("PORTA ABERTA  |  AGUARDANDO SENSOR", (92, 78, 38), COR_DESTAQUE),
        "SEM_DADOS": ("SEM DADOS  |  USE O TECLADO", (112, 78, 36), COR_DESTAQUE),
        "SEM_ECO": ("SEM ECO DO SENSOR  |  USE O TECLADO", (112, 78, 36), COR_DESTAQUE),
        "FORMATO_INVALIDO": ("DADOS RECEBIDOS  |  FORMATO INVALIDO", (112, 78, 36), COR_DESTAQUE),
        "DESCONECTADO": ("ARDUINO DESCONECTADO  |  TECLADO", (112, 55, 58), (235, 135, 140)),
    }
    texto, cor, borda = estados.get(STATUS_ARDUINO, estados["DESCONECTADO"])
    caixa = pygame.Rect(LARGURA - 385, 42, 340, 37)
    pygame.draw.rect(superficie, cor, caixa, border_radius=18)
    pygame.draw.rect(superficie, borda, caixa, 1, border_radius=18)
    pygame.draw.circle(superficie, borda, (caixa.x + 16, caixa.centery), 5)

    imagem = fonte_menu_menor.render(texto, True, BRANCO)
    limite = caixa.width - 43
    if imagem.get_width() > limite:
        # Encurta a mensagem sem deixar o texto vazar do indicador.
        texto_curto = texto
        while texto_curto and fonte_menu_menor.size(texto_curto + "...")[0] > limite:
            texto_curto = texto_curto[:-1]
        imagem = fonte_menu_menor.render(texto_curto + "...", True, BRANCO)
    superficie.blit(imagem, (caixa.x + 29, caixa.centery - imagem.get_height() // 2))


def desenhar_menu(superficie, nome_jogador, campo_nome_focado, aviso_menu):
    # O mapa selecionado vira o fundo do menu, escurecido para destacar os paineis.
    superficie.blit(fundos[mapa_atual], (0, 0))
    camada = pygame.Surface((LARGURA, ALTURA), pygame.SRCALPHA)
    camada.fill((3, 12, 29, 184))
    superficie.blit(camada, (0, 0))

    # Pontos luminosos discretos no topo e nas laterais.
    tempo = pygame.time.get_ticks() / 1000.0
    for i in range(22):
        x = (i * 67 + 23) % LARGURA
        y = 15 + (i * 31) % 110
        brilho = 90 + int(45 * (0.5 + 0.5 * pygame.math.Vector2(1, 0).rotate(i * 31 + tempo * 20).x))
        pygame.draw.circle(superficie, (brilho, brilho + 15, min(255, brilho + 35)), (x, y), 1)

    # Cabecalho.
    desenhar_passaro(superficie, 355, 73, escala=0.82, personagem="classico")
    titulo = fonte_titulo.render("FLAPPY BIRD", True, COR_TEXTO)
    sombra = fonte_titulo.render("FLAPPY BIRD", True, (3, 10, 23))
    centro_titulo = 683
    superficie.blit(sombra, (centro_titulo - titulo.get_width() // 2 + 3, 22 + 3))
    superficie.blit(titulo, (centro_titulo - titulo.get_width() // 2, 22))
    desenhar_texto_central(
        superficie, "DESAFIO DO SENSOR ULTRASSONICO", fonte_menu_menor,
        (171, 205, 229), centro_titulo, 79
    )
    desenhar_status_arduino(superficie)

    # Paineis principais.
    desenhar_painel_menu(superficie, PAINEL_JOGADOR, (73, 171, 218))
    desenhar_painel_menu(superficie, PAINEL_MAPAS, (116, 159, 230))
    desenhar_painel_menu(superficie, PAINEL_RANKING, (227, 183, 95))

    # Painel 1: nome e personagens.
    desenhar_rotulo_secao(
        superficie, "1", "JOGADOR", "Digite seu nome e escolha um personagem",
        PAINEL_JOGADOR.x + 24, PAINEL_JOGADOR.y + 22
    )
    etiqueta_nome = fonte_rotulo.render("NOME DO JOGADOR", True, (178, 207, 229))
    superficie.blit(etiqueta_nome, (RECT_NOME.x + 2, RECT_NOME.y - 20))

    borda_nome = COR_DESTAQUE if campo_nome_focado else (74, 125, 163)
    pygame.draw.rect(superficie, (8, 25, 48), RECT_NOME, border_radius=12)
    pygame.draw.rect(superficie, borda_nome, RECT_NOME, 2, border_radius=12)
    if campo_nome_focado:
        pygame.draw.circle(superficie, COR_VERDE, (RECT_NOME.right - 17, RECT_NOME.centery), 5)

    texto_nome = nome_jogador if nome_jogador else "Clique aqui para digitar..."
    cor_nome = COR_TEXTO if nome_jogador else (128, 153, 176)
    imagem_nome = fonte_menu.render(texto_nome, True, cor_nome)
    superficie.blit(
        imagem_nome,
        (RECT_NOME.x + 15, RECT_NOME.centery - imagem_nome.get_height() // 2)
    )

    legenda_personagem = fonte_rotulo.render("PERSONAGENS DISPONIVEIS", True, (178, 207, 229))
    superficie.blit(legenda_personagem, (68, 302))
    mouse_pos = pygame.mouse.get_pos()
    for chave, retangulo in RECT_PERSONAGENS:
        desenhar_cartao_personagem(superficie, chave, retangulo, mouse_pos)
    desenhar_botao(
        superficie, RECT_PERSONAGEM_ALEATORIO, "PERSONAGEM ALEATORIO", mouse_pos,
        cor=(64, 49, 105), cor_borda=(160, 132, 222), tamanho_fonte=14
    )

    # Painel 2: selecao dos cenarios.
    desenhar_rotulo_secao(
        superficie, "2", "CENARIO", "Escolha onde sua partida vai acontecer",
        PAINEL_MAPAS.x + 24, PAINEL_MAPAS.y + 22
    )
    for chave, retangulo in RECT_MAPAS:
        desenhar_cartao_mapa(superficie, chave, retangulo, mouse_pos)
    desenhar_botao(
        superficie, RECT_MAPA_ALEATORIO, "MAPA ALEATORIO", mouse_pos,
        cor=(64, 49, 105), cor_borda=(160, 132, 222), tamanho_fonte=14
    )

    # Painel 3: ranking persistente.
    desenhar_rotulo_secao(
        superficie, "3", "RANKING", "Os melhores resultados ficam salvos",
        PAINEL_RANKING.x + 24, PAINEL_RANKING.y + 22
    )
    desenhar_ranking_menu(superficie)

    # Rodape com acoes principais.
    desenhar_botao(
        superficie, RECT_SURPRESA, "TUDO ALEATORIO", mouse_pos,
        cor=(76, 54, 112), cor_borda=(176, 145, 225), tamanho_fonte=15
    )
    desenhar_botao(
        superficie, RECT_COMECAR, "JOGAR AGORA", mouse_pos,
        cor=(25, 116, 79), cor_borda=(111, 231, 164), tamanho_fonte=22
    )
    desenhar_botao(
        superficie, RECT_SAIR, "SAIR  |  ESC", mouse_pos,
        cor=(104, 48, 57), cor_borda=(220, 126, 132), tamanho_fonte=15
    )

    if aviso_menu:
        aviso = fonte_menu_menor.render(aviso_menu, True, (255, 155, 142))
        superficie.blit(aviso, (RECT_NOME.x + 2, RECT_NOME.bottom + 5))

    if sensor_esta_ativo():
        texto_ajuda = f"Sensor ativo: {distancia_cm:.1f} cm. Aproxime ou afaste a mao para controlar o personagem."
    else:
        texto_ajuda = "Sensor sem leitura: use W / S ou as setas. Pressione F5 para reconectar o Arduino."
    dica = fonte_menu_menor.render(texto_ajuda, True, (198, 215, 231))
    superficie.blit(dica, (LARGURA // 2 - dica.get_width() // 2, 728))


# ============================================================
# 11. TELA DE FIM DE JOGO
# ============================================================


def desenhar_game_over(superficie, nome_jogador, recorde_superado):
    camada = pygame.Surface((LARGURA, ALTURA), pygame.SRCALPHA)
    camada.fill((5, 15, 35, 190))
    superficie.blit(camada, (0, 0))

    largura_painel = 650
    altura_painel = 470
    painel = pygame.Rect(
        (LARGURA - largura_painel) // 2,
        (ALTURA - altura_painel) // 2,
        largura_painel,
        altura_painel
    )

    pygame.draw.rect(superficie, AZUL_ESCURO, painel, border_radius=22)
    pygame.draw.rect(superficie, AMARELO, painel, 3, border_radius=22)

    titulo = fonte_game_over.render("FIM DE JOGO", True, (255, 105, 75))
    superficie.blit(titulo, (painel.centerx - titulo.get_width() // 2, painel.y + 30))

    nome = fonte_game_over_menor.render(f"JOGADOR: {nome_jogador}", True, BRANCO)
    pontos = fonte_game_over_menor.render(f"PONTUACAO: {pontuacao}", True, BRANCO)
    recorde_texto = fonte_game_over_menor.render(
        f"SEU RECORDE: {melhor_pontuacao(nome_jogador)}", True, AMARELO
    )
    superficie.blit(nome, (painel.centerx - nome.get_width() // 2, painel.y + 115))
    superficie.blit(pontos, (painel.centerx - pontos.get_width() // 2, painel.y + 165))
    superficie.blit(
        recorde_texto,
        (painel.centerx - recorde_texto.get_width() // 2, painel.y + 215)
    )

    if recorde_superado:
        mensagem = "NOVO RECORDE PESSOAL REGISTRADO!"
        cor_mensagem = (140, 245, 160)
    else:
        mensagem = "Continue tentando para superar seu recorde!"
        cor_mensagem = (210, 225, 245)
    imagem_mensagem = fonte_menu.render(mensagem, True, cor_mensagem)
    superficie.blit(
        imagem_mensagem,
        (painel.centerx - imagem_mensagem.get_width() // 2, painel.y + 275)
    )

    mouse_pos = pygame.mouse.get_pos()
    desenhar_botao(
        superficie, RECT_REINICIAR, "JOGAR NOVAMENTE", mouse_pos,
        cor=(25, 115, 75), cor_borda=(130, 235, 155), tamanho_fonte=17
    )
    desenhar_botao(
        superficie, RECT_VOLTAR_MENU, "VOLTAR AO MENU", mouse_pos,
        cor=(22, 70, 112), cor_borda=(100, 190, 240), tamanho_fonte=17
    )

    dica = fonte_menu_menor.render(
        "Atalhos: ESPACO = jogar novamente | M = menu | ESC = sair",
        True, (205, 220, 235)
    )
    superficie.blit(dica, (painel.centerx - dica.get_width() // 2, painel.bottom - 42))


# ============================================================
# 12. VARIAVEIS E FUNCOES DA PARTIDA
# ============================================================

pontuacao = 0
recorde = 0
canos = []
tempo_cano = 0.0
deslocamento_chao = 0.0
estado = "menu"  # Estados possiveis: menu, jogo e fim.
nome_jogador = ""
campo_nome_focado = True
aviso_menu = ""
recorde_superado = False


def iniciar_partida():
    """Prepara uma nova partida sem apagar o ranking salvo."""
    global pontuacao, recorde, canos, tempo_cano
    global passaro_y, deslocamento_chao, estado, aviso_menu
    global recorde_superado

    if not nome_jogador.strip():
        aviso_menu = "Digite seu nome antes de comecar."
        return

    pontuacao = 0
    recorde = melhor_pontuacao(nome_jogador)
    canos = []
    tempo_cano = 0.0
    passaro_y = ALTURA // 2
    deslocamento_chao = 0.0
    recorde_superado = False
    aviso_menu = ""
    estado = "jogo"


def encerrar_partida():
    """Finaliza a partida e registra o melhor resultado do jogador."""
    global estado, recorde, recorde_superado

    if estado != "jogo":
        return

    recorde = max(recorde, pontuacao)
    recorde_superado = registrar_pontuacao(nome_jogador, pontuacao)
    estado = "fim"


def voltar_ao_menu():
    global estado, campo_nome_focado, aviso_menu
    estado = "menu"
    campo_nome_focado = True
    aviso_menu = ""


# ============================================================
# 13. TRATAMENTO DOS CLIQUES NO MENU
# ============================================================


def tratar_clique_menu(posicao):
    global personagem_atual, mapa_atual, campo_nome_focado
    global estado, jogando, aviso_menu

    if RECT_NOME.collidepoint(posicao):
        campo_nome_focado = True
        aviso_menu = ""
        return

    campo_nome_focado = False

    for chave, retangulo in RECT_PERSONAGENS:
        if retangulo.collidepoint(posicao):
            personagem_atual = chave
            return

    if RECT_PERSONAGEM_ALEATORIO.collidepoint(posicao):
        personagem_atual = random.choice(list(PERSONAGENS.keys()))
        return

    for chave, retangulo in RECT_MAPAS:
        if retangulo.collidepoint(posicao):
            mapa_atual = chave
            return

    if RECT_MAPA_ALEATORIO.collidepoint(posicao):
        mapa_atual = random.choice(list(MAPAS.keys()))
        return

    if RECT_SURPRESA.collidepoint(posicao):
        personagem_atual = random.choice(list(PERSONAGENS.keys()))
        mapa_atual = random.choice(list(MAPAS.keys()))
        return

    if RECT_COMECAR.collidepoint(posicao):
        iniciar_partida()
        return

    if RECT_SAIR.collidepoint(posicao):
        jogando = False


# ============================================================
# 14. LOOP PRINCIPAL
# ============================================================

jogando = True

try:
    while jogando:
        # Limita a 60 FPS e evita saltos grandes se houver uma travada.
        dt = min(relogio.tick(60) / 1000.0, 0.05)

        # Mantem o sensor atualizado em todas as telas.
        atualizar_sensor()

        # ----------------------------
        # Eventos do teclado e mouse
        # ----------------------------
        for evento in pygame.event.get():
            if evento.type == pygame.QUIT:
                jogando = False

            elif evento.type == pygame.KEYDOWN:
                if evento.key == pygame.K_ESCAPE:
                    jogando = False

                elif evento.key == pygame.K_F5:
                    reconectar_arduino()
                    if estado == "menu":
                        aviso_menu = "Tentando reconectar ao Arduino..."

                elif estado == "menu":
                    if campo_nome_focado:
                        if evento.key == pygame.K_BACKSPACE:
                            nome_jogador = nome_jogador[:-1]
                            aviso_menu = ""
                        elif evento.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                            iniciar_partida()
                        elif evento.unicode and evento.unicode.isprintable():
                            if len(nome_jogador) < 16:
                                nome_jogador += evento.unicode
                                aviso_menu = ""

                elif estado == "fim":
                    if evento.key in (pygame.K_SPACE, pygame.K_r):
                        iniciar_partida()
                    elif evento.key in (pygame.K_m, pygame.K_RETURN):
                        voltar_ao_menu()

                elif estado == "jogo":
                    if evento.key == pygame.K_m:
                        # Permite abandonar a partida e voltar ao menu.
                        voltar_ao_menu()

            elif evento.type == pygame.MOUSEBUTTONDOWN and evento.button == 1:
                posicao = evento.pos

                if estado == "menu":
                    tratar_clique_menu(posicao)

                elif estado == "fim":
                    if RECT_REINICIAR.collidepoint(posicao):
                        iniciar_partida()
                    elif RECT_VOLTAR_MENU.collidepoint(posicao):
                        voltar_ao_menu()

        if not jogando:
            break

        # ----------------------------
        # Atualizacao da partida
        # ----------------------------
        if estado == "jogo":
            if sensor_esta_ativo():
                controlar_passaro()
            else:
                teclas = pygame.key.get_pressed()
                velocidade_teclado = 330 * dt
                if teclas[pygame.K_UP] or teclas[pygame.K_w]:
                    passaro_y -= velocidade_teclado
                if teclas[pygame.K_DOWN] or teclas[pygame.K_s]:
                    passaro_y += velocidade_teclado
                passaro_y = max(ALTURA_MIN, min(ALTURA_MAX, passaro_y))

            if mapa_atual == "neve":
                atualizar_neve(dt)

            tempo_cano += dt
            if tempo_cano >= INTERVALO_CANOS:
                canos.append(criar_cano())
                tempo_cano = 0.0

            # Move os canos para a esquerda.
            for cano in canos:
                cano["x"] -= VELOCIDADE * dt

            # Remove canos que sairam da tela.
            canos = [cano for cano in canos if cano["x"] > -LARGURA_CANO]
            deslocamento_chao += VELOCIDADE * dt

            # Area de colisao um pouco menor que o desenho do passaro.
            passaro_rect = pygame.Rect(
                PASSARO_X - 16,
                int(passaro_y) - 13,
                34,
                27
            )

            # Colisao com teto e chao.
            if (
                passaro_rect.top <= 0
                or passaro_rect.bottom >= ALTURA_AREA_JOGO
            ):
                encerrar_partida()

            # Colisao com canos e pontuacao.
            if estado == "jogo":
                for cano in canos:
                    x = int(cano["x"])
                    limite_superior = cano["centro"] - ESPACO_CANOS // 2
                    inicio_inferior = cano["centro"] + ESPACO_CANOS // 2

                    cano_cima = pygame.Rect(
                        x, 0, LARGURA_CANO, limite_superior
                    )
                    cano_baixo = pygame.Rect(
                        x, inicio_inferior, LARGURA_CANO,
                        ALTURA_AREA_JOGO - inicio_inferior
                    )

                    if (
                        passaro_rect.colliderect(cano_cima)
                        or passaro_rect.colliderect(cano_baixo)
                    ):
                        encerrar_partida()
                        break

                    # Marca um ponto quando o cano passa pelo passaro.
                    if (
                        not cano["pontuado"]
                        and cano["x"] + LARGURA_CANO < PASSARO_X
                    ):
                        pontuacao += 1
                        cano["pontuado"] = True
                        recorde = max(recorde, pontuacao)

        # ----------------------------
        # Desenho conforme a tela atual
        # ----------------------------
        if estado == "menu":
            desenhar_menu(tela, nome_jogador, campo_nome_focado, aviso_menu)

        else:
            tela.blit(fundos[mapa_atual], (0, 0))

            if mapa_atual == "neve":
                desenhar_neve(tela)

            for cano in canos:
                x = int(cano["x"])
                limite_superior = cano["centro"] - ESPACO_CANOS // 2
                inicio_inferior = cano["centro"] + ESPACO_CANOS // 2
                desenhar_cano_superior(tela, x, limite_superior)
                desenhar_cano_inferior(tela, x, inicio_inferior)

            desenhar_passaro(tela, PASSARO_X, passaro_y)
            desenhar_chao(tela, deslocamento_chao)
            desenhar_hud(tela)

            if estado == "fim":
                desenhar_game_over(tela, nome_jogador, recorde_superado)

        pygame.display.flip()

finally:
    # Garante o fechamento da porta serial e do Pygame ao sair.
    if arduino is not None and arduino.is_open:
        arduino.close()
    pygame.quit()
