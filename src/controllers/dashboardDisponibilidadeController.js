var dashboardDisponibilidadeModel = require("../models/dashboardDisponibilidadeModel");
var PDFDocument = require("pdfkit");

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
            var tempoIndisponivel24h = 0;
            var indisponivel = false;

            for (var j = 0; j < quedas.length; j++) {

            if (quedas[j].fk_servidor == servidor.id_servidor) {

                var inicio = new Date(quedas[j].inicio_queda);
                var fim = quedas[j].fim_queda
                    ? new Date(quedas[j].fim_queda)
                    : agora;

                // Verifica se o servidor está indisponível neste momento
                if (quedas[j].fim_queda == null) {
                    indisponivel = true;
                }

                // Conta somente quedas iniciadas nas últimas 24 horas
                if (inicio >= ultimas24Horas && inicio <= agora) {
                    quantidadeQuedas++;
                }

                // Calcula a parte da queda que aconteceu nas últimas 24 horas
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
                tempo_total_indisponivel: formatarTempo(tempoIndisponivel24h),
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

    console.log("ENTROU NA COMPARAÇÃO SEMANAL");
    console.log("ID usuário:", idUsuario);
    console.log("ID servidor:", idServidor);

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

            console.log("========== COMPARAÇÃO SEMANAL ==========");
            console.log("Servidor:", idServidor);
            console.log("Início semana anterior:", formatarDataHora(inicioSemanaAnterior));
            console.log("Início semana atual:", formatarDataHora(inicioSemana));
            console.log("Agora:", formatarDataHora(agora));
            console.log("Total de quedas encontradas:", quedas.length);
            console.log("Quedas encontradas:", quedas);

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
        var quantidadeDias = diferenca + 1;
        for (var i = 0; i < quantidadeDias; i++) {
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

            console.log(
                resultado.labels[i],
                "Semana atual:",
                resultado.semanaAtual[i],
                "Semana anterior:",
                resultado.semanaAnterior[i]
            );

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


function formatarDataHoraBR(data) {
    return data.toLocaleString("pt-BR", {
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit"
    }).replace(",", "");
}

function formatarPercentual(valor) {
    return valor.toFixed(2).replace(".", ",") + "%";
}

// Desenha uma tabela simples com quebra de página automática.
// Cada célula pode ser texto ou { texto, cor }.
function desenharTabela(doc, colunas, linhas) {
    var x0 = doc.page.margins.left;
    var alturaLinha = 22;
    var larguraTotal = colunas.reduce(function (soma, c) {
        return soma + c.largura;
    }, 0);
    var limite = doc.page.height - doc.page.margins.bottom - alturaLinha;

    function desenharCabecalho() {
        var y = doc.y;
        doc.rect(x0, y, larguraTotal, alturaLinha).fill("#1e293b");

        var x = x0;
        doc.fillColor("#ffffff").font("Helvetica-Bold").fontSize(9);

        colunas.forEach(function (coluna) {
            doc.text(coluna.titulo, x + 6, y + 7, {
                width: coluna.largura - 12,
                lineBreak: false
            });
            x += coluna.largura;
        });

        doc.y = y + alturaLinha;
    }

    desenharCabecalho();

    linhas.forEach(function (linha, i) {
        if (doc.y > limite) {
            doc.addPage();
            desenharCabecalho();
        }

        var y = doc.y;

        if (i % 2 === 0) {
            doc.rect(x0, y, larguraTotal, alturaLinha).fill("#f1f5f9");
        }

        var x = x0;
        doc.font("Helvetica").fontSize(9);

        linha.forEach(function (celula, k) {
            var texto = typeof celula === "object" ? celula.texto : celula;
            var cor = typeof celula === "object" ? celula.cor : "#0f172a";

            doc.fillColor(cor).text(String(texto), x + 6, y + 7, {
                width: colunas[k].largura - 12,
                lineBreak: false
            });
            x += colunas[k].largura;
        });

        doc.y = y + alturaLinha;
    });

    doc.x = x0;
    doc.fillColor("#0f172a");
}

async function gerarRelatorioPDF(req, res) {
    var idUsuario = req.params.idUsuario;

    if (!idValido(idUsuario)) {
        return res.status(400).send("idUsuario precisa ser um número válido!");
    }

    try {
        var agora = new Date();
        var inicioDia = new Date(agora);
        inicioDia.setHours(0, 0, 0, 0);

        var servidores = await dashboardDisponibilidadeModel.buscarServidores(Number(idUsuario));
        var quedas = await dashboardDisponibilidadeModel.buscarQuedasRelatorio(
            Number(idUsuario),
            formatarDataHora(inicioDia),
            formatarDataHora(agora)
        );

        var duracaoPeriodo = Math.max(1, (agora - inicioDia) / 1000);
        var relatorio = [];
        var totalQuedas = 0;
        var totalIndisponivel = 0;

        for (var i = 0; i < servidores.length; i++) {
            var servidor = servidores[i];
            var lista = [];
            var tempoIndisponivel = 0;
            var quantidade = 0;
            var emAndamento = false;

            for (var j = 0; j < quedas.length; j++) {
                if (quedas[j].id_servidor != servidor.id_servidor) continue;

                var inicio = converterData(quedas[j].inicio_queda);
                var fim = quedas[j].fim_queda
                    ? converterData(quedas[j].fim_queda)
                    : null;

                // Só conta a parte da queda que está dentro de hoje
                var inicioIntervalo = inicio > inicioDia ? inicio : inicioDia;
                var fimIntervalo = (fim && fim < agora) ? fim : agora;
                var duracao = Math.max(0, (fimIntervalo - inicioIntervalo) / 1000);

                tempoIndisponivel += duracao;

                if (inicio >= inicioDia) quantidade++;
                if (!fim) emAndamento = true;

                lista.push({ inicio: inicio, fim: fim, duracao: duracao });
            }

            tempoIndisponivel = Math.min(tempoIndisponivel, duracaoPeriodo);

            var disponibilidade = Math.max(
                0,
                ((duracaoPeriodo - tempoIndisponivel) / duracaoPeriodo) * 100
            );

            totalQuedas += quantidade;
            totalIndisponivel += tempoIndisponivel;

            relatorio.push({
                hostname: servidor.hostname,
                emAndamento: emAndamento,
                disponibilidade: disponibilidade,
                quantidade: quantidade,
                tempoIndisponivel: tempoIndisponivel,
                quedas: lista
            });
        }

        // ---------- Monta o PDF ----------
        var nomeArquivo = "relatorio-disponibilidade-" +
            formatarDataHora(agora).substring(0, 10) + ".pdf";

        res.setHeader("Content-Type", "application/pdf");
        res.setHeader("Content-Disposition", `attachment; filename="${nomeArquivo}"`);

        var doc = new PDFDocument({ size: "A4", margin: 40 });
        doc.pipe(res);

        doc.fillColor("#0f172a").font("Helvetica-Bold").fontSize(18)
            .text("LowLatency | Relatório de Disponibilidade");

        doc.moveDown(0.4);
        doc.font("Helvetica").fontSize(10).fillColor("#475569")
            .text("Data: " + formatarDataHoraBR(inicioDia).substring(0, 10) +
                "   |   Período: 00:00:00 até " + formatarDataHoraBR(agora).substring(11))
            .text("Gerado em: " + formatarDataHoraBR(agora));

        doc.moveDown(1);

        // Resumo do dia
        doc.fillColor("#0f172a").font("Helvetica-Bold").fontSize(13)
            .text("Resumo do dia");
        doc.moveDown(0.5);

        var linhasResumo = relatorio.map(function (r) {
            return [
                r.hostname,
                r.emAndamento
                    ? { texto: "Indisponível", cor: "#dc2626" }
                    : { texto: "Disponível", cor: "#16a34a" },
                formatarPercentual(r.disponibilidade),
                String(r.quantidade),
                formatarTempo(r.tempoIndisponivel)
            ];
        });

        desenharTabela(doc, [
            { titulo: "Servidor", largura: 140 },
            { titulo: "Status atual", largura: 90 },
            { titulo: "Disponibilidade", largura: 100 },
            { titulo: "Quedas", largura: 60 },
            { titulo: "Tempo indisponível", largura: 125 }
        ], linhasResumo);

        doc.moveDown(0.6);
        doc.font("Helvetica-Bold").fontSize(10).fillColor("#0f172a")
            .text("Total do dia: " + totalQuedas + " queda(s) | " +
                formatarTempo(totalIndisponivel) + " de indisponibilidade");

        // Detalhe de cada servidor
        relatorio.forEach(function (r) {
            if (doc.y > doc.page.height - doc.page.margins.bottom - 120) {
                doc.addPage();
            }

            doc.moveDown(1.2);
            doc.fillColor("#0f172a").font("Helvetica-Bold").fontSize(13)
                .text(r.hostname);

            doc.font("Helvetica").fontSize(9).fillColor("#475569")
                .text("Disponibilidade: " + formatarPercentual(r.disponibilidade) +
                    "   |   Quedas: " + r.quantidade +
                    "   |   Tempo indisponível: " + formatarTempo(r.tempoIndisponivel));

            doc.moveDown(0.5);

            if (r.quedas.length === 0) {
                doc.fillColor("#16a34a").font("Helvetica").fontSize(10)
                    .text("Nenhuma queda registrada hoje.");
                return;
            }

            var linhasQuedas = r.quedas.map(function (q, idx) {
                return [
                    String(idx + 1),
                    formatarDataHoraBR(q.inicio),
                    q.fim ? formatarDataHoraBR(q.fim) : "-",
                    formatarTempo(q.duracao),
                    q.fim
                        ? "Recuperado"
                        : { texto: "Em andamento", cor: "#dc2626" }
                ];
            });

            desenharTabela(doc, [
                { titulo: "#", largura: 35 },
                { titulo: "Início da queda", largura: 130 },
                { titulo: "Fim da queda", largura: 130 },
                { titulo: "Duração", largura: 100 },
                { titulo: "Situação", largura: 120 }
            ], linhasQuedas);
        });

        doc.end();

    } catch (erro) {
        console.log("Erro ao gerar relatório PDF:", erro);

        if (!res.headersSent) {
            return res.status(500).json(erro.sqlMessage || erro.message);
        }
        res.end();
    }
}

module.exports = {
    buscarKPIs,
    buscarComparacaoSemanal,
    buscarGraficoDuracao,
    buscarGraficoTempo,
    gerarRelatorioPDF
};