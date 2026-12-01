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


function formatarDataHora(data) {
    var ano = data.getFullYear();
    var mes = String(data.getMonth() + 1).padStart(2, "0");
    var dia = String(data.getDate()).padStart(2, "0");
    var hora = String(data.getHours()).padStart(2, "0");
    var minuto = String(data.getMinutes()).padStart(2, "0");
    var segundo = String(data.getSeconds()).padStart(2, "0");

    return `${ano}-${mes}-${dia} ${hora}:${minuto}:${segundo}`;
}

function converterData(data) {
    var partes = data.split(/[- :]/);

    return new Date(
        Number(partes[0]),
        Number(partes[1]) - 1,
        Number(partes[2]),
        Number(partes[3]),
        Number(partes[4]),
        Number(partes[5])
    );
}

function calcularDisponibilidade(inicioDia, fimDia, quedas) {
    var tempoIndisponivel = 0;

    for (var i = 0; i < quedas.length; i++) {
        var inicioQueda = converterData(quedas[i].inicio_queda);
        var fimQueda = quedas[i].fim_queda
            ? converterData(quedas[i].fim_queda)
            : fimDia;

        var inicioIntervalo = inicioQueda > inicioDia
            ? inicioQueda
            : inicioDia;

        var fimIntervalo = fimQueda < fimDia
            ? fimQueda
            : fimDia;

        if (fimIntervalo > inicioIntervalo) {
            tempoIndisponivel +=
                (fimIntervalo - inicioIntervalo) / 1000;
        }
    }

    var duracaoDia = (fimDia - inicioDia) / 1000;

    if (duracaoDia <= 0) return 100;

    var disponibilidade =
        ((duracaoDia - tempoIndisponivel) / duracaoDia) * 100;

    return Math.max(0, Math.min(100, disponibilidade));
}

async function buscarComparacaoSemanal(req, res) {
    var idUsuario = req.params.idUsuario;
    var idServidor = req.params.idServidor;

    if (!Number.isInteger(Number(idUsuario)) || Number(idUsuario) <= 0 ||
        !Number.isInteger(Number(idServidor)) || Number(idServidor) <= 0) {
        return res.status(400).send("IDs inválidos!");
    }

    try {
        var agora = new Date();

        // Encontra a segunda-feira da semana atual
        var inicioSemana = new Date(agora);
        inicioSemana.setHours(0, 0, 0, 0);

        var diaSemana = inicioSemana.getDay();
        var diferenca = diaSemana === 0 ? 6 : diaSemana - 1;

        inicioSemana.setDate(inicioSemana.getDate() - diferenca);

        // A semana anterior começa 7 dias antes
        var inicioSemanaAnterior = new Date(inicioSemana);
        inicioSemanaAnterior.setDate(
            inicioSemanaAnterior.getDate() - 7
        );

        var quedas =
            await dashboardDisponibilidadeModel.buscarQuedasComparacao(
                Number(idUsuario),
                Number(idServidor),
                formatarDataHora(inicioSemanaAnterior),
                formatarDataHora(agora)
            );

        var dias = [
            "Domingo",
            "Segunda",
            "Terça",
            "Quarta",
            "Quinta",
            "Sexta",
            "Sábado"
        ];

        var resultado = {
            labels: [],
            semanaAtual: [],
            semanaAnterior: []
        };

        // Calcula cada dia da semana até o momento atual
        for (var i = 0; i <= diferenca + (agora.getDay() === 0 ? 6 : 0); i++) {
            var inicioDia = new Date(inicioSemana);
            inicioDia.setDate(inicioDia.getDate() + i);

            var fimDia = new Date(inicioDia);
            fimDia.setDate(fimDia.getDate() + 1);

            if (fimDia > agora) {
                fimDia = new Date(agora);
            }

            var inicioDiaAnterior = new Date(inicioDia);
            inicioDiaAnterior.setDate(
                inicioDiaAnterior.getDate() - 7
            );

            var fimDiaAnterior = new Date(fimDia);
            fimDiaAnterior.setDate(
                fimDiaAnterior.getDate() - 7
            );

            resultado.labels.push(dias[inicioDia.getDay()]);

            resultado.semanaAtual.push(
                Number(
                    calcularDisponibilidade(
                        inicioDia,
                        fimDia,
                        quedas
                    ).toFixed(2)
                )
            );

            resultado.semanaAnterior.push(
                Number(
                    calcularDisponibilidade(
                        inicioDiaAnterior,
                        fimDiaAnterior,
                        quedas
                    ).toFixed(2)
                )
            );
        }

        return res.status(200).json(resultado);

    } catch (erro) {
        console.log("Erro ao buscar comparação semanal:", erro);
        return res.status(500).json(
            erro.sqlMessage || erro.message
        );
    }
}


