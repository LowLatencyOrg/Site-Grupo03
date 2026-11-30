"""
Relatório LowLatency - resumo das métricas, alertas e anomalias por servidor.
Envia por Slack (webhook) e/ou e-mail (SMTP). Configuração no arquivo .env.

Uso:
    python relatorio.py                 # últimas 24h, canais definidos no .env
    python relatorio.py --horas 168     # última semana
    python relatorio.py --canal slack   # força só Slack (slack | email | ambos)
    python relatorio.py --so-mostrar    # só imprime no terminal, não envia
"""
import argparse
import os
import smtplib
from datetime import datetime
from email.message import EmailMessage

import requests
from dotenv import load_dotenv
from mysql.connector import connection

load_dotenv()

# ---------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------
SQL_RESUMO = """
    SELECT s.hostname, c.nome, m.descricao, u.descricao,
           COUNT(*), AVG(l.valor), MIN(l.valor), MAX(l.valor),
           SUM(l.fk_alerta = 2), SUM(l.fk_alerta = 3)
    FROM leitura l
    JOIN servidor s       ON s.id_servidor   = l.fk_servidor
    JOIN componente c     ON c.id_componente = l.fk_componente
    JOIN metrica m        ON m.id_metrica    = l.fk_metrica
    JOIN unidade_medida u ON u.id_unidade    = l.fk_unidade_medida
    WHERE s.fk_empresa = %s
      AND l.dia_hora >= NOW() - INTERVAL %s HOUR
    GROUP BY s.hostname, c.nome, m.descricao, u.descricao
    ORDER BY s.hostname, c.nome, m.descricao
"""

# Anomalias: leituras do período com |z| > 3 em relação ao "normal"
# dos 7 dias anteriores (mesma lógica da dashboard de Detecção de Anomalias)
SQL_ANOMALIAS = """
    SELECT s.hostname, c.nome, m.descricao, COUNT(*)
    FROM leitura l
    JOIN (
        SELECT fk_servidor, fk_componente, fk_metrica,
               AVG(valor) AS media, STDDEV_SAMP(valor) AS desvio
        FROM leitura
        WHERE dia_hora <  NOW() - INTERVAL %s HOUR
          AND dia_hora >= NOW() - INTERVAL %s HOUR - INTERVAL 7 DAY
        GROUP BY fk_servidor, fk_componente, fk_metrica
    ) b ON b.fk_servidor = l.fk_servidor
       AND b.fk_componente = l.fk_componente
       AND b.fk_metrica = l.fk_metrica
    JOIN servidor s   ON s.id_servidor   = l.fk_servidor
    JOIN componente c ON c.id_componente = l.fk_componente
    JOIN metrica m    ON m.id_metrica    = l.fk_metrica
    WHERE s.fk_empresa = %s
      AND l.dia_hora >= NOW() - INTERVAL %s HOUR
      AND b.desvio > 0
      AND ABS((l.valor - b.media) / b.desvio) > 3
    GROUP BY s.hostname, c.nome, m.descricao
"""

