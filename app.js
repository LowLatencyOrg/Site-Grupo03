// var ambiente_processo = 'producao';
var ambiente_processo = 'desenvolvimento';

var caminho_env = ambiente_processo === 'producao' ? '.env' : '.env.dev';
// Acima, temos o uso do operador ternário para definir o caminho do arquivo .env
// A sintaxe do operador ternário é: condição ? valor_se_verdadeiro : valor_se_falso

require("dotenv").config({ path: caminho_env });


var express = require("express");
var cors = require("cors");
var path = require("path");
var PORTA_APP = process.env.APP_PORT;
var HOST_APP = process.env.APP_HOST;

var app = express();

var indexRouter = require("./src/routes/index");
var usuarioRouter = require("./src/routes/usuarios");
var avisosRouter = require("./src/routes/avisos");
var componentesRouter = require("./src/routes/componentes");
var maquinasRouter = require("./src/routes/maquinas");
var empresasRouter = require("./src/routes/empresas");
var contatoRouter = require("./src/routes/contato");
var dashboardPrincipalRouter = require("./src/routes/dashboardPrincipal");
var editarServidorRouter = require("./src/routes/editarServidor");
var dashboardMatchingRouter = require("./src/routes/dashboardMatching");
var dashboardKajioRouter = require("./src/routes/dashboardKajio");
var editarComponenteRouter = require("./src/routes/editarComponente");
var editarUsuarioRouter = require("./src/routes/editarUsuario");
var excluirServidorRouter = require("./src/routes/excluirServidor");
var excluirUsuarioRouter = require("./src/routes/excluirUsuario");
var excluirComponenteRouter = require("./src/routes/excluirComponente");
var jiraRouter = require("./src/routes/jira");
var dashboardPreditivaRouter = require("./src/routes/dashboardPreditiva");
var { iniciarMonitorPreditivo } = require("./src/services/monitorPreditivoWorker");
var dashboardLaraRouter = require("./src/routes/dashboardLara");
var dashboardDisponibilidadeRouter = require("./src/routes/dashboardDisponibilidade");
var dashboardJonasRouter = require("./src/routes/dashboardJonas");

app.use(express.json());
app.use(express.urlencoded({ extended: false }));
app.use(express.static(path.join(__dirname, "public")));


app.use(cors());

app.use("/", indexRouter);
app.use("/usuarios", usuarioRouter);
app.use("/avisos", avisosRouter);
app.use("/maquinas", maquinasRouter);
app.use("/componentes", componentesRouter);
app.use("/empresas", empresasRouter);
app.use("/contato", contatoRouter);
app.use("/dashboardPrincipal", dashboardPrincipalRouter);
app.use("/editar", editarServidorRouter);
app.use("/dashboardMatching", dashboardMatchingRouter);
app.use("/dashboardKajio", dashboardKajioRouter);
app.use("/editarComponente", editarComponenteRouter);
app.use("/editarUsuario", editarUsuarioRouter);
app.use("/excluirServidor", excluirServidorRouter);
app.use("/excluirUsuario", excluirUsuarioRouter);
app.use("/excluirComponente", excluirComponenteRouter);
app.use("/api/jira", jiraRouter);
app.use("/dashboardPreditiva", dashboardPreditivaRouter);
app.use("/dashboardLara", dashboardLaraRouter);
app.use("/dashboardDisponibilidade", dashboardDisponibilidadeRouter);
app.use("/dashboardJonas", dashboardJonasRouter);
app.use("/relatorios", express.static(path.join(__dirname, "src", "relatorios", "pdfs")));
console.log("PDFs servidos de:", path.join(__dirname, "src", "relatorios", "pdfs"));

app.listen(PORTA_APP, function () {
    console.log(`
    ##   ##  ######   #####             ####       ##     ######     ##              ##  ##    ####    ######  
    ##   ##  ##       ##  ##            ## ##     ####      ##      ####             ##  ##     ##         ##  
    ##   ##  ##       ##  ##            ##  ##   ##  ##     ##     ##  ##            ##  ##     ##        ##   
    ## # ##  ####     #####    ######   ##  ##   ######     ##     ######   ######   ##  ##     ##       ##    
    #######  ##       ##  ##            ##  ##   ##  ##     ##     ##  ##            ##  ##     ##      ##     
    ### ###  ##       ##  ##            ## ##    ##  ##     ##     ##  ##             ####      ##     ##      
    ##   ##  ######   #####             ####     ##  ##     ##     ##  ##              ##      ####    ######  
    \n\n\n                                                                                                 
    Servidor do seu site já está rodando! Acesse o caminho a seguir para visualizar .: http://${HOST_APP}:${PORTA_APP} :. \n\n
    Você está rodando sua aplicação em ambiente de .:${process.env.AMBIENTE_PROCESSO}:. \n\n
    \tSe .:desenvolvimento:. você está se conectando ao banco local. \n
    \tSe .:producao:. você está se conectando ao banco remoto. \n\n
    \t\tPara alterar o ambiente, comente ou descomente as linhas 1 ou 2 no arquivo 'app.js'\n\n`);
    iniciarMonitorPreditivo();
});
