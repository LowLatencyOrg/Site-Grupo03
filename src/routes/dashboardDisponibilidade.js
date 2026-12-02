var express = require("express");
var router = express.Router();

var dashboardDisponibilidadeController = require("../controllers/dashboardDisponibilidadeController");

router.get("/kpis/:idUsuario", function (req, res) {
    dashboardDisponibilidadeController.buscarKPIs(req, res);
});

router.get(
    "/comparacao-semanal/:idUsuario/:idServidor",
    function (req, res) {
        dashboardDisponibilidadeController.buscarComparacaoSemanal(
            req,
            res
        );
    }
);

router.get(
    "/duracao-quedas/:idUsuario/:idServidor",
    function (req, res) {
        dashboardDisponibilidadeController.buscarGraficoDuracao(
            req,
            res
        );
    }
);  

router.get(
    "/tempo-disponibilidade/:idUsuario/:idServidor",
    function (req, res) {
        dashboardDisponibilidadeController.buscarGraficoTempo(
            req,
            res
        );
    }
);

router.get(
    "/relatorio-pdf/:idUsuario", 
    function (req, res) {
    dashboardDisponibilidadeController.gerarRelatorioPDF(req, res);
});


module.exports = router;