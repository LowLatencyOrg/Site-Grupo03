import argparse
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional, Tuple
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import mysql.connector
import requests
from dotenv import load_dotenv
from fpdf import FPDF

TZ_BRT = ZoneInfo("America/Sao_Paulo")


@dataclass
class AnaliseComponente:
    componente: str
    janela_minutos: int
    amostras: int
    uso_atual: float
    inclinacao_min: float
    intercepto: float
    r2: float
    runway_minutos: Optional[float]
    runway_texto: str
    horario_saturacao: Optional[str]
    severidade: str
    timestamps: List[datetime]
    valores: List[float]


@dataclass
class RelatorioServidor:
    id_servidor: int
    hostname: str
    fk_empresa: int
    cpu: AnaliseComponente
    ram: AnaliseComponente
    status_geral: str


def carregar_ambiente() -> None:
    diretorio_script = Path(__file__).resolve().parent
    env_local = diretorio_script / ".env"
    env_raiz = diretorio_script.parent.parent / ".env"

    if env_local.exists():
        load_dotenv(dotenv_path=env_local)
    elif env_raiz.exists():
        load_dotenv(dotenv_path=env_raiz)
    else:
        load_dotenv()


def conectar_banco():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost").strip(),
        port=int(os.getenv("DB_PORT", "3306").strip()),
        user=os.getenv("DB_USER", "root").strip(),
        password=os.getenv("DB_PASSWORD", "").strip(),
        database=os.getenv("DB_NAME", "lowLatency").strip(),
        autocommit=True,
    )


def buscar_servidores_ativos(cursor, fk_empresa: int) -> List[dict]:
    query = """
        SELECT s.id_servidor, s.hostname, s.fk_empresa
        FROM servidor s
        WHERE s.fk_status = 1
          AND s.fk_empresa = %s
          AND EXISTS (
              SELECT 1
              FROM servidor_componente sc
              WHERE sc.fk_servidor = s.id_servidor
                AND sc.fk_componente IN (1, 2)
          )
        ORDER BY s.id_servidor ASC;
    """
    cursor.execute(query, (fk_empresa,))
    return cursor.fetchall()


def buscar_leituras_cpu(cursor, id_servidor: int, janela_minutos: int) -> List[Tuple[datetime, float]]:
    query = """
        SELECT dia_hora, valor
        FROM leitura
        WHERE fk_servidor = %s
          AND fk_componente = 1
          AND fk_metrica = 1
          AND dia_hora >= NOW() - INTERVAL %s MINUTE
        ORDER BY dia_hora ASC;
    """
    cursor.execute(query, (id_servidor, janela_minutos))
    linhas = cursor.fetchall()
    return [(row["dia_hora"], float(row["valor"])) for row in linhas if row["valor"] is not None]


def buscar_leituras_ram(cursor, id_servidor: int, janela_minutos: int) -> List[Tuple[datetime, float]]:
    query = """
        SELECT
            DATE_FORMAT(dia_hora, '%Y-%m-%d %H:%i:00') AS minuto,
            AVG(valor) AS valor
        FROM leitura
        WHERE fk_servidor = %s
          AND fk_componente = 2
          AND fk_metrica = 1
          AND dia_hora >= NOW() - INTERVAL %s MINUTE
        GROUP BY minuto
        ORDER BY minuto ASC;
    """
    cursor.execute(query, (id_servidor, janela_minutos))
    linhas = cursor.fetchall()
    resultado = []
    for row in linhas:
        if row["valor"] is not None and row["minuto"] is not None:
            minuto_str = str(row["minuto"]).strip()
            if len(minuto_str) == 16:
                minuto_str = f"{minuto_str}:00"
            dt = datetime.fromisoformat(minuto_str)
            resultado.append((dt, float(row["valor"])))
    return resultado


