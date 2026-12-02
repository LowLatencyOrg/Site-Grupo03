const dashboardPreditivaModel = require("../models/dashboardPreditivaModel");
const { calcularPrevisaoSaturacao } = require("../utils/regressaoLinear");

const JANELA_CPU_MINUTOS = 15;
const JANELA_RAM_PADRAO_MINUTOS = 180;

function normalizarJanelaRam(valorQuery) {
    const parsed = Number.parseInt(valorQuery, 10);
    if (Number.isInteger(parsed) && parsed >= 5 && parsed <= 720) {
        return parsed;
    }
    return JANELA_RAM_PADRAO_MINUTOS;
}

function extrairTaxaSubida(previsao) {
    if (!previsao || typeof previsao !== "object") {
        return 0;
    }

    const candidatos = [
        previsao.taxaSubida,
        previsao.taxaSubidaMin,
        previsao.inclinacaoPorMinuto,
        previsao.taxaPorMinuto,
        previsao.taxaCrescimento,
        previsao.taxaVariacao,
        previsao.inclinacao,
        previsao.slope,
        previsao.coeficienteAngular
    ];

    for (const valor of candidatos) {
        const num = Number(valor);
        if (Number.isFinite(num) && num !== 0) {
            return num;
        }
    }

    const usoAtual = Number(previsao.usoAtual);
    const runwayMinutos = Number(previsao.runwayMinutos);
    if (Number.isFinite(usoAtual) && Number.isFinite(runwayMinutos) && runwayMinutos > 0 && usoAtual < 100) {
        return (100 - usoAtual) / runwayMinutos;
    }

    for (const valor of candidatos) {
        const num = Number(valor);
        if (Number.isFinite(num)) {
            return num;
        }
    }

    return 0;
}

async function gerarAnaliseServidor(idServidor, janelaRamMinutos) {
    const [servidores, leiturasCpu, leiturasRam] = await Promise.all([
        dashboardPreditivaModel.buscarServidorPorId(idServidor),
        dashboardPreditivaModel.buscarLeiturasCpuJanela(idServidor, JANELA_CPU_MINUTOS),
        dashboardPreditivaModel.buscarLeiturasRamAgrupadas(idServidor, janelaRamMinutos)
    ]);

    if (!servidores || servidores.length === 0) {
        return null;
    }

    const servidor = servidores[0];

    const pontosCpu = (leiturasCpu || []).map((row) => ({
        timestampMs: new Date(row.dia_hora).getTime(),
        label: row.hora_label,
        valor: Number(row.valor)
    }));

    const pontosRam = (leiturasRam || []).map((row) => ({
        timestampMs: new Date(row.minuto_iso).getTime(),
        label: row.hora_label,
        valor: Number(row.valor_medio)
    }));

    const previsaoCpu = calcularPrevisaoSaturacao(pontosCpu, {
        tipo: "cpu",
        janelaMinutos: JANELA_CPU_MINUTOS
    });

    const previsaoRam = calcularPrevisaoSaturacao(pontosRam, {
        tipo: "ram",
        janelaMinutos: janelaRamMinutos
    });

    const taxaCpu = extrairTaxaSubida(previsaoCpu);
    const taxaRam = extrairTaxaSubida(previsaoRam);

    const alertasRecentes = await dashboardPreditivaModel.listarAlertasRecentesSlack(
        servidor.fk_empresa,
        12
    );

    return {
        servidor: {
            id_servidor: servidor.id_servidor,
            hostname: servidor.hostname,
            fk_empresa: servidor.fk_empresa
        },
        configuracao: {
            janelaCpuMinutos: JANELA_CPU_MINUTOS,
            janelaRamMinutos,
            limiarCpuAlertaUso: 65,
            limiarCpuAlertaRunwayMin: 30,
            limiarRamAlertaRunwayMin: 120
        },
        cpu: {
            ...previsaoCpu,
            inclinacao: taxaCpu
        },
        ram: {
            ...previsaoRam,
            inclinacao: taxaRam
        },
        alertasRecentes: alertasRecentes || [],
        geradoEm: new Date().toISOString()
    };
}

