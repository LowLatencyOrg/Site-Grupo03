var dashboardJonasModel = require("../models/dashboardJonasModel");

function listarServidores(req, res) {
    var idUsuario = req.params.idUsuario ? Number(req.params.idUsuario) : null;

    if (req.params.idUsuario && !Number.isInteger(idUsuario)) {
        return res.status(400).json({ erro: "idUsuario inválido." });
    }

    dashboardJonasModel.listarServidores(idUsuario)
        .then(function (resultado) {
            if (resultado.length > 0) {
                res.status(200).json(resultado);
            } else {
                res.status(204).send("Nenhum servidor encontrado!");
            }
        }).catch(function (erro) {
            console.log(erro);
            console.log("Erro ao listar servidores do Gateway.", erro.sqlMessage);
            res.status(500).json(erro.sqlMessage || "Erro ao listar servidores.");
        });
}

function buscarLeiturasGateway(req, res) {
    var idServidor = Number(req.params.idServidor);
    var limiteLinhas = 60;

    if (!Number.isInteger(idServidor) || idServidor <= 0) {
        return res.status(400).json({ erro: "idServidor inválido." });
    }

    dashboardJonasModel.buscarLeiturasGateway(idServidor, limiteLinhas)
        .then(function (resultado) {
            if (resultado.length > 0) {
                res.status(200).json(resultado);
            } else {
                res.status(204).send("Nenhum resultado encontrado!");
            }
        }).catch(function (erro) {
            console.log(erro);
            console.log("Erro ao buscar leituras do Gateway.", erro.sqlMessage);
            res.status(500).json(erro.sqlMessage || "Erro ao buscar leituras do Gateway.");
        });
}

module.exports = {
    listarServidores,
    buscarLeiturasGateway
};