def calcular_regressao_ols(pontos: List[Tuple[datetime, float]]) -> Tuple[float, float, float]:
    n = len(pontos)
    if n < 2:
        ultimo_y = pontos[-1][1] if n == 1 else 0.0
        return 0.0, ultimo_y, 0.0

    t0 = pontos[0][0]
    xs = [(dt - t0).total_seconds() / 60.0 for dt, _ in pontos]
    ys = [val for _, val in pontos]

    media_x = sum(xs) / n
    media_y = sum(ys) / n

    sxx = sum((x - media_x) ** 2 for x in xs)
    if sxx == 0:
        return 0.0, ys[-1], 0.0

    sxy = sum((x - media_x) * (y - media_y) for x, y in zip(xs, ys))
    inclinacao = sxy / sxx
    intercepto = media_y - inclinacao * media_x

    ss_tot = sum((y - media_y) ** 2 for y in ys)
    if ss_tot == 0:
        r2 = 0.0
    else:
        ss_res = sum((y - (inclinacao * x + intercepto)) ** 2 for x, y in zip(xs, ys))
        r2 = max(0.0, min(1.0, 1.0 - (ss_res / ss_tot)))

    return inclinacao, intercepto, r2


def formatar_runway(runway_min: Optional[float], inclinacao: float, uso_atual: float) -> str:
    if uso_atual >= 100.0:
        return "Saturado (0m)"
    if inclinacao <= 0 or runway_min is None:
        return "Estável (> 24h)"
    if runway_min > 1440:
        return "> 24h"

    total_minutos = max(1, int(round(runway_min)))
    horas = total_minutos // 60
    minutos = total_minutos % 60
    if horas > 0:
        return f"{horas}h {minutos:02d}m"
    return f"{minutos}m"


def classificar_severidade(componente: str, uso_atual: float, runway_min: Optional[float]) -> str:
    if componente == "CPU":
        if uso_atual >= 90.0 or (uso_atual > 65.0 and runway_min is not None and runway_min <= 10.0):
            return "CRÍTICO"
        if uso_atual > 65.0 and runway_min is not None and runway_min < 30.0:
            return "ALERTA"
        return "NORMAL"

    if uso_atual >= 90.0 or (runway_min is not None and runway_min <= 30.0):
        return "CRÍTICO"
    if runway_min is not None and runway_min < 120.0:
        return "ALERTA"
    return "NORMAL"


def analisar_componente(
    componente: str,
    janela_minutos: int,
    pontos: List[Tuple[datetime, float]],
    agora_brt: datetime,
) -> AnaliseComponente:
    if not pontos:
        return AnaliseComponente(
            componente=componente,
            janela_minutos=janela_minutos,
            amostras=0,
            uso_atual=0.0,
            inclinacao_min=0.0,
            intercepto=0.0,
            r2=0.0,
            runway_minutos=None,
            runway_texto="Sem dados",
            horario_saturacao=None,
            severidade="NORMAL",
            timestamps=[],
            valores=[],
        )

    uso_atual = pontos[-1][1]
    inclinacao, intercepto, r2 = calcular_regressao_ols(pontos)

    if uso_atual >= 100.0:
        runway_min = 0.0
    elif inclinacao > 0:
        runway_min = (100.0 - uso_atual) / inclinacao
    else:
        runway_min = None

    runway_texto = formatar_runway(runway_min, inclinacao, uso_atual)

    horario_saturacao = None
    if runway_min is not None and 0 < runway_min <= 1440:
        dt_sat = agora_brt + timedelta(minutes=runway_min)
        horario_saturacao = dt_sat.strftime("%H:%M")

    severidade = classificar_severidade(componente, uso_atual, runway_min)

    return AnaliseComponente(
        componente=componente,
        janela_minutos=janela_minutos,
        amostras=len(pontos),
        uso_atual=uso_atual,
        inclinacao_min=inclinacao,
        intercepto=intercepto,
        r2=r2,
        runway_minutos=runway_min,
        runway_texto=runway_texto,
        horario_saturacao=horario_saturacao,
        severidade=severidade,
        timestamps=[dt for dt, _ in pontos],
        valores=[val for _, val in pontos],
    )


def prioridade_severidade(sev: str) -> int:
    mapa = {"CRÍTICO": 3, "ALERTA": 2, "NORMAL": 1}
    return mapa.get(sev, 0)


