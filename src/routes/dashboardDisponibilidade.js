var express = require("express");
var router = express.Router();

var dashboardDisponibilidadeController = require("../controllers/dashboardDisponibilidadeController");

router.get("/kpis/:idUsuario", function (req, res) {
    dashboardDisponibilidadeController.buscarKPIs(req, res);
});

module.exports = router;