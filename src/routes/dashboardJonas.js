var express = require("express");
var router = express.Router();

var dashboardJonasController = require("../controllers/dashboardJonasController");

router.get("/servidores", function (req, res) {
    dashboardJonasController.listarServidores(req, res);
});

router.get("/servidores/:idUsuario", function (req, res) {
    dashboardJonasController.listarServidores(req, res);
});

router.get("/gateway/:idServidor", function (req, res) {
    dashboardJonasController.buscarLeiturasGateway(req, res);
});

module.exports = router;