def gerar_grafico_servidor(srv: RelatorioServidor, pasta_temp: Path) -> Path:
    fig, axes = plt.subplots(1, 2, figsize=(11.2, 3.6), dpi=180)
    fig.patch.set_facecolor("#FFFFFF")

    configs = [
        (srv.cpu, "#059669", "#10B981", f"Projeção CPU ({srv.cpu.janela_minutos} min)", True),
        (srv.ram, "#0284C7", "#38BDF8", f"Projeção RAM ({srv.ram.janela_minutos} min)", False),
    ]

    for ax, (analise, cor_linha, cor_proj, titulo, mostrar_gatilho_cpu) in zip(axes, configs):
        ax.set_facecolor("#F8FAFC")
        ax.grid(True, linestyle="--", linewidth=0.5, color="#CBD5E1", alpha=0.8)
        ax.set_ylim(0, 105)
        ax.set_ylabel("Uso (%)", fontsize=8.5, color="#334155", fontweight="bold")
        ax.set_title(
            f"{titulo} | Atual: {analise.uso_atual:.1f}% | Taxa: {analise.inclinacao_min:+.3f}%/m",
            fontsize=9,
            fontweight="bold",
            color="#0F172A",
            pad=8,
        )

        ax.axhline(100, color="#DC2626", linestyle="-", linewidth=1.0, label="Limite (100%)")
        if mostrar_gatilho_cpu:
            ax.axhline(65, color="#D97706", linestyle=":", linewidth=1.0, label="Gatilho (65%)")

        if analise.amostras >= 2:
            t0 = analise.timestamps[0]
            xs_hist = [(dt - t0).total_seconds() / 60.0 for dt in analise.timestamps]
            ys_ols_hist = [
                max(0.0, min(100.0, analise.inclinacao_min * x + analise.intercepto))
                for x in xs_hist
            ]

            ax.plot(
                analise.timestamps,
                analise.valores,
                color=cor_linha,
                linewidth=1.5,
                label=f"{analise.componente} Real",
            )
            ax.plot(
                analise.timestamps,
                ys_ols_hist,
                color=cor_proj,
                linestyle="--",
                linewidth=1.3,
                label=f"Tendência OLS (R²={analise.r2:.2f})",
            )

            horizonte_proj = min(
                analise.runway_minutos if (analise.runway_minutos and analise.runway_minutos > 0) else 20.0,
                30.0 if analise.componente == "CPU" else 60.0,
            )
            dt_fim_proj = analise.timestamps[-1] + timedelta(minutes=horizonte_proj)
            x_fim = (dt_fim_proj - t0).total_seconds() / 60.0
            y_fim = max(0.0, min(100.0, analise.inclinacao_min * x_fim + analise.intercepto))

            ax.plot(
                [analise.timestamps[-1], dt_fim_proj],
                [ys_ols_hist[-1], y_fim],
                color="#7C3AED",
                linestyle="--",
                linewidth=1.3,
                label="Projeção Futura",
            )

            ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
            ax.tick_params(axis="x", labelsize=7.5, colors="#475569")
            ax.tick_params(axis="y", labelsize=7.5, colors="#475569")
        elif analise.amostras == 1:
            ax.scatter(analise.timestamps, analise.valores, color=cor_linha, label="Amostra única")
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
        else:
            ax.text(
                0.5,
                0.5,
                "Sem amostras suficientes na janela",
                ha="center",
                va="center",
                transform=ax.transAxes,
                fontsize=8.5,
                color="#64748B",
            )

        for spine in ["top", "right"]:
            ax.spines[spine].set_visible(False)
        for spine in ["left", "bottom"]:
            ax.spines[spine].set_color("#CBD5E1")

        ax.legend(loc="upper left", fontsize=7, frameon=True, facecolor="#FFFFFF", edgecolor="#E2E8F0")

    plt.tight_layout(pad=1.2)
    caminho_img = pasta_temp / f"grafico_srv_{srv.id_servidor}.png"
    fig.savefig(caminho_img, dpi=180)
    plt.close(fig)
    return caminho_img