SQL_ULTIMOS_CRITICOS = """
    SELECT l.dia_hora, s.hostname, c.nome, m.descricao, l.valor, u.descricao
    FROM leitura l
    JOIN servidor s       ON s.id_servidor   = l.fk_servidor
    JOIN componente c     ON c.id_componente = l.fk_componente
    JOIN metrica m        ON m.id_metrica    = l.fk_metrica
    JOIN unidade_medida u ON u.id_unidade    = l.fk_unidade_medida
    WHERE s.fk_empresa = %s
      AND l.fk_alerta = 3
      AND l.dia_hora >= NOW() - INTERVAL %s HOUR
    ORDER BY l.dia_hora DESC
    LIMIT 5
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
        cursor.execute(SQL_RESUMO, (fk_empresa, horas))
        resumo = cursor.fetchall()

        cursor.execute(SQL_ANOMALIAS, (horas, horas, fk_empresa, horas))
        anomalias = {(h, c, m): qtd for h, c, m, qtd in cursor.fetchall()}

        cursor.execute(SQL_ULTIMOS_CRITICOS, (fk_empresa, horas))
        criticos = cursor.fetchall()
    finally:
        cursor.close()
        db.close()

    return {"resumo": resumo, "anomalias": anomalias, "criticos": criticos}


# ---------------------------------------------------------------------------
# Montagem do texto
# ---------------------------------------------------------------------------
def montar_relatorio(dados: dict, horas: int) -> tuple[str, str]:
    agora = datetime.now().strftime("%d/%m/%Y %H:%M")
    titulo = f"Relatório LowLatency - últimas {horas}h ({agora})"

    if not dados["resumo"]:
        return titulo, f"{titulo}\n\nNenhuma leitura encontrada no período."

    total_alertas = sum(int(r[8] or 0) for r in dados["resumo"])
    total_criticos = sum(int(r[9] or 0) for r in dados["resumo"])
    total_anomalias = sum(dados["anomalias"].values())

    linhas = [
        titulo,
        "=" * len(titulo),
        f"Alertas: {total_alertas} | Críticos: {total_criticos} | Anomalias (|z|>3): {total_anomalias}",
    ]

    servidor_atual = None
    for host, comp, met, unid, qtd, media, minimo, maximo, alertas, crit in dados["resumo"]:
        if host != servidor_atual:
            servidor_atual = host
            linhas += ["", f"Servidor: {host}",
                       f"  {'Componente/Métrica':<34}{'Média':>9}{'Mín':>9}{'Máx':>9}{'Alert':>7}{'Crít':>6}{'Anom':>6}"]
        anom = dados["anomalias"].get((host, comp, met), 0)
        nome = f"{comp.upper()} {met}"[:33]
        linhas.append(
            f"  {nome:<34}{float(media):>9.2f}{float(minimo):>9.2f}{float(maximo):>9.2f}"
            f"{int(alertas or 0):>7}{int(crit or 0):>6}{anom:>6}"
        )

    if dados["criticos"]:
        linhas += ["", "Últimas leituras críticas:"]
        for dia_hora, host, comp, met, valor, unid in dados["criticos"]:
            linhas.append(f"  {dia_hora:%d/%m %H:%M}  {host}  {comp.upper()} {met}: {float(valor):.2f} {unid}")

    return titulo, "\n".join(linhas)


# ---------------------------------------------------------------------------
# Envio
# ---------------------------------------------------------------------------
def enviar_slack(titulo: str, texto: str) -> None:
    url = os.getenv("SLACK_WEBHOOK_URL")
    if not url:
        print("[AVISO] SLACK_WEBHOOK_URL não configurada no .env")
        return
    # ``` deixa a tabela alinhada (fonte monoespaçada) no Slack
    payload = {"text": f"```{texto}```"}
    resp = requests.post(url, json=payload, timeout=10)
    resp.raise_for_status()
    print("[OK] Relatório enviado ao Slack")


def enviar_email(titulo: str, texto: str) -> None:
    destinos = os.getenv("EMAIL_DESTINO")
    if not destinos:
        print("[AVISO] EMAIL_DESTINO não configurado no .env")
        return

    msg = EmailMessage()
    msg["Subject"] = titulo
    msg["From"] = os.getenv("SMTP_USER")
    msg["To"] = destinos  # pode ser vários, separados por vírgula
    msg.set_content(texto)
    msg.add_alternative(f"<pre style='font-family:monospace'>{texto}</pre>", subtype="html")

    with smtplib.SMTP(os.getenv("SMTP_HOST", "smtp.gmail.com"), int(os.getenv("SMTP_PORT", "587"))) as smtp:
        smtp.starttls()
        smtp.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD"))
        smtp.send_message(msg)
    print(f"[OK] Relatório enviado por e-mail para {destinos}")


def main():
    parser = argparse.ArgumentParser(description="Relatório LowLatency")
    parser.add_argument("--horas", type=int, default=int(os.getenv("RELATORIO_HORAS", "24")))
    parser.add_argument("--empresa", type=int, default=int(os.getenv("FK_EMPRESA", "1")))
    parser.add_argument("--canal", choices=["slack", "email", "ambos"],
                        default=os.getenv("RELATORIO_CANAL", "slack"))
    parser.add_argument("--so-mostrar", action="store_true", help="só imprime, não envia")
    args = parser.parse_args()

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
