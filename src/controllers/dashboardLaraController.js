var baselineModel = require("../models/dashboardLaraModel.js");

function kpis(req, res) {
    Promise.all([
        baselineModel.saudeGeral(),
        baselineModel.emAnomalia(),
        baselineModel.maiorDesvio(),
        baselineModel.anomaliasHoje()
    ])
        .then(function ([saude, anomalia, desvio, hoje]) {
            res.status(200).json({
                saude: saude[0].saude === null ? null : Number(saude[0].saude),
                emAnomalia: Number(anomalia[0].em_anomalia),
                total: Number(anomalia[0].total),
                maiorDesvio: desvio.length > 0
                    ? {
                        hostname: desvio[0].hostname,
                        componente: desvio[0].componente,
                        metrica: desvio[0].metrica,
                        valor: Number(desvio[0].valor_atual),
                        z: Number(desvio[0].z_score)
                    }
                    : null,
                anomaliasHoje: Number(hoje[0].anomalias_hoje)
            });
        })
        .catch(function (erro) {
            console.log("Erro ao buscar KPIs:", erro.sqlMessage || erro);
            res.status(500).json(erro.sqlMessage || "Erro ao buscar KPIs");
        });
}

function situacao(req, res) {
    baselineModel.situacaoAtual()
        .then(function (resultado) {
            res.status(200).json(resultado);
        })
        .catch(function (erro) {
            console.log("Erro ao buscar situação atual:", erro.sqlMessage || erro);
            res.status(500).json(erro.sqlMessage || "Erro ao buscar situação atual");
        });
}

function servidores(req, res) {
    baselineModel.listarServidores()
        .then(function (resultado) {
            res.status(200).json(resultado);
        })
        .catch(function (erro) {
            console.log("Erro ao listar servidores:", erro.sqlMessage || erro);
            res.status(500).json(erro.sqlMessage || "Erro ao listar servidores");
        });
}

function serie(req, res) {
    // Number() garante que só números vão para o SQL
    var idServidor = Number(req.params.idServidor);
    var idComponente = Number(req.params.idComponente);
    var idMetrica = Number(req.params.idMetrica);
    var minutos = Number(req.query.minutos) || 15;

    if (!idServidor || !idComponente || !idMetrica || minutos <= 0 || minutos > 1440) {
        return res.status(400).json("Parâmetros inválidos");
    }

    baselineModel.serie(idServidor, idComponente, idMetrica, minutos)
        .then(function (resultado) {
            res.status(200).json(resultado.map(function (linha) {
                return {
                    horario: linha.horario,
                    valor: Number(linha.valor),
                    media: Number(linha.media),
                    desvio: Number(linha.desvio),
                    limiteSuperior: Number(linha.limite_superior),
                    limiteInferior: Number(linha.limite_inferior),
                    z: linha.z_score === null ? null : Number(linha.z_score)
                };
            }));
        })
        .catch(function (erro) {
            console.log("Erro ao buscar série:", erro.sqlMessage || erro);
            res.status(500).json(erro.sqlMessage || "Erro ao buscar série");
        });
}

module.exports = {
    kpis,
    situacao,
    servidores,
    serie
};
