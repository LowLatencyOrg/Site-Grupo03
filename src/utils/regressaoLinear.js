const MINIMO_AMOSTRAS = 6;
const LIMITE_ESTAVEL_MINUTOS = 1440; // 24 horas

function formatarTempoRunway(minutos) {
    if (minutos === null || minutos === undefined || !Number.isFinite(minutos)) {
        return "Estável (> 24h)";
    }
    if (minutos <= 0) {
        return "Saturado (0 min)";
    }
    if (minutos < 60) {
        return `${Math.round(minutos)} min`;
    }
    const horas = Math.floor(minutos / 60);
    const minsRestantes = Math.round(minutos % 60);
    if (minsRestantes === 0) {
        return `${horas}h`;
    }
    return `${horas}h ${minsRestantes}m`;
}

function formatarHoraFutura(timestampBaseMs, minutosAdicionar) {
    const dataFutura = new Date(timestampBaseMs + minutosAdicionar * 60 * 1000);
    return dataFutura.toLocaleTimeString("pt-BR", {
        timeZone: "America/Sao_Paulo",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit"
    });
}

/**
 * @param {Array<{ timestampMs: number, label: string, valor: number }>} pontos
 * @param {Object} opcoes
 * @param {"cpu" | "ram"} opcoes.tipo
 * @param {number} opcoes.janelaMinutos
 */
function calcularPrevisaoSaturacao(pontos, opcoes) {
    const { tipo, janelaMinutos } = opcoes;

    if (!Array.isArray(pontos) || pontos.length < MINIMO_AMOSTRAS) {
        const ultimoPonto = pontos && pontos.length > 0 ? pontos[pontos.length - 1] : null;
        return {
            statusCalculo: "coletando",
            severidade: "normal",
            statusTexto: "Coletando histórico",
            amostras: pontos ? pontos.length : 0,
            minimoAmostras: MINIMO_AMOSTRAS,
            usoAtual: ultimoPonto ? Number(ultimoPonto.valor.toFixed(2)) : 0,
            inclinacaoPorMinuto: 0,
            intercepto: 0,
            r2: 0,
            estavel: true,
            runwayMinutos: null,
            runwayTexto: `Coletando (${pontos ? pontos.length : 0}/${MINIMO_AMOSTRAS})`,
            emAlertaPreditivo: false,
            historico: (pontos || []).map((p) => ({
                label: p.label,
                valor: Number(p.valor.toFixed(2))
            })),
            projecao: []
        };
    }

    const t0 = pontos[0].timestampMs;
    const seriesXY = pontos.map((p) => ({
        x: (p.timestampMs - t0) / 60000, // tempo decorrido em minutos
        y: Number(p.valor),
        label: p.label,
        timestampMs: p.timestampMs
    }));

    const n = seriesXY.length;
    let somaX = 0;
    let somaY = 0;
    let somaXY = 0;
    let somaX2 = 0;

    for (let i = 0; i < n; i++) {
        const { x, y } = seriesXY[i];
        somaX += x;
        somaY += y;
        somaXY += x * y;
        somaX2 += x * x;
    }

    const denominador = n * somaX2 - somaX * somaX;
    const m = denominador !== 0 ? (n * somaXY - somaX * somaY) / denominador : 0;
    const mediaX = somaX / n;
    const mediaY = somaY / n;
    const b = mediaY - m * mediaX;

    let ssTot = 0;
    let ssRes = 0;
    for (let i = 0; i < n; i++) {
        const { x, y } = seriesXY[i];
        const yEstimado = m * x + b;
        ssTot += Math.pow(y - mediaY, 2);
        ssRes += Math.pow(y - yEstimado, 2);
    }
    const r2 = ssTot > 0 ? Math.max(0, Math.min(1, 1 - ssRes / ssTot)) : 0;

    const ultimo = seriesXY[n - 1];
    const usoAtual = Number(ultimo.y.toFixed(2));
    const xAtual = ultimo.x;

    let runwayMinutos = null;
    let estavel = false;

    if (usoAtual >= 100) {
        runwayMinutos = 0;
        estavel = false;
    } else if (m <= 0.001) {
        estavel = true;
        runwayMinutos = null;
    } else {
        const x100 = (100 - b) / m;
        const restante = Math.max(0, x100 - xAtual);
        if (restante > LIMITE_ESTAVEL_MINUTOS) {
            estavel = true;
            runwayMinutos = null;
        } else {
            estavel = false;
            runwayMinutos = Number(restante.toFixed(1));
        }
    }

    let emAlertaPreditivo = false;
    let severidade = "normal";
    let statusTexto = "Estável";

    if (tipo === "cpu") {
        if (runwayMinutos !== null && runwayMinutos < 30 && usoAtual > 65) {
            emAlertaPreditivo = true;
            severidade = runwayMinutos < 15 ? "critico" : "alerta";
            statusTexto = runwayMinutos < 15 ? "Crítico" : "Alerta";
        } else if (usoAtual > 65 || (runwayMinutos !== null && runwayMinutos < 60)) {
            severidade = "alerta";
            statusTexto = "Atenção";
        }
    } else if (tipo === "ram") {
        if (runwayMinutos !== null && runwayMinutos < 120) {
            emAlertaPreditivo = true;
            severidade = runwayMinutos < 60 ? "critico" : "alerta";
            statusTexto = runwayMinutos < 60 ? "Crítico" : "Alerta";
        } else if (runwayMinutos !== null && runwayMinutos < 240) {
            severidade = "alerta";
            statusTexto = "Atenção";
        }
    }
    const projecao = [];
    const passosProjecao = 8;

    if (!estavel && runwayMinutos !== null && runwayMinutos > 0) {
        const horizontePlotagem = Math.min(runwayMinutos, janelaMinutos * 2);
        const passoMin = horizontePlotagem / passosProjecao;

        for (let step = 1; step <= passosProjecao; step++) {
            const deltaMin = passoMin * step;
            const xFuturo = xAtual + deltaMin;
            const yFuturo = Math.max(0, Math.min(100, m * xFuturo + b));
            projecao.push({
                label: formatarHoraFutura(ultimo.timestampMs, deltaMin),
                valor: Number(yFuturo.toFixed(2))
            });
            if (yFuturo >= 100) {
                break;
            }
        }
    } else {
        const horizonteEstavel = Math.max(2, janelaMinutos * 0.25);
        const passoMin = horizonteEstavel / 4;
        for (let step = 1; step <= 4; step++) {
            const deltaMin = passoMin * step;
            const xFuturo = xAtual + deltaMin;
            const yFuturo = Math.max(0, Math.min(100, m * xFuturo + b));
            projecao.push({
                label: formatarHoraFutura(ultimo.timestampMs, deltaMin),
                valor: Number(yFuturo.toFixed(2))
            });
        }
    }

    return {
        statusCalculo: "ok",
        severidade,
        statusTexto,
        amostras: n,
        minimoAmostras: MINIMO_AMOSTRAS,
        usoAtual,
        inclinacaoPorMinuto: Number(m.toFixed(4)),
        intercepto: Number(b.toFixed(4)),
        r2: Number(r2.toFixed(4)),
        estavel,
        runwayMinutos,
        runwayTexto: formatarTempoRunway(runwayMinutos),
        emAlertaPreditivo,
        historico: seriesXY.map((p) => ({
            label: p.label,
            valor: Number(p.y.toFixed(2))
        })),
        projecao
    };
}

module.exports = {
    calcularPrevisaoSaturacao,
    formatarTempoRunway
};