async function buscarGraficoDuracao(req, res) {
    var idUsuario = req.params.idUsuario;
    var idServidor = req.params.idServidor;

    if (
        !Number.isInteger(Number(idUsuario)) || Number(idUsuario) <= 0 ||
        !Number.isInteger(Number(idServidor)) || Number(idServidor) <= 0
    ) {
        return res.status(400).send("IDs inválidos!");
    }

    try {
        var quedas =
            await dashboardDisponibilidadeModel.buscarDuracaoQuedas(
                Number(idUsuario),
                Number(idServidor)
            );

        var resultado = {
            horarios: [],
            duracoes: []
        };

        for (var i = 0; i < quedas.length; i++) {
            resultado.horarios.push(quedas[i].horario_queda);
            resultado.duracoes.push(Number(quedas[i].duracao_segundos));
        }

        return res.status(200).json(resultado);

    } catch (erro) {
        console.log("Erro ao buscar duração das quedas:", erro);

        return res.status(500).json(
            erro.sqlMessage || erro.message
        );
    }
}


async function buscarGraficoTempo(req, res) {
    var idUsuario = req.params.idUsuario;
    var idServidor = req.params.idServidor;

    if (
        !Number.isInteger(Number(idUsuario)) || Number(idUsuario) <= 0 ||
        !Number.isInteger(Number(idServidor)) || Number(idServidor) <= 0
    ) {
        return res.status(400).send("IDs inválidos!");
    }

    try {
        var agora = new Date();
        var inicioPeriodo = new Date(
            agora.getTime() - (24 * 60 * 60 * 1000)
        );

        var dataInicio = formatarDataHora(inicioPeriodo);
        var dataFim = formatarDataHora(agora);

        var quedas =
            await dashboardDisponibilidadeModel.buscarQuedasPeriodo(
                Number(idUsuario),
                Number(idServidor),
                dataInicio,
                dataFim
            );

        var tempoIndisponivel = 0;
        var tempoTotal = (agora - inicioPeriodo) / 1000;

        for (var i = 0; i < quedas.length; i++) {
            var inicioQueda = converterData(quedas[i].inicio_queda);

            var fimQueda = quedas[i].fim_queda
                ? converterData(quedas[i].fim_queda)
                : agora;

            var inicioIntervalo = inicioQueda > inicioPeriodo
                ? inicioQueda
                : inicioPeriodo;

            var fimIntervalo = fimQueda < agora
                ? fimQueda
                : agora;

            if (fimIntervalo > inicioIntervalo) {
                tempoIndisponivel +=
                    (fimIntervalo - inicioIntervalo) / 1000;
            }
        }

        tempoIndisponivel = Math.min(
            tempoTotal,
            tempoIndisponivel
        );

        var tempoDisponivel = tempoTotal - tempoIndisponivel;

        return res.status(200).json({
            disponivel_segundos: Math.round(tempoDisponivel),
            indisponivel_segundos: Math.round(tempoIndisponivel),
            disponivel_percentual: Number(
                ((tempoDisponivel / tempoTotal) * 100).toFixed(2)
            ),
            indisponivel_percentual: Number(
                ((tempoIndisponivel / tempoTotal) * 100).toFixed(2)
            )
        });

    } catch (erro) {
        console.log("Erro ao buscar tempo disponível:", erro);

        return res.status(500).json(
            erro.sqlMessage || erro.message
        );
    }
}


module.exports = {
    buscarKPIs,
    buscarComparacaoSemanal,
    buscarGraficoDuracao,
    buscarGraficoTempo
};