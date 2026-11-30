const express = require("express");
const router = express.Router();
const dashboardPreditivaController = require("../controllers/dashboardPreditivaController");

router.get("/servidores/:idUsuario", function (req, res) {
    dashboardPreditivaController.listarServidores(req, res);
});

router.get("/analise/:idServidor", function (req, res) {
    dashboardPreditivaController.obterAnaliseServidor(req, res);
});

router.get("/resumo/:idUsuario", function (req, res) {
    dashboardPreditivaController.obterResumoEmpresa(req, res);
});

module.exports = router;