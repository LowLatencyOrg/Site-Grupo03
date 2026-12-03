"""
Relatório estatístico LowLatency - Detecção de Anomalias.

Compara cada servidor com o próprio "normal" (baseline = média e desvio padrão
dos 7 dias anteriores ao período) e analisa as leituras do período com z-score:

    z = (valor - média da baseline) / desvio padrão da baseline
    |z| <= 2 normal  |  2 < |z| <= 3 alerta  |  |z| > 3 anomalia

Gera um PDF e envia por Slack (webhook com link do PDF) e/ou e-mail. Configuração no arquivo .env.

Uso:
    python relatorio.py                 # últimas 24h, canal definido no .env
    python relatorio.py --horas 168     # última semana
    python relatorio.py --canal slack   # slack | email | ambos
    python relatorio.py --so-mostrar    # só gera o PDF e imprime o resumo, não envia
"""
import argparse
import requests
import io
import math
import os
import secrets
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage

import sys


_faltando = []
for _modulo, _pacote in (("matplotlib", "matplotlib"), ("requests", "requests"), ("dotenv", "python-dotenv"),
                         ("fpdf", "fpdf2"), ("mysql.connector", "mysql-connector-python")):
    try:
        __import__(_modulo)
    except ImportError:
        _faltando.append(_pacote)
if _faltando:
    print(f"[ERRO] Bibliotecas não instaladas: {', '.join(_faltando)}\n"
          f"       Python usado: {sys.executable}\n"
          f"       Instale com: {sys.executable} -m pip install -r requirements.txt", file=sys.stderr)
    sys.exit(2)

import matplotlib
matplotlib.use("Agg")  
import matplotlib.pyplot as plt
import matplotlib.font_manager  
from dotenv import load_dotenv, dotenv_values
from fpdf import FPDF
from mysql.connector import connection


_pastas = []
_p = os.path.dirname(os.path.abspath(__file__))
for _ in range(4):
    _pastas.append(_p)
    _p = os.path.dirname(_p)
_pastas.append(os.getcwd())
_carregados = []

