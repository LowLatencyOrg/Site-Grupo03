var database = require("../database/config");

function buscarLeiturasGateway(idServidor, limiteLinhas) {
    var instrucaoSql = `
        SELECT 
            soft_irq_pct,
            latencia_fila_ms,
            slippage_estimado_rs,
            fk_alerta,
            DATE_FORMAT(dia_hora, '%H:%M:%S') AS momento
        FROM leitura_gateway
        WHERE fk_servidor = ${idServidor}
        ORDER BY id_leitura DESC
        LIMIT ${limiteLinhas};
    `;

    console.log("Executando SQL Gateway Jonas: \n" + instrucaoSql);
    return database.executar(instrucaoSql);
}

module.exports = {
    buscarLeiturasGateway
};