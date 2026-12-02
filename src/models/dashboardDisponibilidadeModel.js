var database = require("../database/config");

function buscarServidores(idUsuario) {

    var instrucaoSql = `
        SELECT
            id_servidor,
            hostname
        FROM servidor
        WHERE fk_empresa = (
            SELECT fk_empresa
            FROM usuario
            WHERE id_usuario = ${idUsuario}
        );
    `;

    return database.executar(instrucaoSql);
}

function buscarQuedas(idUsuario) {

    var instrucaoSql = `
        SELECT
            h.fk_servidor,
            h.inicio_queda,
            h.fim_queda
        FROM historico_disponibilidade h
        JOIN servidor s
            ON h.fk_servidor = s.id_servidor
        WHERE s.fk_empresa = (
            SELECT fk_empresa
            FROM usuario
            WHERE id_usuario = ${idUsuario}
        );
    `;

    return database.executar(instrucaoSql);
}


function buscarQuedasComparacao(idUsuario, idServidor, dataInicio, dataFim) {
    var instrucaoSql = `
        SELECT
            DATE_FORMAT(h.inicio_queda, '%Y-%m-%d %H:%i:%s') AS inicio_queda,
            DATE_FORMAT(h.fim_queda, '%Y-%m-%d %H:%i:%s') AS fim_queda
        FROM historico_disponibilidade h
        JOIN servidor s
            ON h.fk_servidor = s.id_servidor
        JOIN usuario u
            ON u.fk_empresa = s.fk_empresa
        WHERE u.id_usuario = ${idUsuario}
        AND s.id_servidor = ${idServidor}
        AND h.inicio_queda < '${dataFim}'
        AND (
            h.fim_queda IS NULL
            OR h.fim_queda > '${dataInicio}'
        );
    `;

    return database.executar(instrucaoSql);
}


function buscarDuracaoQuedas(idUsuario, idServidor) {
    var instrucaoSql = `
        SELECT
            DATE_FORMAT(h.inicio_queda, '%d/%m %H:%i:%s') AS horario_queda,
            TIMESTAMPDIFF(
                SECOND,
                h.inicio_queda,
                COALESCE(h.fim_queda, NOW())
            ) AS duracao_segundos
        FROM historico_disponibilidade h
        JOIN servidor s
            ON h.fk_servidor = s.id_servidor
        JOIN usuario u
            ON u.fk_empresa = s.fk_empresa
        WHERE u.id_usuario = ${idUsuario}
        AND s.id_servidor = ${idServidor}
        AND h.inicio_queda >= DATE_SUB(NOW(), INTERVAL 24 HOUR)
        AND h.inicio_queda <= NOW()
        ORDER BY h.inicio_queda ASC;
    `;

    return database.executar(instrucaoSql);
}

function buscarQuedasPeriodo(idUsuario, idServidor, dataInicio, dataFim) {
    var instrucaoSql = `
        SELECT
            DATE_FORMAT(h.inicio_queda, '%Y-%m-%d %H:%i:%s') AS inicio_queda,
            DATE_FORMAT(h.fim_queda, '%Y-%m-%d %H:%i:%s') AS fim_queda
        FROM historico_disponibilidade h
        JOIN servidor s
            ON h.fk_servidor = s.id_servidor
        JOIN usuario u
            ON u.fk_empresa = s.fk_empresa
        WHERE u.id_usuario = ${idUsuario}
        AND s.id_servidor = ${idServidor}
        AND h.inicio_queda < '${dataFim}'
        AND (
            h.fim_queda IS NULL
            OR h.fim_queda > '${dataInicio}'
        )
        ORDER BY h.inicio_queda ASC;
    `;

    return database.executar(instrucaoSql);
}

function buscarQuedasRelatorio(idUsuario, dataInicio, dataFim) {
    var instrucaoSql = `
        SELECT
            s.id_servidor,
            s.hostname,
            DATE_FORMAT(h.inicio_queda, '%Y-%m-%d %H:%i:%s') AS inicio_queda,
            DATE_FORMAT(h.fim_queda, '%Y-%m-%d %H:%i:%s') AS fim_queda
        FROM historico_disponibilidade h
        JOIN servidor s
            ON h.fk_servidor = s.id_servidor
        WHERE s.fk_empresa = (
            SELECT fk_empresa
            FROM usuario
            WHERE id_usuario = ${idUsuario}
        )
        AND h.inicio_queda < '${dataFim}'
        AND (
            h.fim_queda IS NULL
            OR h.fim_queda > '${dataInicio}'
        )
        ORDER BY s.hostname, h.inicio_queda ASC;
    `;

    return database.executar(instrucaoSql);
}

module.exports = {
    buscarServidores,
    buscarQuedas,
    buscarQuedasComparacao,
    buscarDuracaoQuedas,
    buscarQuedasPeriodo,
    buscarQuedasRelatorio
};