def gerar_recomendacoes(relatorios: List[RelatorioServidor]) -> List[str]:
    recomendacoes = []
    for srv in relatorios:
        if srv.cpu.severidade == "CRÍTICO":
            sat = f" (saturação prevista às {srv.cpu.horario_saturacao})" if srv.cpu.horario_saturacao else ""
            recomendacoes.append(
                f"[CRÍTICO - {srv.hostname}] CPU em {srv.cpu.uso_atual:.1f}% com taxa de "
                f"{srv.cpu.inclinacao_min:+.3f}%/min e runway de {srv.cpu.runway_texto}{sat}. "
                f"Inspecionar processos ofensores/softirq e acionar balanceamento imediato."
            )
        elif srv.cpu.severidade == "ALERTA":
            recomendacoes.append(
                f"[ALERTA - {srv.hostname}] CPU acima do gatilho ({srv.cpu.uso_atual:.1f}%, runway {srv.cpu.runway_texto}). "
                f"Acompanhar fila de processamento e validar abertura de chamado preventivo."
            )

        if srv.ram.severidade == "CRÍTICO":
            sat = f" (saturação prevista às {srv.ram.horario_saturacao})" if srv.ram.horario_saturacao else ""
            recomendacoes.append(
                f"[CRÍTICO - {srv.hostname}] RAM em {srv.ram.uso_atual:.1f}% com crescimento sustentado "
                f"({srv.ram.inclinacao_min:+.3f}%/min, runway {srv.ram.runway_texto}{sat}). "
                f"Forte indício de memory leak ou retenção de cache; planejar reinício controlado."
            )
        elif srv.ram.severidade == "ALERTA":
            recomendacoes.append(
                f"[ALERTA - {srv.hostname}] Tendência de subida na RAM ({srv.ram.inclinacao_min:+.3f}%/min, "
                f"runway {srv.ram.runway_texto}, R²={srv.ram.r2:.2f}). Monitorar alocação de memória."
            )

    if not recomendacoes:
        recomendacoes.append(
            "Todos os servidores monitorados apresentam comportamento estável ou tendência de alívio nas janelas "
            "analisadas. Nenhuma intervenção emergencial de capacidade é necessária no momento."
        )
    return recomendacoes


class RelatorioPreditivoPDF(FPDF):
    def __init__(self, emitido_em: str, janela_cpu: int, janela_ram: int):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.emitido_em = emitido_em
        self.janela_cpu = janela_cpu
        self.janela_ram = janela_ram
        self.set_auto_page_break(auto=True, margin=14)

    def header(self):
        self.set_fill_color(11, 17, 32)
        self.rect(0, 0, 210, 24, style="F")
        self.set_fill_color(104, 221, 168)
        self.rect(0, 24, 210, 1.2, style="F")

        self.set_xy(12, 5.5)
        self.set_font("Helvetica", "B", 13)
        self.set_text_color(248, 250, 252)
        self.cell(125, 6, "LOW LATENCY - Relatório Preditivo de Saturação", ln=0)

        self.set_font("Helvetica", "", 8.5)
        self.set_text_color(148, 163, 184)
        self.cell(61, 6, f"Emitido em: {self.emitido_em} (BRT)", align="R", ln=1)

        self.set_x(12)
        self.set_font("Helvetica", "", 8.5)
        self.set_text_color(104, 221, 168)
        self.cell(
            186,
            5,
            f"Ambiente B3 | Regressão Linear OLS | Janelas: CPU {self.janela_cpu} min | RAM {self.janela_ram} min",
            ln=1,
        )
        self.ln(6)

    def footer(self):
        self.set_y(-11)
        self.set_font("Helvetica", "I", 7.5)
        self.set_text_color(100, 116, 139)
        self.cell(0, 6, f"Low Latency SRE - Monitoramento Preditivo (CPU & RAM) | Página {self.page_no()}", align="C")


