var database = require("../database/config");

function listarServidores(idUsuario) {
    // Busca os servidores cadastrados para o Gateway (ex: Servidor ID 3)
    var instrucaoSql = `
        SELECT 
            id_servidor, 
            hostname 
        FROM servidor 
        WHERE id_servidor = 3;
    `;
    return database.executar(instrucaoSql);
}

function buscarLeiturasGateway(idServidor, limiteLinhas) {
    var instrucaoSql = `
        SELECT
            id_leitura,
            soft_irq_pct AS softIRQ,
            latencia_fila_ms AS latencia,
            slippage_estimado_rs AS slippage,
            throughput_msgs AS throughput,
            ordens_rejeitadas AS rejeicoes,
            p95_latencia_ms AS p95,
            p99_latencia_ms AS p99,
            fk_alerta AS alerta,
            SUBSTRING(DATE_FORMAT(dia_hora, '%H:%i:%s.%f'), 1, 12) AS hora
        FROM leitura_gateway
        WHERE fk_servidor = ${Number(idServidor)}
        ORDER BY id_leitura DESC
        LIMIT ${Number(limiteLinhas)};
    `;
    return database.executar(instrucaoSql);
}

module.exports = {
    listarServidores,
    buscarLeiturasGateway
};