for _pasta in _pastas:
    for _nome in (".env.example", ".env", ".env.exemplo", ".env.dev"):
        _arq = os.path.join(_pasta, _nome)
        if os.path.isfile(_arq) and _arq.lower() not in [c.lower() for c in _carregados]:
            with open(_arq, "rb") as _f:
                _bytes = _f.read()
            _cod = "utf-16" if _bytes[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
            for _chave, _valor in dotenv_values(_arq, encoding=_cod).items():
                if _valor and not os.getenv(_chave):
                    os.environ[_chave] = _valor
            _carregados.append(_arq)
if not os.getenv("DB_USER"):
    _arquivos = []
    for _pasta in _pastas:
        if os.path.isdir(_pasta):
            _arquivos += [os.path.join(_pasta, f) for f in os.listdir(_pasta) if "env" in f.lower()]
    sys.exit("ERRO: DB_USER não encontrado.\nArquivos lidos: " + (", ".join(_carregados) or "nenhum")
             + "\nArquivos com 'env' no nome nessas pastas: " + (", ".join(sorted(set(_arquivos))) or "nenhum"))


METRICAS = {
    (1, 1): ("CPU", "Uso da CPU", "%"),
    (2, 1): ("RAM", "Uso da RAM", "%"),
    (2, 4): ("Swap", "Uso da Swap", "%"),
    (3, 5): ("IOPS", "IOPS do disco", "MB/s"),
}
FILTRO_METRICAS = "(l.fk_componente, l.fk_metrica) IN ((1,1), (2,1), (2,4), (3,5))"

# Mesmos servidores da dashboard (dashboardLaraModel.js): servidor novo só entra se colocar aqui
MEUS_SERVIDORES = ["matching-engine-01", "market-data-01"]
FILTRO_SERVIDORES = "s.hostname IN (" + ", ".join("'" + h + "'" for h in MEUS_SERVIDORES) + ")"


COR_NAVY = "#0b111e"          # fundo da capa e do cabeçalho
COR_NAVY_2 = "#111a2d"        # painel lateral da capa
COR_INK = "#111a2d"           # textos e números
COR_SUAVE = "#64748b"         # rótulos e textos de apoio
COR_LINHA_FINA = "#e2e8f0"    # filetes das tabelas
COR_VERDE = "#68dda8"         # verde da marca
COR_VERDE_ESCURO = "#1f9d6c"  # verde para texto sobre fundo branco
COR_ALERTA = "#e0900c"
COR_ANOMALIA = "#e11d48"

INTERVALO_EPISODIO = timedelta(minutes=5)


SQL_SERVIDORES = f"SELECT id_servidor, hostname FROM servidor s WHERE fk_empresa = %s AND {FILTRO_SERVIDORES} ORDER BY hostname"

# Baseline: os 7 dias ANTES do período 
SQL_BASELINE = f"""
    SELECT l.fk_servidor, l.fk_componente, l.fk_metrica,
           AVG(l.valor), STDDEV_SAMP(l.valor), COUNT(*)
    FROM leitura l
    JOIN servidor s ON s.id_servidor = l.fk_servidor
    WHERE s.fk_empresa = %s
      AND {FILTRO_SERVIDORES}
      AND {FILTRO_METRICAS}
      AND l.dia_hora <  NOW() - INTERVAL %s HOUR
      AND l.dia_hora >= NOW() - INTERVAL %s HOUR - INTERVAL 7 DAY
    GROUP BY l.fk_servidor, l.fk_componente, l.fk_metrica
"""

SQL_LEITURAS = f"""
    SELECT l.fk_servidor, l.fk_componente, l.fk_metrica, l.valor, l.dia_hora
    FROM leitura l
    JOIN servidor s ON s.id_servidor = l.fk_servidor
    WHERE s.fk_empresa = %s
      AND {FILTRO_SERVIDORES}
      AND {FILTRO_METRICAS}
      AND l.dia_hora >= NOW() - INTERVAL %s HOUR
    ORDER BY l.dia_hora, l.id_leitura
"""


def buscar_dados(fk_empresa: int, horas: int) -> dict:
    db = connection.MySQLConnection(
        host=os.getenv("DB_HOST"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER"),
        passwd=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME", "lowLatency"),
    )
    cursor = db.cursor()
    try:
        cursor.execute(SQL_SERVIDORES, (fk_empresa,))
        servidores = cursor.fetchall()

        cursor.execute(SQL_BASELINE, (fk_empresa, horas, horas))
        baseline = {(srv, c, m): (float(media), float(desvio or 0), int(n))
                    for srv, c, m, media, desvio, n in cursor.fetchall()}

        cursor.execute(SQL_LEITURAS, (fk_empresa, horas))
        leituras = {}
        for srv, c, m, valor, dia_hora in cursor.fetchall():
            leituras.setdefault((srv, c, m), []).append((dia_hora, float(valor)))
    finally:
        cursor.close()
        db.close()

    return {"servidores": servidores, "baseline": baseline, "leituras": leituras}


# Estatística

def media_desvio(valores: list[float]) -> tuple[float, float]:
    n = len(valores)
    media = sum(valores) / n
    if n < 2:
        return media, 0.0
    return media, math.sqrt(sum((v - media) ** 2 for v in valores) / (n - 1))


def encontrar_episodios(pontos: list[dict]) -> list[dict]:
    """Agrupa leituras com |z| > 3 próximas no tempo em episódios."""
    episodios = []
    atual = None
    for p in pontos:
        if p["z"] is None or abs(p["z"]) <= 3:
            continue
        if atual and p["dia_hora"] - atual["fim"] <= INTERVALO_EPISODIO:
            atual["fim"] = p["dia_hora"]
            atual["leituras"] += 1
            if abs(p["z"]) > abs(atual["pico_z"]):
                atual["pico_z"], atual["pico_valor"] = p["z"], p["valor"]
        else:
            atual = {"inicio": p["dia_hora"], "fim": p["dia_hora"], "leituras": 1,
                     "pico_z": p["z"], "pico_valor": p["valor"]}
            episodios.append(atual)
    return episodios


def separar_episodios(grupos: list[dict]) -> tuple[list[dict], int]:
    """Episódio = 2 ou mais leituras anômalas seguidas; 1 leitura sozinha é um pico isolado."""
    episodios = [g for g in grupos if g["leituras"] >= 2]
    return episodios, len(grupos) - len(episodios)


def calcular(dados: dict) -> list[dict]:
    """Uma entrada por servidor, com as estatísticas de cada métrica."""
    resultado = []
    for id_srv, hostname in dados["servidores"]:
        metricas = []
        for (c, m), (nome, titulo, unidade) in METRICAS.items():
            chave = (id_srv, c, m)
            leituras = dados["leituras"].get(chave, [])
            if not leituras:
                continue

            b_media, b_desvio, b_n = dados["baseline"].get(chave, (None, None, 0))
            tem_baseline = b_media is not None and b_desvio and b_n >= 30

            pontos = []
            for dia_hora, valor in leituras:
                z = (valor - b_media) / b_desvio if tem_baseline else None
                pontos.append({"dia_hora": dia_hora, "valor": valor, "z": z})

            valores = [p["valor"] for p in pontos]
            p_media, p_desvio = media_desvio(valores)
            zs = [p["z"] for p in pontos if p["z"] is not None]
            n_alerta = sum(1 for z in zs if 2 < abs(z) <= 3)
            n_anom = sum(1 for z in zs if abs(z) > 3)
            pico = max(pontos, key=lambda p: abs(p["z"])) if zs else None

            episodios, picos_isolados = separar_episodios(encontrar_episodios(pontos))
            metricas.append({
                "nome": nome, "titulo": titulo, "unidade": unidade,
                "pontos": pontos, "tem_baseline": tem_baseline,
                "b_media": b_media, "b_desvio": b_desvio, "b_n": b_n,
                "n": len(valores), "media": p_media, "desvio": p_desvio,
                "minimo": min(valores), "maximo": max(valores),
                "n_alerta": n_alerta, "n_anom": n_anom,
                "pct_alerta": 100 * n_alerta / len(zs) if zs else 0,
                "pct_anom": 100 * n_anom / len(zs) if zs else 0,
                "z_atual": pontos[-1]["z"],
                "pico": pico,
                "var_media": 100 * (p_media - b_media) / b_media if tem_baseline and b_media else None,
                "razao_desvio": p_desvio / b_desvio if tem_baseline else None,
                "episodios": episodios,
                "picos_isolados": picos_isolados,
            })

        if not metricas:
            continue

        todos_z = [p["z"] for mt in metricas for p in mt["pontos"] if p["z"] is not None]
        dentro = sum(1 for z in todos_z if abs(z) <= 2)
        resultado.append({
            "id": id_srv, "hostname": hostname, "metricas": metricas, "zs": todos_z,
            "saude": 100 * dentro / len(todos_z) if todos_z else None,
        })
    return resultado


def nivel(z) -> str:
    if z is None:
        return "sem baseline"
    if abs(z) > 3:
        return "anomalia"
    if abs(z) > 2:
        return "alerta"
    return "normal"


def fmt(valor, casas=2) -> str:
    """Número no formato brasileiro (vírgula decimal)."""
    if valor is None:
        return "--"
    return f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_z(z) -> str:
    return "--" if z is None else ("+" if z >= 0 else "") + fmt(z)


# Resumo em texto (terminal, corpo do e-mail e destaques do PDF)

def desvio_medio(mt: dict):
    """Quanto a média do período se afastou da média normal, em desvios padrão."""
    if not mt["tem_baseline"]:
        return None
    return (mt["media"] - mt["b_media"]) / mt["b_desvio"]


def gerar_destaques(servidores: list[dict]) -> list[str]:
    frases = []
    for srv in servidores:
        for mt in srv["metricas"]:
            eps = mt["episodios"]
            if not eps:
                continue
            pico = max(eps, key=lambda e: abs(e["pico_z"]))
            longo = max(eps, key=lambda e: e["leituras"])
            dur = max(1, round((longo["fim"] - longo["inicio"]).total_seconds() / 60))
            frases.append(
                f"{srv['hostname']} · {mt['nome']}: {len(eps)} episódio(s) de anomalia; o mais longo "
                f"durou {dur} min ({longo['inicio']:%d/%m %H:%M}–{longo['fim']:%H:%M}). "
                f"Pico de {fmt(pico['pico_valor'])} {mt['unidade']} contra média normal de "
                f"{fmt(mt['b_media'])} {mt['unidade']} (z {fmt_z(pico['pico_z'])})."
            )
    if not frases:
        frases.append("Nenhum episódio de anomalia no período: todas as métricas ficaram próximas da média normal.")
    return frases


def montar_resumo(servidores: list[dict], horas: int) -> tuple[str, str]:
    titulo = f"Relatório de Detecção de Anomalias - últimas {horas}h ({datetime.now():%d/%m/%Y %H:%M})"
    if not servidores:
        return titulo, f"{titulo}\n\nNenhuma leitura encontrada no período."

    linhas = [titulo, ""]
    for srv in servidores:
        linhas.append(srv["hostname"])
        for mt in srv["metricas"]:
            pico = mt["pico"]
            linhas.append(
                f"  {mt['nome']:<5} média normal {fmt(mt['b_media']):>7} | média período {fmt(mt['media']):>7}"
                f" | anomalias {mt['n_anom']:>4} | pico {fmt(pico['valor']) if pico else '--'}"
                f" (z {fmt_z(pico['z']) if pico else '--'})"
            )
    linhas += ["", "Destaques:"] + [f"- {f}" for f in gerar_destaques(servidores)]
    return titulo, "\n".join(linhas)



PASTA_FONTES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fontes")
PASTA_DEJAVU = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")


def _fonte(nome: str, reserva: str) -> str:
    caminho = os.path.join(PASTA_FONTES, nome)
    return caminho if os.path.exists(caminho) else os.path.join(PASTA_DEJAVU, reserva)


FONTES = {
    ("Texto", ""): _fonte("Inter-Regular.ttf", "DejaVuSans.ttf"),
    ("Texto", "B"): _fonte("Inter-SemiBold.ttf", "DejaVuSans-Bold.ttf"),
    ("Medio", ""): _fonte("Inter-Medium.ttf", "DejaVuSans.ttf"),
    ("Titulo", ""): _fonte("InterDisplay-Bold.ttf", "DejaVuSans-Bold.ttf"),
    ("Titulo2", ""): _fonte("InterDisplay-SemiBold.ttf", "DejaVuSans-Bold.ttf"),
    ("Numero", ""): _fonte("Rajdhani-Bold.ttf", "DejaVuSans-Bold.ttf"),   # sem σ: só números
    ("Numero2", ""): _fonte("Rajdhani-SemiBold.ttf", "DejaVuSans-Bold.ttf"),
}


for _caminho in set(FONTES.values()):
    matplotlib.font_manager.fontManager.addfont(_caminho)
FONTE_GRAFICO = matplotlib.font_manager.FontProperties(fname=FONTES[("Texto", "")]).get_name()


def rgb(hexa: str) -> tuple:
    hexa = hexa.lstrip("#")
    return tuple(int(hexa[i:i + 2], 16) for i in (0, 2, 4))


def cor_z(z):
    if z is None:
        return None
    if abs(z) > 3:
        return COR_ANOMALIA
    if abs(z) > 2:
        return COR_ALERTA
    return None


def sinal(valor, casas=2, sufixo="") -> str:
    return "--" if valor is None else ("+" if valor >= 0 else "−") + fmt(abs(valor), casas) + sufixo


# Gráfico de desvio (matplotlib -> PNG em memória)

def grafico_metrica(mt: dict, largura_mm: float, altura_mm: float) -> io.BytesIO:
    """Leituras sobre a média normal e as faixas ±2σ / ±3σ, com o pico marcado."""
    plt.rcParams["font.family"] = FONTE_GRAFICO
    fig, ax = plt.subplots(figsize=(largura_mm / 25.4, altura_mm / 25.4))
    fig.subplots_adjust(left=0.06, right=0.93, top=0.95, bottom=0.16)

    x = [p["dia_hora"] for p in mt["pontos"]]
    y = [p["valor"] for p in mt["pontos"]]
    rotulos = ax.get_yaxis_transform()

    if mt["tem_baseline"]:
        m, d = mt["b_media"], mt["b_desvio"]
        ax.axhspan(m - 2 * d, m + 2 * d, color=COR_VERDE, alpha=0.13, lw=0)
        for lim in (m + 3 * d, m - 3 * d):
            if lim > 0:
                ax.axhline(lim, color=COR_ANOMALIA, lw=0.6, ls=(0, (2, 2)), alpha=0.7)
        ax.axhline(m, color=COR_VERDE_ESCURO, lw=0.9, ls=(0, (5, 3)))
        ax.text(1.01, m, "média", transform=rotulos, fontsize=6, color=COR_VERDE_ESCURO, va="center")
        ax.text(1.01, m + 2 * d, "+2σ", transform=rotulos, fontsize=6, color=COR_SUAVE, va="center")
        ax.text(1.01, m + 3 * d, "+3σ", transform=rotulos, fontsize=6, color=COR_ANOMALIA, va="center")

    ax.plot(x, y, color=COR_NAVY, lw=0.55, alpha=0.9)

    anom = [p for p in mt["pontos"] if p["z"] is not None and abs(p["z"]) > 3]
    if anom:
        ax.scatter([p["dia_hora"] for p in anom], [p["valor"] for p in anom],
                   s=5, color=COR_ANOMALIA, zorder=3, lw=0)

    pico = mt["pico"]
    if pico and abs(pico["z"]) > 2:
        cor = COR_ANOMALIA if abs(pico["z"]) > 3 else COR_ALERTA
        ax.scatter([pico["dia_hora"]], [pico["valor"]], s=34, facecolor="white", edgecolor=cor, lw=1.3, zorder=4)
        no_fim = pico["dia_hora"] > x[0] + (x[-1] - x[0]) * 0.7
        ax.annotate(f"{fmt(pico['valor'])} {mt['unidade']}  ·  z {sinal(pico['z'])}",
                    (pico["dia_hora"], pico["valor"]), xytext=(-7 if no_fim else 7, 0),
                    textcoords="offset points", fontsize=6.5, color=cor, va="center",
                    ha="right" if no_fim else "left", fontweight="semibold")

    ax.margins(x=0.005)
    ax.tick_params(labelsize=6, colors=COR_SUAVE, length=0, pad=3)
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%d/%m %Hh"))
    ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(6))
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(4))
    ax.grid(axis="y", color=COR_LINHA_FINA, lw=0.5)
    for lado in ("top", "right", "left"):
        ax.spines[lado].set_visible(False)
    ax.spines["bottom"].set_color(COR_LINHA_FINA)

    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=220)
    plt.close(fig)
    buffer.seek(0)
    return buffer