def construir_pdf(
    relatorios: List[RelatorioServidor],
    emitido_em: str,
    janela_cpu: int,
    janela_ram: int,
    caminho_saida: Path,
) -> Path:
    pdf = RelatorioPreditivoPDF(emitido_em=emitido_em, janela_cpu=janela_cpu, janela_ram=janela_ram)
    pdf.add_page()

    total_servidores = len(relatorios)
    em_risco = [r for r in relatorios if r.status_geral in ("CRÍTICO", "ALERTA")]
    mais_critico = (
        max(
            relatorios,
            key=lambda r: (
                prioridade_severidade(r.status_geral),
                max(r.cpu.uso_atual, r.ram.uso_atual),
            ),
        )
        if relatorios
        else None
    )

    status_frota = "ESTÁVEL"
    cor_status_frota = (5, 150, 105)
    if any(r.status_geral == "CRÍTICO" for r in relatorios):
        status_frota = "CRÍTICO"
        cor_status_frota = (220, 38, 38)
    elif any(r.status_geral == "ALERTA" for r in relatorios):
        status_frota = "ALERTA"
        cor_status_frota = (217, 119, 6)

    # 1. Resumo Executivo da Frota
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 6, "1. Resumo Executivo da Frota", ln=1)
    pdf.ln(1)

    cards = [
        ("SERVIDORES ATIVOS", f"{total_servidores} servidores", (15, 23, 42)),
        ("NÓS EM RISCO PREDITIVO", f"{len(em_risco)} de {total_servidores}", (217, 119, 6) if em_risco else (5, 150, 105)),
        ("NÓ MAIS EXIGIDO", mais_critico.hostname if mais_critico else "N/A", (15, 23, 42)),
        ("STATUS GERAL", status_frota, cor_status_frota),
    ]

    y_cards = pdf.get_y()
    largura_card = 44.5
    espaco = 2.6
    for idx, (titulo_card, valor_card, cor_valor) in enumerate(cards):
        x_card = 12 + idx * (largura_card + espaco)
        pdf.set_fill_color(248, 250, 252)
        pdf.set_draw_color(203, 213, 225)
        pdf.rect(x_card, y_cards, largura_card, 17, style="DF")

        pdf.set_xy(x_card + 2.5, y_cards + 2.5)
        pdf.set_font("Helvetica", "B", 6.8)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(largura_card - 5, 4, titulo_card, ln=1)

        pdf.set_x(x_card + 2.5)
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.set_text_color(*cor_valor)
        pdf.cell(largura_card - 5, 7, valor_card[:22], ln=1)

    pdf.set_y(y_cards + 21)

    # 2. Tabela Consolidada por Servidor
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 6, "2. Matriz Consolidada de Regressão Preditiva por Servidor", ln=1)
    pdf.ln(1)

    colunas = [
        ("Servidor", 34),
        ("Status", 16),
        ("CPU Atual", 16),
        ("Taxa CPU", 18),
        ("Runway CPU", 21),
        ("R² CPU", 12),
        ("RAM Atual", 16),
        ("Taxa RAM", 18),
        ("Runway RAM", 23),
        ("R² RAM", 12),
    ]

    pdf.set_fill_color(15, 23, 42)
    pdf.set_text_color(248, 250, 252)
    pdf.set_font("Helvetica", "B", 7.0)
    for nome_col, larg in colunas:
        pdf.cell(larg, 7, nome_col, border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_font("Helvetica", "", 7.0)
    for idx, srv in enumerate(relatorios):
        fill = idx % 2 == 1
        pdf.set_fill_color(248, 250, 252) if fill else pdf.set_fill_color(255, 255, 255)
        pdf.set_text_color(15, 23, 42)

        pdf.cell(34, 6.5, f" {srv.hostname[:20]}", border=1, align="L", fill=fill)

        if srv.status_geral == "CRÍTICO":
            pdf.set_text_color(220, 38, 38)
        elif srv.status_geral == "ALERTA":
            pdf.set_text_color(217, 119, 6)
        else:
            pdf.set_text_color(5, 150, 105)
        pdf.set_font("Helvetica", "B", 7.0)
        pdf.cell(16, 6.5, srv.status_geral, border=1, align="C", fill=fill)

        pdf.set_font("Helvetica", "", 7.0)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(16, 6.5, f"{srv.cpu.uso_atual:.1f}%", border=1, align="R", fill=fill)
        pdf.cell(18, 6.5, f"{srv.cpu.inclinacao_min:+.3f}%/m", border=1, align="R", fill=fill)
        pdf.cell(21, 6.5, srv.cpu.runway_texto, border=1, align="C", fill=fill)
        pdf.cell(12, 6.5, f"{srv.cpu.r2:.2f}", border=1, align="C", fill=fill)

        pdf.cell(16, 6.5, f"{srv.ram.uso_atual:.1f}%", border=1, align="R", fill=fill)
        pdf.cell(18, 6.5, f"{srv.ram.inclinacao_min:+.3f}%/m", border=1, align="R", fill=fill)
        pdf.cell(23, 6.5, srv.ram.runway_texto, border=1, align="C", fill=fill)
        pdf.cell(12, 6.5, f"{srv.ram.r2:.2f}", border=1, align="C", fill=fill)
        pdf.ln()

    pdf.ln(5)

    # 3. Gráficos de Projeção por Servidor
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 6, "3. Curvas Históricas e Projeção Linear (CPU & RAM)", ln=1)
    pdf.ln(1)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        for srv in relatorios:
            if pdf.get_y() > 215:
                pdf.add_page()

            pdf.set_font("Helvetica", "B", 8.5)
            pdf.set_text_color(30, 41, 59)
            pdf.cell(
                0,
                5,
                f"Servidor: {srv.hostname} (ID #{srv.id_servidor}) - Amostras: CPU={srv.cpu.amostras} | RAM={srv.ram.amostras}",
                ln=1,
            )

            img_path = gerar_grafico_servidor(srv, tmp_path)
            pdf.image(str(img_path), x=12, w=186)
            pdf.ln(3)

    # 4. Diagnóstico e Recomendações Acionáveis
    if pdf.get_y() > 235:
        pdf.add_page()

    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 6, "4. Diagnóstico SRE e Recomendações Acionáveis", ln=1)
    pdf.ln(1)

    recomendacoes = gerar_recomendacoes(relatorios)
    pdf.set_fill_color(241, 245, 249)
    pdf.set_draw_color(203, 213, 225)
    pdf.set_font("Helvetica", "", 8.0)
    pdf.set_text_color(30, 41, 59)

    for rec in recomendacoes:
        pdf.multi_cell(186, 5.2, f"- {rec}", border="L", fill=True)
        pdf.ln(1.2)

    caminho_saida.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(caminho_saida))
    return caminho_saida


