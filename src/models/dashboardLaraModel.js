var database = require("../database/config");

// Servidores que aparecem na MINHA dashboard.
// Se cadastrarem outro servidor no banco, ele só aparece aqui se eu colocar o hostname nesta lista.
var MEUS_SERVIDORES = ["matching-engine-01", "market-data-01"];
var FILTRO_SERVIDORES = MEUS_SERVIDORES.map(function (h) { return "'" + h + "'"; }).join(", ");

// KPI 1: % das métricas monitoradas dentro do normal (|z| <= 2)
function saudeGeral() {
    var instrucaoSql = `
        SELECT ROUND(100 * AVG(ABS(z_score) <= 2), 0) AS saude
        FROM vw_situacao_atual
        WHERE hostname IN (${FILTRO_SERVIDORES});
    `;
    return database.executar(instrucaoSql);
}

// KPI 2: quantas métricas estão em anomalia agora (|z| > 3) de um total
function emAnomalia() {
    var instrucaoSql = `
        SELECT
            COALESCE(SUM(ABS(z_score) > 3), 0) AS em_anomalia,
            COUNT(*) AS total
        FROM vw_situacao_atual
        WHERE hostname IN (${FILTRO_SERVIDORES});
    `;
    return database.executar(instrucaoSql);
}

// KPI 3: a métrica que mais foge do normal neste momento
function maiorDesvio() {
    var instrucaoSql = `
        SELECT hostname, componente, metrica, valor_atual, z_score
        FROM vw_situacao_atual
        WHERE z_score IS NOT NULL
          AND hostname IN (${FILTRO_SERVIDORES})
        ORDER BY ABS(z_score) DESC
        LIMIT 1;
    `;
    return database.executar(instrucaoSql);
}

// KPI 4: quantas leituras de hoje ficaram em anomalia (|z| > 3)
function anomaliasHoje() {
    var instrucaoSql = `
        SELECT COUNT(*) AS anomalias_hoje
        FROM leitura l
        JOIN vw_baseline b
          ON b.fk_servidor   = l.fk_servidor
         AND b.fk_componente = l.fk_componente
         AND b.fk_metrica    = l.fk_metrica
        JOIN servidor s ON s.id_servidor = l.fk_servidor
        WHERE DATE(l.dia_hora) = CURDATE()
          AND s.hostname IN (${FILTRO_SERVIDORES})
          AND ABS((l.valor - b.media) / NULLIF(b.desvio, 0)) > 3;
    `;
    return database.executar(instrucaoSql);
}

// Impressão digital: z-score atual de cada servidor + métrica
function situacaoAtual() {
    var instrucaoSql = `
        SELECT id_servidor, hostname, fk_componente, fk_metrica,
               valor_atual, media, desvio, z_score
        FROM vw_situacao_atual
        WHERE hostname IN (${FILTRO_SERVIDORES})
        ORDER BY id_servidor, fk_componente, fk_metrica;
    `;
    return database.executar(instrucaoSql);
}

// Lista de servidores ativos para o seletor da tela
function listarServidores() {
    var instrucaoSql = `
        SELECT id_servidor, hostname
        FROM servidor
        WHERE fk_status = 1
          AND hostname IN (${FILTRO_SERVIDORES})
        ORDER BY id_servidor;
    `;
    return database.executar(instrucaoSql);
}

// Gráfico: leituras recentes de uma métrica + faixa normal (média ± 2σ)
function serie(idServidor, idComponente, idMetrica, minutos) {
    var instrucaoSql = `
        SELECT
            DATE_FORMAT(l.dia_hora, '%H:%i:%s')           AS horario,
            l.valor,
            ROUND(b.media, 2)                             AS media,
            ROUND(b.desvio, 2)                            AS desvio,
            ROUND(b.media + 2 * b.desvio, 2)              AS limite_superior,
            ROUND(GREATEST(b.media - 2 * b.desvio, 0), 2) AS limite_inferior,
            ROUND((l.valor - b.media) / NULLIF(b.desvio, 0), 2) AS z_score
        FROM leitura l
        JOIN vw_baseline b
          ON b.fk_servidor   = l.fk_servidor
         AND b.fk_componente = l.fk_componente
         AND b.fk_metrica    = l.fk_metrica
        WHERE l.fk_servidor   = ${idServidor}
          AND l.fk_componente = ${idComponente}
          AND l.fk_metrica    = ${idMetrica}
          AND l.dia_hora >= NOW() - INTERVAL ${minutos} MINUTE
        ORDER BY l.dia_hora;
    `;
    return database.executar(instrucaoSql);
}

module.exports = {
    saudeGeral,
    emAnomalia,
    maiorDesvio,
    anomaliasHoje,
    situacaoAtual,
    listarServidores,
    serie
};