# PDF

class RelatorioPDF(FPDF):
    def __init__(self, rodape: str):
        super().__init__(unit="mm", format="A4")
        self.rodape = rodape
        for (familia, estilo), caminho in FONTES.items():
            self.add_font(familia, estilo, caminho)
        self.set_margins(18, 18, 18)
        self.set_auto_page_break(auto=False)

   
    def header(self):
        if self.page_no() == 1:
            return
        self.set_xy(self.l_margin, 9)
        self.marca(8.5, cor_low=rgb(COR_INK))
        self.set_font("Texto", "", 6.3)
        self.set_text_color(*rgb(COR_SUAVE))
        self.set_char_spacing(0.6)
        self.set_xy(self.l_margin, 9)
        self.cell(self.epw, 4.25, "DETECÇÃO DE ANOMALIAS", align="R")
        self.set_char_spacing(0)
        self.set_draw_color(*rgb(COR_LINHA_FINA))
        self.set_line_width(0.2)
        self.line(self.l_margin, 15.5, self.w - self.r_margin, 15.5)
        self.set_y(21)

    def footer(self):
        if self.page_no() == 1:
            return
        self.set_y(-13)
        self.set_draw_color(*rgb(COR_LINHA_FINA))
        self.set_line_width(0.2)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(2)
        self.set_font("Texto", "", 6.5)
        self.set_text_color(*rgb(COR_SUAVE))
        self.cell(self.epw / 2, 5, self.rodape)
        self.cell(self.epw / 2, 5, f"{self.page_no():02d}", align="R")


    def marca(self, tamanho: float, cor_low=(255, 255, 255)):
        """Logotipo em texto: Low (branco) + Latency (verde)."""
        self.set_font("Numero", "", tamanho)
        self.set_text_color(*cor_low)
        self.cell(self.get_string_width("Low"), tamanho * 0.5, "Low")
        self.set_text_color(*rgb(COR_VERDE))
        self.cell(self.get_string_width("Latency"), tamanho * 0.5, "Latency")

    def sobretitulo(self, texto: str, cor=COR_VERDE_ESCURO, y=None):
        if y is not None:
            self.set_y(y)
        self.set_font("Texto", "B", 7)
        self.set_text_color(*rgb(cor))
        self.set_char_spacing(1.2)
        self.cell(0, 5, texto.upper(), new_x="LMARGIN", new_y="NEXT")
        self.set_char_spacing(0)

    def titulo(self, texto: str, tamanho=20, cor=COR_INK):
        self.set_font("Titulo", "", tamanho)
        self.set_text_color(*rgb(cor))
        self.cell(0, tamanho * 0.45, texto, new_x="LMARGIN", new_y="NEXT")

    def secao(self, texto: str, espaco_antes=6):
        """Rótulo de seção: caixa-alta espaçada + filete verde curto."""
        self.ln(espaco_antes)
        y = self.get_y()
        self.set_fill_color(*rgb(COR_VERDE))
        self.rect(self.l_margin, y + 1.4, 6, 0.9, style="F")
        self.set_x(self.l_margin + 9)
        self.set_font("Texto", "B", 7.5)
        self.set_text_color(*rgb(COR_INK))
        self.set_char_spacing(1.2)
        self.cell(0, 4, texto.upper(), new_x="LMARGIN", new_y="NEXT")
        self.set_char_spacing(0)
        self.ln(4)

    def legenda_z(self, x, y, cor_texto=COR_SUAVE):
        self.set_xy(x, y)
        self.set_font("Texto", "", 7)
        self.set_text_color(*rgb(cor_texto))
        texto = "z = (valor − média) ÷ σ"
        self.cell(self.get_string_width(texto) + 8, 4, texto)
        for cor, rotulo in ((COR_VERDE, "|z| ≤ 2  normal"), (COR_ALERTA, "2 < |z| ≤ 3  alerta"),
                            (COR_ANOMALIA, "|z| > 3  anomalia")):
            px = self.get_x()
            self.set_fill_color(*rgb(cor))
            self.ellipse(px, y + 1.25, 1.6, 1.6, style="F")
            self.set_x(px + 3)
            self.cell(self.get_string_width(rotulo) + 7, 4, rotulo)

    def pilula(self, x, y, texto, cor):
        self.set_font("Texto", "B", 6.5)
        self.set_char_spacing(0.5)
        largura = self.get_string_width(texto.upper()) + 7
        self.set_fill_color(*rgb(cor))
        self.rect(x, y, largura, 5, style="F", round_corners=True, corner_radius=2.5)
        self.set_xy(x, y)
        self.set_text_color(255, 255, 255)
        self.cell(largura, 5, texto.upper(), align="C")
        self.set_char_spacing(0)
        return largura

    def tabela(self, colunas, linhas, tamanho=7.8, altura=6.4):
        """
        Tabela sem grade: cabeçalho em caixa-alta, filete verde e linhas finas.
        colunas: [(título, largura, alinhamento)]
        linhas: lista de listas de células; célula = texto ou (texto, cor) ou ("__grupo__", texto, extra)
        """
        def cabecalho():
            self.set_font("Texto", "B", 6.3)
            self.set_text_color(*rgb(COR_SUAVE))
            self.set_char_spacing(0.6)
            x = self.l_margin
            for titulo, larg, alin in colunas:
                self.set_xy(x, self.get_y())
                self.cell(larg, 6, titulo if "σ" in titulo else titulo.upper(), align={"L": "L", "R": "R", "C": "C"}[alin])
                x += larg
            self.set_char_spacing(0)
            self.ln(6.5)
            self.set_draw_color(*rgb(COR_VERDE))
            self.set_line_width(0.5)
            self.line(self.l_margin, self.get_y(), self.l_margin + sum(c[1] for c in colunas), self.get_y())
            self.ln(0.8)

        cabecalho()
        total = sum(c[1] for c in colunas)
        for linha in linhas:
            if self.get_y() > self.h - 28:
                self.add_page()
                cabecalho()
            y = self.get_y()
            if linha and linha[0] == "__grupo__":
                self.ln(1.5)
                y = self.get_y()
                self.set_font("Texto", "B", 8.5)
                self.set_text_color(*rgb(COR_INK))
                self.set_xy(self.l_margin, y)
                self.cell(total, altura, linha[1])
                if len(linha) > 2 and linha[2]:
                    texto, cor = linha[2]
                    self.set_font("Texto", "", 7)
                    self.set_text_color(*rgb(cor))
                    self.set_xy(self.l_margin, y)
                    self.cell(total, altura, texto, align="R")
                self.set_y(y + altura)
                continue
            x = self.l_margin
            for (titulo, larg, alin), celula in zip(colunas, linha):
                texto, cor, negrito = celula, COR_INK, False
                if isinstance(celula, tuple):
                    texto, cor = celula[0], celula[1] or COR_INK
                    negrito = celula[1] is not None
                self.set_font("Texto", "B" if negrito else "", tamanho)
                self.set_text_color(*rgb(cor))
                self.set_xy(x, y)
                self.cell(larg, altura, str(texto), align={"L": "L", "R": "R", "C": "C"}[alin])
                x += larg
            self.set_draw_color(*rgb(COR_LINHA_FINA))
            self.set_line_width(0.15)
            self.line(self.l_margin, y + altura, self.l_margin + total, y + altura)
            self.set_y(y + altura)