def montar_blocks_slack(
    relatorios: List[RelatorioServidor],
    emitido_em: str,
    janela_cpu: int,
    janela_ram: int,
    url_download_pdf: Optional[str] = None,
) -> list:
    em_risco = [r for r in relatorios if r.status_geral in ("CRÍTICO", "ALERTA")]
    status_emoji = (
        ":red_circle:"
        if any(r.status_geral == "CRÍTICO" for r in relatorios)
        else (":large_yellow_circle:" if em_risco else ":large_green_circle:")
    )

    linhas_servidores = []
    for srv in relatorios:
        icone = (
            ":rotating_light:"
            if srv.status_geral == "CRÍTICO"
            else (":warning:" if srv.status_geral == "ALERTA" else ":white_check_mark:")
        )
        linhas_servidores.append(
            f"{icone} *{srv.hostname}* (`{srv.status_geral}`)\n"
            f"      • *CPU ({janela_cpu}m):* `{srv.cpu.uso_atual:.1f}%` | Taxa: `{srv.cpu.inclinacao_min:+.3f}%/m` | "
            f"Runway: *{srv.cpu.runway_texto}* (R² `{srv.cpu.r2:.2f}`)\n"
            f"      • *RAM ({janela_ram}m):* `{srv.ram.uso_atual:.1f}%` | Taxa: `{srv.ram.inclinacao_min:+.3f}%/m` | "
            f"Runway: *{srv.ram.runway_texto}* (R² `{srv.ram.r2:.2f}`)"
        )

    recomendacoes = gerar_recomendacoes(relatorios)
    texto_recs = "\n".join(f"• {rec}" for rec in recomendacoes)

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": "📊 Low Latency — Relatório Preditivo de Saturação",
                "emoji": True,
            },
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Status Geral:*\n{status_emoji} {len(em_risco)}/{len(relatorios)} servidores em risco"},
                {"type": "mrkdwn", "text": f"*Emissão (BRT):*\n{emitido_em}"},
                {"type": "mrkdwn", "text": f"*Janelas OLS:*\nCPU `{janela_cpu}m` • RAM `{janela_ram}m`"},
                {"type": "mrkdwn", "text": f"*Nós Monitorados:*\n{len(relatorios)} servidores ativos"},
            ],
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*Detalhamento por Servidor:*\n"
                + ("\n".join(linhas_servidores) if linhas_servidores else "_Nenhum servidor ativo encontrado._"),
            },
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Diagnóstico SRE & Ações Recomendadas:*\n{texto_recs}",
            },
        },
    ]

    if url_download_pdf:
        blocks.append(
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "📄 Baixar Relatório PDF", "emoji": True},
                        "style": "primary",
                        "url": url_download_pdf,
                    }
                ],
            }
        )

    return blocks


