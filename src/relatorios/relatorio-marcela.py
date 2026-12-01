"""
Relatório LowLatency - Disponibilidade dos Servidores

Apresenta:
- Percentual de disponibilidade
- Tempo total indisponível
- Quantidade de interrupções
- MTTR (tempo médio de recuperação)
- Status atual dos servidores
- Últimas interrupções registradas

Envia por Slack e/ou e-mail.
Configuração no arquivo .env.

Uso:
python relatorio_disponibilidade.py
python relatorio_disponibilidade.py --horas 168
python relatorio_disponibilidade.py --canal slack
python relatorio_disponibilidade.py --canal email
python relatorio_disponibilidade.py --canal ambos
python relatorio_disponibilidade.py --so-mostrar
"""

import argparse
import os
import smtplib

from datetime import datetime, timedelta
from email.message import EmailMessage

import requests
from dotenv import load_dotenv
from mysql.connector import connection

load_dotenv()


# ---------------------------------------------------------
# CONSULTAS SQL
# ---------------------------------------------------------

SQL_RESUMO = """
SELECT
    s.hostname,

    COUNT(h.fk_servidor) AS ocorrencias,

    COALESCE(
        SUM(
            GREATEST(
                0,
                TIMESTAMPDIFF(
                    SECOND,
                    GREATEST(h.inicio_queda, %s),
                    LEAST(COALESCE(h.fim_queda, %s), %s)
                )
            )
        ), 0
    ) AS tempo_indisponivel,

    SUM(
        CASE
            WHEN h.fim_queda IS NOT NULL THEN 1
            ELSE 0
        END
    ) AS quedas_recuperadas,

    COALESCE(
        SUM(
            CASE
                WHEN h.fim_queda IS NOT NULL THEN
                    GREATEST(
                        0,
                        TIMESTAMPDIFF(
                            SECOND,
                            GREATEST(h.inicio_queda, %s),
                            LEAST(h.fim_queda, %s)
                        )
                    )
                ELSE 0
            END
        ), 0
    ) AS tempo_recuperacao

FROM servidor s

LEFT JOIN historico_disponibilidade h
    ON h.fk_servidor = s.id_servidor
    AND h.inicio_queda <= %s
    AND (
        h.fim_queda IS NULL
        OR h.fim_queda >= %s
    )

WHERE s.fk_empresa = %s

GROUP BY s.id_servidor, s.hostname
ORDER BY s.hostname
"""


SQL_ULTIMAS_QUEDAS = """
SELECT
    s.hostname,
    h.inicio_queda,
    h.fim_queda

FROM historico_disponibilidade h

JOIN servidor s
    ON s.id_servidor = h.fk_servidor

WHERE s.fk_empresa = %s
AND h.inicio_queda <= %s
AND (
    h.fim_queda IS NULL
    OR h.fim_queda >= %s
)

ORDER BY h.inicio_queda DESC
LIMIT 5
"""


SQL_STATUS_ATUAL = """
SELECT
    s.hostname,

    CASE
        WHEN EXISTS (
            SELECT 1
            FROM historico_disponibilidade h
            WHERE h.fk_servidor = s.id_servidor
            AND h.fim_queda IS NULL
        )
        THEN 'INDISPONÍVEL'
        ELSE 'DISPONÍVEL'
    END AS status

FROM servidor s

WHERE s.fk_empresa = %s

ORDER BY s.hostname
"""


# ---------------------------------------------------------
# CONEXÃO E BUSCA DOS DADOS
# ---------------------------------------------------------