def status_servidor(srv: dict) -> tuple[str, str]:
    """Status pelo z atual mais distante do normal."""
    zs = [mt["z_atual"] for mt in srv["metricas"] if mt["z_atual"] is not None]
    pior = max(zs, key=abs) if zs else None
    if pior is None:
        return "sem baseline", COR_SUAVE
    if abs(pior) > 3:
        return "anomalia agora", COR_ANOMALIA
    if abs(pior) > 2:
        return "alerta agora", COR_ALERTA
    return "normal agora", COR_VERDE_ESCURO


def constatacoes(servidores: list[dict]) -> list[str]:
    """Frases curtas para a capa, da mais grave para a menos grave."""
    itens = []
    for srv in servidores:
        for mt in srv["metricas"]:
            if not mt["episodios"]:
                continue
            pico = max(mt["episodios"], key=lambda e: abs(e["pico_z"]))
            longo = max(mt["episodios"], key=lambda e: e["leituras"])
            dur = max(1, round((longo["fim"] - longo["inicio"]).total_seconds() / 60))
            texto = (
                f"{mt['nome']} em {srv['hostname']} chegou a {fmt(pico['pico_valor'])} {mt['unidade']}, "
                f"contra média normal de {fmt(mt['b_media'])} {mt['unidade']} (z {sinal(pico['pico_z'])}). "
                f"{len(mt['episodios'])} episódio(s); o mais longo durou {dur} min, "
                f"em {longo['inicio']:%d/%m às %H:%M}."
            )
            itens.append((abs(pico["pico_z"]) * max(1, longo["leituras"]) ** 0.5, texto))
    itens.sort(reverse=True)
    if not itens:
        return ["Nenhum episódio de anomalia no período: todas as métricas ficaram próximas da média normal."]
    return [t for _, t in itens[:4]]