def enviar_para_slack(
    relatorios: List[RelatorioServidor],
    caminho_pdf: Path,
    emitido_em: str,
    janela_cpu: int,
    janela_ram: int,
) -> None:
    webhook_url = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    url_publica = os.getenv("URL_PUBLICA", "").strip().rstrip("/")
    bot_token = os.getenv("SLACK_BOT_TOKEN", "").strip()
    channel_id = os.getenv("SLACK_CHANNEL_ID", "").strip()

    em_risco = [r for r in relatorios if r.status_geral in ("CRÍTICO", "ALERTA")]
    texto_fallback = (
        f"Relatório Preditivo Low Latency ({emitido_em}) - "
        f"{len(em_risco)}/{len(relatorios)} servidores em risco"
    )

    # Opção A: Upload nativo do PDF no canal via Slack Web API (se SLACK_BOT_TOKEN e SLACK_CHANNEL_ID estiverem no .env)
    if bot_token and channel_id:
        headers_auth = {"Authorization": f"Bearer {bot_token}"}
        blocks = montar_blocks_slack(relatorios, emitido_em, janela_cpu, janela_ram)

        resp_msg = requests.post(
            "https://slack.com/api/chat.postMessage",
            headers={**headers_auth, "Content-Type": "application/json; charset=utf-8"},
            json={"channel": channel_id, "text": texto_fallback, "blocks": blocks},
            timeout=20,
        )
        dados_msg = resp_msg.json()
        if not dados_msg.get("ok"):
            raise RuntimeError(f"Erro ao enviar mensagem Block Kit no Slack: {dados_msg.get('error')}")

        pdf_bytes = caminho_pdf.read_bytes()
        resp_url = requests.post(
            "https://slack.com/api/files.getUploadURLExternal",
            headers=headers_auth,
            data={"filename": caminho_pdf.name, "length": len(pdf_bytes)},
            timeout=20,
        )
        dados_url = resp_url.json()
        if not dados_url.get("ok"):
            raise RuntimeError(f"Erro em files.getUploadURLExternal: {dados_url.get('error')}")

        resp_bin = requests.post(
            dados_url["upload_url"],
            files={"file": (caminho_pdf.name, pdf_bytes, "application/pdf")},
            timeout=30,
        )
        if resp_bin.status_code != 200:
            raise RuntimeError(f"Falha no upload binário do PDF (HTTP {resp_bin.status_code})")

        resp_complete = requests.post(
            "https://slack.com/api/files.completeUploadExternal",
            headers={**headers_auth, "Content-Type": "application/json; charset=utf-8"},
            json={
                "files": [{"id": dados_url["file_id"], "title": f"Relatório Preditivo Low Latency ({emitido_em})"}],
                "channel_id": channel_id,
                "initial_comment": "📄 Versão executiva completa em PDF disponível para download acima.",
            },
            timeout=20,
        )
        dados_complete = resp_complete.json()
        if not dados_complete.get("ok"):
            raise RuntimeError(f"Erro em files.completeUploadExternal: {dados_complete.get('error')}")
        return

    # Opção B: Padrão do .env.example do grupo (SLACK_WEBHOOK_URL + URL_PUBLICA opcional para botão de download)
    if webhook_url:
        url_download = None
        if url_publica:
            pasta_publica = Path(__file__).resolve().parent.parent.parent / "public" / "relatorios"
            pasta_publica.mkdir(parents=True, exist_ok=True)
            shutil.copy2(caminho_pdf, pasta_publica / caminho_pdf.name)
            url_download = f"{url_publica}/relatorios/{caminho_pdf.name}"

        blocks = montar_blocks_slack(
            relatorios=relatorios,
            emitido_em=emitido_em,
            janela_cpu=janela_cpu,
            janela_ram=janela_ram,
            url_download_pdf=url_download,
        )

        resp_wh = requests.post(
            webhook_url,
            headers={"Content-Type": "application/json; charset=utf-8"},
            json={"text": texto_fallback, "blocks": blocks},
            timeout=20,
        )
        if resp_wh.status_code != 200:
            raise RuntimeError(f"Falha ao enviar para SLACK_WEBHOOK_URL (HTTP {resp_wh.status_code}): {resp_wh.text}")
        return

    raise RuntimeError(
        "Nenhuma credencial do Slack configurada no .env. "
        "Preencha SLACK_WEBHOOK_URL (padrão do projeto) ou SLACK_BOT_TOKEN + SLACK_CHANNEL_ID, "
        "ou execute com --sem-slack."
    )


