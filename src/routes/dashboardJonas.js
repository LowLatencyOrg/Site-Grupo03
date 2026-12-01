var express = require("express");
var router = express.Router();

var dashboardJonasController = require("../controllers/dashboardJonasController");

router.get("/gateway/:idServidor", function (req, res) {
    dashboardJonasController.buscarLeiturasGateway(req, res);
});

module.exports = router;