async function listarServidores(req, res) {
    try {
        const { idUsuario } = req.params;
        const servidores = await dashboardPreditivaModel.listarServidoresPorUsuario(idUsuario);
        return res.status(200).json(servidores);
    } catch (erro) {
        console.error("[Preditiva] Erro ao listar servidores:", erro);
        return res.status(500).json({ erro: "Falha ao listar servidores ativos." });
    }
}

async function obterAnaliseServidor(req, res) {
    try {
        const { idServidor } = req.params;
        const janelaRam = normalizarJanelaRam(req.query.janelaRam);

        const analise = await gerarAnaliseServidor(idServidor, janelaRam);
        if (!analise) {
            return res.status(404).json({ erro: "Servidor não encontrado." });
        }

        return res.status(200).json(analise);
    } catch (erro) {
        console.error("[Preditiva] Erro ao gerar análise preditiva:", erro);
        return res.status(500).json({ erro: "Falha ao processar análise preditiva." });
    }
}

async function obterResumoEmpresa(req, res) {
    try {
        const { idUsuario } = req.params;
        const servidores = await dashboardPreditivaModel.listarServidoresPorUsuario(idUsuario);

        if (!servidores || servidores.length === 0) {
            return res.status(200).json({
                totalServidores: 0,
                emRisco: 0,
                statusGeral: "normal",
                destaque: null,
                detalhes: []
            });
        }

        const analises = await Promise.all(
            servidores.map((srv) =>
                gerarAnaliseServidor(srv.id_servidor, JANELA_RAM_PADRAO_MINUTOS)
            )
        );

        let emRisco = 0;
        let temCritico = false;
        let temAlerta = false;
        let destaque = null;

        const detalhes = analises
            .filter(Boolean)
            .map((a) => {
                const riscoCpu = Boolean(a.cpu.emAlertaPreditivo ?? a.cpu.emRisco);
                const riscoRam = Boolean(a.ram.emAlertaPreditivo ?? a.ram.emRisco);
                if (riscoCpu || riscoRam) {
                    emRisco += 1;
                }
                if (a.cpu.severidade === "critico" || a.ram.severidade === "critico") {
                    temCritico = true;
                } else if (a.cpu.severidade === "alerta" || a.ram.severidade === "alerta") {
                    temAlerta = true;
                }

                const item = {
                    id_servidor: a.servidor.id_servidor,
                    hostname: a.servidor.hostname,
                    emRisco: riscoCpu || riscoRam,
                    cpuUso: Number(a.cpu.usoAtual ?? 0),
                    cpuTaxa: Number(a.cpu.inclinacao ?? 0),
                    cpuRunway: a.cpu.runwayTexto || "Estável (> 24h)",
                    cpuSeveridade: a.cpu.severidade || "normal",
                    ramUso: Number(a.ram.usoAtual ?? 0),
                    ramTaxa: Number(a.ram.inclinacao ?? 0),
                    ramRunway: a.ram.runwayTexto || "Estável (> 24h)",
                    ramSeveridade: a.ram.severidade || "normal"
                };

                if (!destaque && (riscoCpu || riscoRam)) {
                    destaque = item;
                }
                return item;
            });

        const statusGeral = temCritico ? "critico" : temAlerta ? "alerta" : "normal";

        return res.status(200).json({
            totalServidores: detalhes.length,
            emRisco,
            statusGeral,
            destaque: destaque || detalhes[0] || null,
            detalhes
        });
    } catch (erro) {
        console.error("[Preditiva] Erro ao obter resumo da empresa:", erro);
        return res.status(500).json({ erro: "Falha ao obter resumo preditivo." });
    }
}

module.exports = {
    listarServidores,
    obterAnaliseServidor,
    obterResumoEmpresa,
    gerarAnaliseServidor
};