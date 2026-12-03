var express = require("express");
var router = express.Router();

var dashboardLaraController = require("../controllers/dashboardLaraController");

// GET /baseline/kpis
router.get("/kpis", function (req, res) {
    dashboardLaraController.kpis(req, res);
});

// GET /baseline/situacao  (z-score atual para a impressão digital)
router.get("/situacao", function (req, res) {
    dashboardLaraController.situacao(req, res);
});

// GET /baseline/servidores
router.get("/servidores", function (req, res) {
    dashboardLaraController.servidores(req, res);
});

// GET /baseline/serie/1/1/1?minutos=15  (servidor / componente / métrica)
router.get("/serie/:idServidor/:idComponente/:idMetrica", function (req, res) {
   dashboardLaraController.serie(req, res);
});

router.post("/relatorio", function (req, res) {
    dashboardLaraController.gerarRelatorio(req, res);
});

module.exports = router;
