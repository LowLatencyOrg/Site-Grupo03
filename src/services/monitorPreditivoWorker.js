const dashboardPreditivaModel = require("../models/dashboardPreditivaModel");
const { gerarAnaliseServidor } = require("../controllers/dashboardPreditivaController");

const INTERVALO_WORKER_MS = 15 * 1000;
const COOLDOWN_ALERTA_MS = 20 * 60 * 1000; 
const CONFIRMACOES_CPU_NECESSARIAS = 2; 
const ultimoDisparoMap = new Map();
const confirmacoesCpuMap = new Map();
let workerIniciado = false;
let cicloEmExecucao = false;

function podeNotificar(idServidor, componente) {
    const chave = `${idServidor}:${componente}`;
    const agora = Date.now();
    const ultimo = ultimoDisparoMap.get(chave) || 0;

    if (agora - ultimo >= COOLDOWN_ALERTA_MS) {
        ultimoDisparoMap.set(chave, agora);
        return true;
    }
    return false;
}

function formatarHoraBrasilia() {
    return new Date().toLocaleTimeString("pt-BR", {
        timeZone: "America/Sao_Paulo",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit"
    });
}

function mapearNomeServidorJira(hostname) {
    const nomeLower = String(hostname || "").toLowerCase();
    if (nomeLower.includes("matching")) {
        return "Matching Engine";
    }
    if (nomeLower.includes("market")) {
        return "Market Data";
    }
    return hostname;
}

async function enviarWebhookSlack(mensagemTexto) {
    const webhookUrl = process.env.SLACK_WEBHOOK_URL;
    if (!webhookUrl) {
        return;
    }

    try {
        const resposta = await fetch(webhookUrl, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text: mensagemTexto })
        });
        if (!resposta.ok) {
            console.warn(`[Preditiva Worker] Slack retornou HTTP ${resposta.status}`);
        }
    } catch (erro) {
        console.error("[Preditiva Worker] Erro ao enviar Webhook Slack:", erro.message);
    }
}

async function abrirTicketJiraAutomatico(payloadJira) {
    const host = process.env.APP_HOST || "127.0.0.1";
    const porta = process.env.APP_PORT || 3333;
    const hostDestino = host === "0.0.0.0" ? "127.0.0.1" : host;
    const url = `http://${hostDestino}:${porta}/api/jira/chamados`;

    try {
        const resposta = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payloadJira)
        });
        if (!resposta.ok) {
            const textoErro = await resposta.text();
            console.warn(`[Preditiva Worker] Jira retornou HTTP ${resposta.status}: ${textoErro}`);
        } else {
            const dados = await resposta.json();
            console.log(`[Preditiva Worker] Ticket Jira criado: ${dados.chave || "OK"}`);
        }
    } catch (erro) {
        console.error("[Preditiva Worker] Erro ao integrar com Jira:", erro.message);
    }
}

async function dispararNotificacoesPreditivas(servidor, componente, previsao) {
    if (!podeNotificar(servidor.id_servidor, componente)) {
        return;
    }

    const hora = formatarHoraBrasilia();
    const sevLabel = previsao.severidade === "critico" ? "CRITICO" : "ALERTA";
    const tituloDb = `[PRED-${sevLabel}] ${componente} Srv#${servidor.id_servidor}`;
    const conteudoDb = `${previsao.usoAtual}% | RW: ${previsao.runwayTexto} (${hora})`;
    await dashboardPreditivaModel.registrarAlertaSlack(
        tituloDb,
        conteudoDb,
        "#low-latency",
        servidor.fk_empresa
    );

    const textoSlack =
        `*[PREDITIVO - ${sevLabel}] Saturação Iminente — ${servidor.hostname} (#${servidor.id_servidor})*\n` +
        `*Componente:* ${componente}\n` +
        `*Uso Atual:* \`${previsao.usoAtual}%\`\n` +
        `*Taxa de Crescimento:* \`+${previsao.inclinacaoPorMinuto}%/min\` (R² = ${previsao.r2}$)\n` +
        `*Runway Estimado até 100%:* \`${previsao.runwayTexto}\`\n` +
        `*Horário (BRT):* ${hora}`;

    await enviarWebhookSlack(textoSlack);

    await abrirTicketJiraAutomatico({
        servidor: mapearNomeServidorJira(servidor.hostname),
        componente: componente,
        severidade: previsao.severidade === "critico" ? "Critica" : "Alta",
        titulo: `[Preditivo] ${componente} atingirá 100% em ${previsao.runwayTexto} (${servidor.hostname})`,
        descricao:
            `Alerta gerado automaticamente pelo Motor Preditivo (Regressão Linear).\n` +
            `Servidor: ${servidor.hostname} (ID #${servidor.id_servidor})\n` +
            `Componente: ${componente}\n` +
            `Uso atual: ${previsao.usoAtual}%\n` +
            `Inclinação da reta: +${previsao.inclinacaoPorMinuto}%/min (R² = ${previsao.r2})\n` +
            `Tempo restante estimado (Runway): ${previsao.runwayTexto}`
    });
}

async function executarCicloMonitoramento() {
    if (cicloEmExecucao) {
        return;
    }
    cicloEmExecucao = true;

    try {
        const servidores = await dashboardPreditivaModel.listarTodosServidoresAtivos();
        if (!servidores || servidores.length === 0) {
            return;
        }

        for (const srv of servidores) {
            const analise = await gerarAnaliseServidor(srv.id_servidor, 180);
            if (!analise) {
                continue;
            }

            if (analise.cpu.emAlertaPreditivo) {
                const atual = (confirmacoesCpuMap.get(srv.id_servidor) || 0) + 1;
                confirmacoesCpuMap.set(srv.id_servidor, atual);

                if (atual >= CONFIRMACOES_CPU_NECESSARIAS) {
                    await dispararNotificacoesPreditivas(srv, "CPU", analise.cpu);
                }
            } else {
                confirmacoesCpuMap.set(srv.id_servidor, 0);
            }

            if (analise.ram.emAlertaPreditivo) {
                await dispararNotificacoesPreditivas(srv, "RAM", analise.ram);
            }
        }
    } catch (erro) {
        console.error("[Preditiva Worker] Falha no ciclo em segundo plano:", erro.message);
    } finally {
        cicloEmExecucao = false;
    }
}

function iniciarMonitorPreditivo() {
    if (workerIniciado) {
        return;
    }
    workerIniciado = true;

    console.log("[Preditiva Worker] Monitoramento preditivo em segundo plano ativo (ciclo 15s).");
    setTimeout(executarCicloMonitoramento, 5000);
    setInterval(executarCicloMonitoramento, INTERVALO_WORKER_MS);
}

module.exports = {
    iniciarMonitorPreditivo,
    executarCicloMonitoramento
};