var dashboardDisponibilidadeModel = require("../models/dashboardDisponibilidadeModel");

function idValido(valor) {
    return Number.isInteger(Number(valor)) && Number(valor) > 0;
}

function formatarTempo(segundos) {

    var horas = Math.floor(segundos / 3600);
    var minutos = Math.floor((segundos % 3600) / 60);
    var segundosRestantes = Math.floor(segundos % 60);

    return String(horas).padStart(2, "0") + ":" +
        String(minutos).padStart(2, "0") + ":" +
        String(segundosRestantes).padStart(2, "0");
}

async function buscarKPIs(req, res) {

    var idUsuario = req.params.idUsuario;

    if (!idValido(idUsuario)) {
        return res.status(400).send("idUsuario precisa ser um número válido!");
    }

    try {

        var servidores = await dashboardDisponibilidadeModel.buscarServidores(Number(idUsuario));
        var quedas = await dashboardDisponibilidadeModel.buscarQuedas(Number(idUsuario));

        var agora = new Date();
        var ultimas24Horas = new Date(agora.getTime() - (24 * 60 * 60 * 1000));

        var resultado = [];

        for (var i = 0; i < servidores.length; i++) {

            var servidor = servidores[i];

            var quantidadeQuedas = 0;
            var tempoTotal = 0;
            var tempoIndisponivel24h = 0;
            var indisponivel = false;

            for (var j = 0; j < quedas.length; j++) {

                if (quedas[j].fk_servidor == servidor.id_servidor) {

                    quantidadeQuedas++;

                    var inicio = new Date(quedas[j].inicio_queda);
                    var fim = quedas[j].fim_queda
                        ? new Date(quedas[j].fim_queda)
                        : agora;

                    if (quedas[j].fim_queda == null) {
                        indisponivel = true;
                    }

                    // Tempo total da queda
                    tempoTotal += (fim - inicio) / 1000;

                    // Calcula quanto da queda aconteceu nas últimas 24 horas
                    var inicioIntervalo = inicio > ultimas24Horas
                        ? inicio
                        : ultimas24Horas;

                    var fimIntervalo = fim < agora
                        ? fim
                        : agora;

                    if (fimIntervalo > inicioIntervalo) {
                        tempoIndisponivel24h +=
                            (fimIntervalo - inicioIntervalo) / 1000;
                    }
                }
            }

            var disponibilidade = ((86400 - tempoIndisponivel24h) / 86400) * 100;

            resultado.push({
                id_servidor: servidor.id_servidor,
                hostname: servidor.hostname,
                status_atual: indisponivel ? "INDISPONIVEL" : "DISPONIVEL",
                quantidade_quedas: quantidadeQuedas,
                tempo_total_indisponivel: formatarTempo(tempoTotal),
                disponibilidade_24h: Math.max(0, disponibilidade).toFixed(2)
            });
        }

        if (resultado.length > 0) {
            return res.status(200).json(resultado);
        } else {
            return res.status(204).send();
        }

    } catch (erro) {

        console.log("Erro ao buscar indicadores de disponibilidade:", erro);
        return res.status(500).json(erro.sqlMessage || erro.message);
    }
}

module.exports = {
    buscarKPIs
};