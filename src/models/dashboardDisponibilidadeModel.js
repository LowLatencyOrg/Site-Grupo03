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

module.exports = {
    buscarServidores,
    buscarQuedas
};