def gerar_pdf(servidores: list[dict], horas: int, caminho: str) -> str:
    agora = datetime.now()
    inicio = agora - timedelta(hours=horas)
    periodo = f"{inicio:%d/%m/%Y %H:%M} – {agora:%d/%m/%Y %H:%M}"
    pdf = RelatorioPDF(f"Período {periodo}  ·  baseline: 7 dias anteriores ao período")

    
    pdf.add_page()
    altura_capa = 56
    pdf.set_fill_color(*rgb(COR_NAVY))
    pdf.rect(0, 0, pdf.w, altura_capa, style="F")
    pdf.set_fill_color(*rgb(COR_VERDE))
    pdf.rect(0, altura_capa, pdf.w, 0.8, style="F")

    pdf.set_xy(pdf.l_margin, 12)
    pdf.marca(11)
    pdf.set_xy(pdf.l_margin, 12)
    pdf.set_font("Texto", "B", 6.5)
    pdf.set_char_spacing(1.2)
    pdf.set_text_color(*rgb(COR_VERDE))
    pdf.cell(pdf.epw, 5.5, "RELATÓRIO EXECUTIVO", align="R")
    pdf.set_char_spacing(0)

    pdf.set_y(24)
    pdf.titulo("Detecção de Anomalias", 22, "#ffffff")

    # metadados em uma linha
    metas = [("Período", f"{inicio:%d/%m %H:%M} – {agora:%d/%m %H:%M} ({horas}h)"),
             ("Baseline", "7 dias anteriores"),
             ("Servidores", str(len(servidores))),
             ("Emitido em", f"{agora:%d/%m/%Y %H:%M}")]
    larguras = (62, 42, 28, 46)
    x = pdf.l_margin
    for (rotulo, valor), larg in zip(metas, larguras):
        pdf.set_xy(x, 39)
        pdf.set_font("Texto", "B", 5.8)
        pdf.set_char_spacing(1)
        pdf.set_text_color(*rgb("#94a3b8"))
        pdf.cell(larg, 3.5, rotulo.upper())
        pdf.set_char_spacing(0)
        pdf.set_xy(x, 43)
        pdf.set_font("Medio", "", 8)
        pdf.set_text_color(255, 255, 255)
        pdf.cell(larg, 4.5, valor)
        x += larg

    total_z = sum(len(s["zs"]) for s in servidores)
    dentro = sum(1 for s in servidores for z in s["zs"] if abs(z) <= 2)
    saude = 100 * dentro / total_z if total_z else None

    if not servidores:
        pdf.set_xy(pdf.l_margin, altura_capa + 16)
        pdf.set_font("Texto", "", 11)
        pdf.set_text_color(*rgb(COR_INK))
        pdf.cell(0, 8, "Nenhuma leitura encontrada no período.")
        pdf.output(caminho)
        return caminho

    metricas = [(s, mt) for s in servidores for mt in s["metricas"]]
    total = sum(mt["n"] for _, mt in metricas)
    n_alerta = sum(mt["n_alerta"] for _, mt in metricas)
    n_anom = sum(mt["n_anom"] for _, mt in metricas)
    n_eps = sum(len(mt["episodios"]) for _, mt in metricas)
    com_pico = [(s, mt) for s, mt in metricas if mt["pico"]]
    s_pico, mt_pico = max(com_pico, key=lambda it: abs(it[1]["pico"]["z"])) if com_pico else (None, None)

  
    pdf.set_y(altura_capa + 12)
    pdf.secao("Indicadores do período", 0)
    kpis = [
        (f"{fmt(saude, 1)}%" if saude is not None else "--", "Leituras dentro do normal", COR_VERDE_ESCURO),
        (fmt(total, 0), "Leituras analisadas", COR_INK),
        (fmt(n_anom, 0), "Leituras anômalas", COR_ANOMALIA if n_anom else COR_INK),
        (fmt(n_eps, 0), "Episódios de anomalia", COR_ANOMALIA if n_eps else COR_INK),
        ((("+" if mt_pico["pico"]["z"] >= 0 else "−") + fmt(abs(mt_pico["pico"]["z"]))) if mt_pico else "--",
         f"Maior z · {mt_pico['nome']} {s_pico['hostname']}" if mt_pico else "Maior z", COR_INK),
    ]
    largura = pdf.epw / len(kpis)
    y = pdf.get_y()
    for i, (valor, rotulo, cor) in enumerate(kpis):
        x = pdf.l_margin + i * largura
        pdf.set_draw_color(*rgb(COR_LINHA_FINA))
        pdf.set_line_width(0.3)
        pdf.line(x, y, x + largura - 5, y)
        pdf.set_fill_color(*rgb(cor if cor not in (COR_INK, COR_VERDE_ESCURO) else COR_VERDE))
        pdf.rect(x, y - 0.4, 8, 1.1, style="F")
        pdf.set_xy(x, y + 3)
        pdf.set_font("Numero", "", 25)
        pdf.set_text_color(*rgb(cor))
        pdf.cell(largura - 5, 11, valor)
        pdf.set_xy(x, y + 15)
        pdf.set_font("Texto", "", 6.8)
        pdf.set_text_color(*rgb(COR_SUAVE))
        pdf.multi_cell(largura - 6, 3.4, rotulo, align="L")
    pdf.set_y(y + 25)

   
    pdf.secao("Principais constatações", 6)
    for i, frase in enumerate(constatacoes(servidores), 1):
        y = pdf.get_y()
        pdf.set_xy(pdf.l_margin, y - 1)
        pdf.set_font("Numero", "", 15)
        pdf.set_text_color(*rgb(COR_VERDE_ESCURO))
        pdf.cell(12, 7, f"{i:02d}")
        pdf.set_xy(pdf.l_margin + 13, y)
        pdf.set_font("Texto", "", 8.8)
        pdf.set_text_color(*rgb(COR_INK))
        pdf.multi_cell(pdf.epw - 13, 4.7, frase, new_x="LMARGIN", new_y="NEXT", align="L")
        pdf.ln(3.2)

   
    pdf.secao("Servidores", 3)
    for s in servidores:
        y = pdf.get_y()
        pdf.set_xy(pdf.l_margin, y)
        pdf.set_font("Texto", "B", 9)
        pdf.set_text_color(*rgb(COR_INK))
        pdf.cell(52, 7, s["hostname"])
        texto, cor = status_servidor(s)
        pdf.pilula(pdf.l_margin + 52, y + 1, texto, cor)
        # barra de % dentro do normal
        bx, bl = pdf.l_margin + 92, 52
        pdf.set_fill_color(*rgb("#eef2f6"))
        pdf.rect(bx, y + 3, bl, 1.6, style="F")
        pdf.set_fill_color(*rgb(COR_VERDE))
        pdf.rect(bx, y + 3, bl * (s["saude"] or 0) / 100, 1.6, style="F")
        pdf.set_xy(bx + bl + 3, y)
        pdf.set_font("Medio", "", 7.5)
        pdf.set_text_color(*rgb(COR_SUAVE))
        pdf.cell(0, 7, f"{fmt(s['saude'], 1)}% dentro do normal")
        pdf.set_y(y + 9)

    pdf.legenda_z(pdf.l_margin, pdf.h - 16)

    # =================== MÉDIA NORMAL × PERÍODO ===================
    pdf.add_page()
    pdf.sobretitulo("Visão consolidada")
    pdf.ln(1)
    pdf.titulo("Média normal × período", 18)
    pdf.ln(2)
    pdf.set_font("Texto", "", 8.5)
    pdf.set_text_color(*rgb(COR_SUAVE))
    pdf.multi_cell(pdf.epw, 4.4, align="L", text="Quanto cada métrica se afastou da própria média, quantas leituras saíram da faixa "
                                 "normal e qual foi o maior desvio registrado.", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(5)

    colunas = [("Métrica", 20, "L"), ("Normal", 20, "R"), ("σ normal", 20, "R"),
               ("Período", 21, "R"), ("Desvio", 21, "R"), ("Alertas", 16, "R"),
               ("Anomalias", 20, "R"), ("Pico", 22, "R"), ("z do pico", 18, "R")]
    linhas = []
    for s in servidores:
        texto, cor = status_servidor(s)
        linhas.append(["__grupo__", s["hostname"], (f"{fmt(s['saude'], 1)}% das leituras dentro do normal", COR_SUAVE)])
        for mt in s["metricas"]:
            dm = desvio_medio(mt)
            pico = mt["pico"]
            linhas.append([
                f"{mt['nome']}",
                f"{fmt(mt['b_media'])}" if mt["tem_baseline"] else "--",
                f"{fmt(mt['b_desvio'])}" if mt["tem_baseline"] else "--",
                fmt(mt["media"]),
                (sinal(dm, 2, "σ"), cor_z(dm)),
                fmt(mt["n_alerta"], 0),
                (fmt(mt["n_anom"], 0), COR_ANOMALIA if mt["n_anom"] else None),
                f"{fmt(pico['valor'])} {mt['unidade']}" if pico else "--",
                (sinal(pico["z"]), cor_z(pico["z"])) if pico else "--",
            ])
    pdf.tabela(colunas, linhas)
    pdf.ln(3)
    pdf.set_font("Texto", "", 6.8)
    pdf.set_text_color(*rgb(COR_SUAVE))
    pdf.multi_cell(pdf.epw, 3.6,
                   "Normal = média da baseline · σ = desvio padrão da baseline · Desvio = (média do período − média normal) ÷ σ.", new_x="LMARGIN", new_y="NEXT", align="L")

    # ======================== POR SERVIDOR ========================
    for s in servidores:
        pdf.add_page()
        pdf.sobretitulo("Servidor")
        pdf.ln(1)
        y_titulo = pdf.get_y()
        pdf.titulo(s["hostname"], 20)
        texto, cor = status_servidor(s)
        pdf.set_font("Titulo", "", 20)
        pdf.pilula(pdf.l_margin + pdf.get_string_width(s["hostname"]) + 5, y_titulo + 2, texto, cor)
        pdf.set_xy(pdf.l_margin, y_titulo)
        pdf.set_font("Numero", "", 22)
        pdf.set_text_color(*rgb(COR_VERDE_ESCURO))
        pdf.cell(pdf.epw - 30, 9, f"{fmt(s['saude'], 1)}%", align="R")
        pdf.set_xy(pdf.w - pdf.r_margin - 30, y_titulo + 1.2)
        pdf.set_font("Texto", "", 6.5)
        pdf.set_text_color(*rgb(COR_SUAVE))
        pdf.multi_cell(30, 3.2, "das leituras dentro\nda faixa normal", align="L")
        pdf.legenda_z(pdf.l_margin, y_titulo + 12)
        pdf.set_y(y_titulo + 18)

        col_x = pdf.l_margin
        graf_x = pdf.l_margin + 58
        graf_w = pdf.w - pdf.r_margin - graf_x + 4
        graf_h = 38
        for mt in s["metricas"]:
            if pdf.get_y() + 52 > pdf.h - 16:
                pdf.add_page()
            pdf.set_draw_color(*rgb(COR_LINHA_FINA))
            pdf.set_line_width(0.2)
            pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
            y = pdf.get_y() + 4

            pdf.set_xy(col_x, y)
            pdf.set_font("Titulo2", "", 11)
            pdf.set_text_color(*rgb(COR_INK))
            pdf.cell(pdf.get_string_width(mt["titulo"]) + 2, 5, mt["titulo"])
            pdf.set_font("Texto", "", 7.5)
            pdf.set_text_color(*rgb(COR_SUAVE))
            pdf.cell(20, 5.3, mt["unidade"])

            dm = desvio_medio(mt)
            pico = mt["pico"]
            blocos = [
                ("Média normal", fmt(mt["b_media"]) if mt["tem_baseline"] else "--",
                 f"± {fmt(mt['b_desvio'])} σ" if mt["tem_baseline"] else "sem histórico", COR_INK),
                ("Média no período", fmt(mt["media"]), f"desvio {sinal(dm, 2, 'σ')}", COR_INK),
                ("Anomalias", fmt(mt["n_anom"], 0),
                 f"{fmt(mt['pct_anom'], 2)}% · {len(mt['episodios'])} episódio(s)",
                 COR_ANOMALIA if mt["n_anom"] else COR_INK),
                ("Pico", fmt(pico["valor"]) if pico else "--",
                 f"z {sinal(pico['z'])} · {pico['dia_hora']:%d/%m %H:%M}" if pico else "",
                 (cor_z(pico["z"]) or COR_INK) if pico else COR_INK),
            ]
            for i, (rotulo, valor, detalhe, cor) in enumerate(blocos):
                bx = col_x + (i % 2) * 28
                by = y + 9 + (i // 2) * 16
                pdf.set_xy(bx, by)
                pdf.set_font("Texto", "B", 5.8)
                pdf.set_char_spacing(0.7)
                pdf.set_text_color(*rgb(COR_SUAVE))
                pdf.cell(28, 3, rotulo.upper())
                pdf.set_char_spacing(0)
                pdf.set_xy(bx, by + 3.2)
                pdf.set_font("Numero", "", 15)
                pdf.set_text_color(*rgb(cor))
                pdf.cell(28, 6.5, valor)
                pdf.set_xy(bx, by + 9.6)
                pdf.set_font("Texto", "", 6)
                pdf.set_text_color(*rgb(COR_SUAVE))
                pdf.cell(28, 3, detalhe)

            pdf.image(grafico_metrica(mt, graf_w, graf_h), x=graf_x, y=y + 1, w=graf_w, h=graf_h)
            pdf.set_y(y + graf_h + 4)

        eps = sorted(((mt, e) for mt in s["metricas"] for e in mt["episodios"]), key=lambda it: it[1]["inicio"])
        if eps:
            if pdf.get_y() + 30 > pdf.h - 16:
                pdf.add_page()
            pdf.secao("Episódios de anomalia", 4)
            linhas = []
            for mt, e in eps:
                dur = max(1, round((e["fim"] - e["inicio"]).total_seconds() / 60))
                linhas.append([mt["nome"], f"{e['inicio']:%d/%m %H:%M}", f"{e['fim']:%H:%M}", f"{dur} min",
                               fmt(e["leituras"], 0), f"{fmt(mt['b_media'])} {mt['unidade']}",
                               f"{fmt(e['pico_valor'])} {mt['unidade']}", (sinal(e["pico_z"]), COR_ANOMALIA)])
            pdf.tabela([("Métrica", 20, "L"), ("Início", 26, "L"), ("Fim", 16, "L"), ("Duração", 18, "R"),
                        ("Leituras", 18, "R"), ("Média normal", 28, "R"), ("Pico", 28, "R"), ("z do pico", 20, "R")],
                       linhas)
            isolados = sum(mt["picos_isolados"] for mt in s["metricas"])
            if isolados:
                pdf.ln(2)
                pdf.set_font("Texto", "", 6.8)
                pdf.set_text_color(*rgb(COR_SUAVE))
                pdf.cell(0, 4, f"Além dos episódios, {isolados} leitura(s) isolada(s) com |z| > 3 voltaram ao normal na leitura seguinte.")

    pdf.output(caminho)
    return caminho

def enviar_slack(titulo: str, caminho_pdf: str, servidores: list[dict]) -> None:
    """
    Manda pelo webhook (só texto) um resumo + link para baixar o PDF.
    O PDF fica na pasta relatorio/pdfs, que o Node publica na rota /relatorios.
    """
    webhook = os.getenv("SLACK_WEBHOOK_URL")
    if not webhook:
        print("[AVISO] SLACK_WEBHOOK_URL não configurada no .env")
        return

    url_base = os.getenv("URL_PUBLICA", "").rstrip("/")
    link = f"{url_base}/relatorios/{os.path.basename(caminho_pdf)}" if url_base else None
    if not link:
        print("[AVISO] URL_PUBLICA não configurada no .env; a mensagem vai sem o link do PDF")

    # Números do resumo
    metricas = [mt for s in servidores for mt in s["metricas"]]
    total_z = sum(len(s["zs"]) for s in servidores)
    dentro = sum(1 for s in servidores for z in s["zs"] if abs(z) <= 2)
    saude = f"{fmt(100 * dentro / total_z, 1)}%" if total_z else "--"
    n_anom = sum(mt["n_anom"] for mt in metricas)
    n_eps = sum(len(mt["episodios"]) for mt in metricas)
    destaques = constatacoes(servidores)[:3] if servidores else []

    blocos = [
        {"type": "header", "text": {"type": "plain_text", "text": ":bar_chart: Relatório de Detecção de Anomalias", "emoji": True}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": titulo}]},
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": f"*Dentro do normal*\n{saude}"},
            {"type": "mrkdwn", "text": f"*Leituras anômalas*\n{fmt(n_anom, 0)}"},
            {"type": "mrkdwn", "text": f"*Episódios de anomalia*\n{fmt(n_eps, 0)}"},
            {"type": "mrkdwn", "text": f"*Servidores*\n{len(servidores)}"},
        ]},
    ]
    if destaques:
        blocos.append({"type": "section", "text": {"type": "mrkdwn",
                       "text": "*Principais constatações*\n" + "\n".join(f"• {d}" for d in destaques)}})
    if link:
        blocos.append({"type": "actions", "elements": [{
            "type": "button", "style": "primary", "url": link,
            "text": {"type": "plain_text", "text": "Baixar relatório em PDF"},
        }]})

    payload = {
        "text": f"{titulo}" + (f" - PDF: {link}" if link else ""),  # aparece na notificação
        "blocks": blocos,
    }
    resp = requests.post(webhook, json=payload, timeout=10)
    if resp.status_code != 200:
        raise RuntimeError(f"Slack recusou a mensagem: {resp.status_code} {resp.text}")
    print("[OK] Resumo e link enviados ao Slack")


def enviar_email(titulo: str, texto: str, caminho_pdf: str) -> None:
    destinos = os.getenv("EMAIL_DESTINO")
    if not destinos:
        print("[AVISO] EMAIL_DESTINO não configurado no .env")
        return

    msg = EmailMessage()
    msg["Subject"] = titulo
    msg["From"] = os.getenv("SMTP_USER")
    msg["To"] = destinos  # pode ser vários, separados por vírgula
    msg.set_content(texto)
    with open(caminho_pdf, "rb") as f:
        msg.add_attachment(f.read(), maintype="application", subtype="pdf",
                           filename=os.path.basename(caminho_pdf))

    with smtplib.SMTP(os.getenv("SMTP_HOST", "smtp.gmail.com"), int(os.getenv("SMTP_PORT", "587"))) as smtp:
        smtp.starttls()
        smtp.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD"))
        smtp.send_message(msg)
    print(f"[OK] Relatório enviado por e-mail para {destinos}")


def main():
    parser = argparse.ArgumentParser(description="Relatório estatístico LowLatency")
    parser.add_argument("--horas", type=int, default=int(os.getenv("RELATORIO_HORAS", "24")))
    parser.add_argument("--empresa", type=int, default=int(os.getenv("FK_EMPRESA", "1")))
    parser.add_argument("--canal", choices=["slack", "email", "ambos"],
                        default=os.getenv("RELATORIO_CANAL", "slack"))
    parser.add_argument("--so-mostrar", action="store_true", help="só gera o PDF, não envia")
    args = parser.parse_args()

    dados = buscar_dados(args.empresa, args.horas)
    servidores = calcular(dados)
    titulo, texto = montar_resumo(servidores, args.horas)
    print(texto)

   
    pasta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pdfs")
    os.makedirs(pasta, exist_ok=True)
    caminho_pdf = os.path.join(pasta, f"relatorio_{datetime.now():%Y-%m-%d_%H%M}_{secrets.token_hex(4)}.pdf")
    gerar_pdf(servidores, args.horas, caminho_pdf)
    print(f"[OK] PDF gerado: {caminho_pdf}")

    if args.so_mostrar:
        return
    if args.canal in ("slack", "ambos"):
        enviar_slack(titulo, caminho_pdf, servidores)
    if args.canal in ("email", "ambos"):
        enviar_email(titulo, texto, caminho_pdf)


if __name__ == "__main__":
    main()