def parse_args():
    parser = argparse.ArgumentParser(
        description="Gera relatório preditivo de saturação (CPU & RAM) em PDF e envia no Slack."
    )
    parser.add_argument(
        "--sem-slack",
        action="store_true",
        help="Gera apenas o arquivo PDF local sem enviar mensagem ao Slack.",
    )
    parser.add_argument(
        "--janela-cpu",
        type=int,
        default=15,
        help="Janela de análise de CPU em minutos (padrão: 15).",
    )
    parser.add_argument(
        "--janela-ram",
        type=int,
        default=180,
        help="Janela de análise de RAM em minutos (padrão: 180).",
    )
    parser.add_argument(
        "--empresa",
        type=int,
        default=None,
        help="ID da empresa (sobrescreve FK_EMPRESA do .env).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    carregar_ambiente()

    fk_empresa = args.empresa if args.empresa is not None else int(os.getenv("FK_EMPRESA", "1").strip() or "1")
    agora_brt = datetime.now(TZ_BRT)
    emitido_em = agora_brt.strftime("%d/%m/%Y %H:%M:%S")
    nome_arquivo = f"relatorio_preditivo_{agora_brt.strftime('%Y%m%d_%H%M')}.pdf"
    caminho_saida = Path(__file__).resolve().parent / "output" / nome_arquivo

    print(f"[Low Latency] Iniciando geração do relatório preditivo ({emitido_em}) | Empresa #{fk_empresa}...")

    conexao = None
    try:
        conexao = conectar_banco()
        cursor = conexao.cursor(dictionary=True)

        servidores = buscar_servidores_ativos(cursor, fk_empresa)
        if not servidores:
            print(f"[Aviso] Nenhum servidor ativo com monitoramento de CPU/RAM encontrado para FK_EMPRESA={fk_empresa}.")
            return 1

        relatorios: List[RelatorioServidor] = []
        for srv in servidores:
            id_srv = srv["id_servidor"]
            hostname = srv["hostname"]

            pontos_cpu = buscar_leituras_cpu(cursor, id_srv, args.janela_cpu)
            pontos_ram = buscar_leituras_ram(cursor, id_srv, args.janela_ram)

            analise_cpu = analisar_componente("CPU", args.janela_cpu, pontos_cpu, agora_brt)
            analise_ram = analisar_componente("RAM", args.janela_ram, pontos_ram, agora_brt)

            status_geral = max(
                [analise_cpu.severidade, analise_ram.severidade],
                key=prioridade_severidade,
            )

            relatorios.append(
                RelatorioServidor(
                    id_servidor=id_srv,
                    hostname=hostname,
                    fk_empresa=srv["fk_empresa"],
                    cpu=analise_cpu,
                    ram=analise_ram,
                    status_geral=status_geral,
                )
            )
            print(
                f"  -> {hostname}: Status={status_geral} | "
                f"CPU={analise_cpu.uso_atual:.1f}% ({analise_cpu.runway_texto}) | "
                f"RAM={analise_ram.uso_atual:.1f}% ({analise_ram.runway_texto})"
            )

        pdf_gerado = construir_pdf(
            relatorios=relatorios,
            emitido_em=emitido_em,
            janela_cpu=args.janela_cpu,
            janela_ram=args.janela_ram,
            caminho_saida=caminho_saida,
        )
        print(f"[OK] PDF gerado com sucesso em: {pdf_gerado}")

        if not args.sem_slack:
            print("[Low Latency] Enviando relatório estruturado para o Slack...")
            enviar_para_slack(
                relatorios=relatorios,
                caminho_pdf=pdf_gerado,
                emitido_em=emitido_em,
                janela_cpu=args.janela_cpu,
                janela_ram=args.janela_ram,
            )
            print("[OK] Relatório publicado no canal do Slack!")
        else:
            print("[Info] Envio ao Slack ignorado (--sem-slack ativo).")

        return 0

    except mysql.connector.Error as err:
        print(f"[Erro MySQL] Falha ao consultar o banco de dados: {err}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"[Erro] Falha na execução do relatório preditivo: {exc}", file=sys.stderr)
        return 3
    finally:
        if conexao and conexao.is_connected():
            conexao.close()


if __name__ == "__main__":
    sys.exit(main())