def buscar_dados(fk_empresa: int, horas: int) -> dict:

    db = connection.MySQLConnection(
        host=os.getenv("DB_HOST"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER"),
        passwd=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME", "lowLatency")
    )

    cursor = db.cursor()

    try:
        agora = datetime.now()
        inicio = agora - timedelta(hours=horas)

        cursor.execute(SQL_RESUMO, (
            inicio, agora, agora,
            inicio, agora,
            agora, inicio,
            fk_empresa
        ))

        resumo = cursor.fetchall()

        cursor.execute(SQL_ULTIMAS_QUEDAS, (
            fk_empresa, agora, inicio
        ))

        quedas = cursor.fetchall()

        cursor.execute(SQL_STATUS_ATUAL, (fk_empresa,))

        status = cursor.fetchall()

    finally:
        cursor.close()
        db.close()

    return {
        "resumo": resumo,
        "quedas": quedas,
        "status": status,
        "inicio": inicio,
        "agora": agora
    }


# ---------------------------------------------------------
# FORMATAÇÃO DE TEMPO
# ---------------------------------------------------------

def formatar_tempo(segundos: int) -> str:

    segundos = int(segundos or 0)

    horas, resto = divmod(segundos, 3600)
    minutos, segundos = divmod(resto, 60)

    return f"{horas}h {minutos}min {segundos}s"


# ---------------------------------------------------------
# MONTAGEM DO RELATÓRIO
# ---------------------------------------------------------

def montar_relatorio(dados: dict, horas: int) -> tuple[str, str]:

    agora = dados["agora"].strftime("%d/%m/%Y %H:%M")

    titulo = f"LowLatency - Relatório de Disponibilidade ({agora})"

    periodo_segundos = horas * 3600

    linhas = [
        titulo,
        "=" * len(titulo),
        f"Período analisado: últimas {horas} horas",
        ""
    ]

    if not dados["resumo"]:
        return titulo, titulo + "\nNenhum servidor encontrado."

    total_servidores = len(dados["resumo"])

    disponiveis = sum(
        1 for _, status in dados["status"]
        if status == "DISPONÍVEL"
    )

    indisponiveis = total_servidores - disponiveis

    total_ocorrencias = sum(
        int(r[1] or 0) for r in dados["resumo"]
    )

    tempo_total = sum(
        int(r[2] or 0) for r in dados["resumo"]
    )

    disponibilidade_geral = (
        max(0, periodo_segundos * total_servidores - tempo_total)
        / (periodo_segundos * total_servidores)
    ) * 100

    linhas += [
        "RESUMO GERAL",
        "-" * 50,
        f"Servidores monitorados: {total_servidores}",
        f"Servidores disponíveis: {disponiveis}",
        f"Servidores indisponíveis: {indisponiveis}",
        f"Disponibilidade geral: {disponibilidade_geral:.2f}%",
        f"Total de interrupções: {total_ocorrencias}",
        f"Tempo total indisponível: {formatar_tempo(tempo_total)}",
        "",
        "DISPONIBILIDADE POR SERVIDOR",
        "-" * 70
    ]

    status_dict = dict(dados["status"])

    for (
        hostname,
        ocorrencias,
        tempo_indisponivel,
        quedas_recuperadas,
        tempo_recuperacao
    ) in dados["resumo"]:

        tempo_indisponivel = int(tempo_indisponivel or 0)
        ocorrencias = int(ocorrencias or 0)
        quedas_recuperadas = int(quedas_recuperadas or 0)
        tempo_recuperacao = int(tempo_recuperacao or 0)

        disponibilidade = (
            max(0, periodo_segundos - tempo_indisponivel)
            / periodo_segundos
        ) * 100

        mttr = (
            tempo_recuperacao / quedas_recuperadas
            if quedas_recuperadas > 0 else 0
        )

        status = status_dict.get(hostname, "SEM DADOS")

        linhas += [
            "",
            f"Servidor: {hostname}",
            f"Status atual: {status}",
            f"Disponibilidade: {disponibilidade:.2f}%",
            f"Interrupções: {ocorrencias}",
            f"Tempo indisponível: {formatar_tempo(tempo_indisponivel)}",
            f"MTTR: {formatar_tempo(mttr)}"
        ]

    if dados["quedas"]:

        linhas += [
            "",
            "ÚLTIMAS INTERRUPÇÕES",
            "-" * 70
        ]

        for hostname, inicio, fim in dados["quedas"]:

            inicio_formatado = inicio.strftime("%d/%m/%Y %H:%M:%S")

            if fim:
                fim_formatado = fim.strftime("%d/%m/%Y %H:%M:%S")
                duracao = formatar_tempo(
                    int((fim - inicio).total_seconds())
                )
                status = "Recuperado"
            else:
                fim_formatado = "Ainda indisponível"
                duracao = formatar_tempo(
                    int((dados["agora"] - inicio).total_seconds())
                )
                status = "Em andamento"

            linhas += [
                f"Servidor: {hostname}",
                f"Início: {inicio_formatado}",
                f"Recuperação: {fim_formatado}",
                f"Duração: {duracao}",
                f"Situação: {status}",
                ""
            ]

    else:
        linhas += [
            "",
            "Nenhuma interrupção registrada no período."
        ]

    return titulo, "\n".join(linhas)


# ---------------------------------------------------------
# ENVIO POR SLACK
# ---------------------------------------------------------

def enviar_slack(titulo: str, texto: str) -> None:

    url = os.getenv("SLACK_WEBHOOK_URL")

    if not url:
        print("[AVISO] SLACK_WEBHOOK_URL não configurada.")
        return

    payload = {
        "text": f"```{texto}```"
    }

    resposta = requests.post(
        url,
        json=payload,
        timeout=10
    )

    resposta.raise_for_status()

    print("[OK] Relatório enviado ao Slack.")


# ---------------------------------------------------------
# EXECUÇÃO PRINCIPAL
# ---------------------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description="Relatório de Disponibilidade LowLatency"
    )

    parser.add_argument(
        "--horas",
        type=int,
        default=int(os.getenv("RELATORIO_HORAS", "24"))
    )

    parser.add_argument(
        "--empresa",
        type=int,
        default=int(os.getenv("FK_EMPRESA", "1"))
    )

    parser.add_argument(
        "--canal",
        choices=["slack", "email", "ambos"],
        default=os.getenv("RELATORIO_CANAL", "slack")
    )

    parser.add_argument(
        "--so-mostrar",
        action="store_true",
        help="Exibe o relatório sem enviar."
    )

    args = parser.parse_args()

    if args.horas <= 0:
        parser.error("--horas precisa ser maior que zero.")

    dados = buscar_dados(args.empresa, args.horas)

    titulo, texto = montar_relatorio(dados, args.horas)

    print(texto)

    if args.so_mostrar:
        return

    if args.canal in ("slack", "ambos"):
        enviar_slack(titulo, texto)

    if args.canal in ("email", "ambos"):
        enviar_email(titulo, texto)


if __name__ == "__main__":
    main()
