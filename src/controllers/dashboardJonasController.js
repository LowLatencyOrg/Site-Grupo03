var dashboardJonasModel = require("../models/dashboardJonasModel");

function buscarLeiturasGateway(req, res) {
    var idServidor = req.params.idServidor;
    var limiteLinhas = 20;

    console.log(`Recuperando leituras do Gateway (Servidor: ${idServidor})`);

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
            res.status(500).json(erro.sqlMessage);
        });
}

module.exports = {
    buscarLeiturasGateway
};