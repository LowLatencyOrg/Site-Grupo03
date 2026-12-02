const database = require("../database/config");

function sanitizarInteiroPositivo(valor, fallback = null) {
    const parsed = Number.parseInt(valor, 10);
    if (Number.isInteger(parsed) && parsed > 0) {
        return parsed;
    }
    return fallback;
}

function escaparSqlTexto(texto, maxLen) {
    return String(texto || "")
        .replace(/\\/g, "\\\\")
        .replace(/'/g, "''")
        .slice(0, maxLen);
}

function listarServidoresPorUsuario(idUsuario) {
    const idUser = sanitizarInteiroPositivo(idUsuario);
    if (!idUser) {
        return Promise.reject(new Error("ID de usuário inválido."));
    }

    const instrucao = `
        SELECT
            s.id_servidor,
            s.hostname,
            s.fk_empresa,
            st.descricao AS status
        FROM servidor s
        INNER JOIN usuario u
            ON s.fk_empresa = u.fk_empresa
        INNER JOIN status_servidor st
            ON s.fk_status = st.id_status
        WHERE u.id_usuario = ${idUser}
          AND s.fk_status = 1
          AND EXISTS (
              SELECT 1
              FROM servidor_componente sc
              WHERE sc.fk_servidor = s.id_servidor
                AND sc.fk_componente IN (1, 2)
          )
        ORDER BY s.id_servidor ASC;
    `;
    return database.executar(instrucao);
}

function listarTodosServidoresAtivos() {
    const instrucao = `
        SELECT
            id_servidor,
            hostname,
            fk_empresa
        FROM servidor
        WHERE fk_status = 1
        ORDER BY id_servidor ASC;
    `;
    return database.executar(instrucao);
}

function buscarServidorPorId(idServidor) {
    const idSrv = sanitizarInteiroPositivo(idServidor);
    if (!idSrv) {
        return Promise.reject(new Error("ID de servidor inválido."));
    }

    const instrucao = `
        SELECT
            id_servidor,
            hostname,
            fk_empresa,
            fk_status
        FROM servidor
        WHERE id_servidor = ${idSrv}
        LIMIT 1;
    `;
    return database.executar(instrucao);
}

function buscarLeiturasCpuJanela(idServidor, janelaMinutos = 15) {
    const idSrv = sanitizarInteiroPositivo(idServidor);
    const janela = sanitizarInteiroPositivo(janelaMinutos, 15);
    if (!idSrv) {
        return Promise.reject(new Error("ID de servidor inválido."));
    }

    const instrucao = `
        SELECT
            id_leitura,
            valor,
            dia_hora,
            DATE_FORMAT(dia_hora, '%H:%i:%s') AS hora_label
        FROM leitura
        WHERE fk_servidor = ${idSrv}
          AND fk_componente = 1
          AND fk_metrica = 1
          AND dia_hora >= NOW() - INTERVAL ${janela} MINUTE
        ORDER BY dia_hora ASC;
    `;
    return database.executar(instrucao);
}

function buscarLeiturasRamAgrupadas(idServidor, janelaMinutos = 180) {
    const idSrv = sanitizarInteiroPositivo(idServidor);
    const janela = sanitizarInteiroPositivo(janelaMinutos, 180);
    if (!idSrv) {
        return Promise.reject(new Error("ID de servidor inválido."));
    }

    const instrucao = `
        SELECT
            DATE_FORMAT(dia_hora, '%Y-%m-%d %H:%i:00') AS minuto_iso,
            DATE_FORMAT(dia_hora, '%H:%i') AS hora_label,
            ROUND(AVG(valor), 2) AS valor_medio
        FROM leitura
        WHERE fk_servidor = ${idSrv}
          AND fk_componente = 2
          AND fk_metrica = 1
          AND dia_hora >= NOW() - INTERVAL ${janela} MINUTE
        GROUP BY minuto_iso, hora_label
        ORDER BY minuto_iso ASC;
    `;
    return database.executar(instrucao);
}

function registrarAlertaSlack(titulo, conteudo, canal, fkEmpresa) {
    const empId = sanitizarInteiroPositivo(fkEmpresa, 1);
    const tituloSeguro = escaparSqlTexto(titulo, 45);
    const conteudoSeguro = escaparSqlTexto(conteudo, 45);
    const canalSeguro = escaparSqlTexto(canal || "#low-latency", 45);

    const instrucao = `
        INSERT INTO slack (titulo, conteudo, canal, fk_empresa)
        VALUES ('${tituloSeguro}', '${conteudoSeguro}', '${canalSeguro}', ${empId});
    `;
    return database.executar(instrucao);
}

function listarAlertasRecentesSlack(fkEmpresa, limite = 12) {
    const empId = sanitizarInteiroPositivo(fkEmpresa, 1);
    const lim = sanitizarInteiroPositivo(limite, 12);

    const instrucao = `
        SELECT
            id,
            titulo,
            conteudo,
            canal
        FROM slack
        WHERE fk_empresa = ${empId}
        ORDER BY id DESC
        LIMIT ${lim};
    `;
    return database.executar(instrucao);
}

module.exports = {
    listarServidoresPorUsuario,
    listarTodosServidoresAtivos,
    buscarServidorPorId,
    buscarLeiturasCpuJanela,
    buscarLeiturasRamAgrupadas,
    registrarAlertaSlack,
    listarAlertasRecentesSlack
};