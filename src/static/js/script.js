
// ============================================================
// CONFIGURAÇÃO DA API
// ============================================================

// Usa o mesmo endereço em que a página foi aberta.
const API_URL = window.location.origin;


// ============================================================
// ELEMENTOS HTML
// ============================================================

// Busca os elementos da página pelo ID.
const video = document.getElementById("camera");

const canvas = document.getElementById("canvas");

const sobreposicao = document.getElementById("sobreposicao");

const contextoSobreposicao = sobreposicao.getContext("2d");

const pessoasTexto = document.getElementById("pessoas");

const rostosTexto = document.getElementById("rostos");

const riscosTexto = document.getElementById("riscos");

const statusTexto = document.getElementById("status");

const conexaoTexto = document.getElementById("conexao");

const botaoCamera = document.getElementById("botaoCamera");

const botaoParar = document.getElementById("botaoParar");


// ============================================================
// CONFIGURAÇÕES DE DESEMPENHO
// ============================================================

// Resolução utilizada para enviar imagens ao Python.
const LARGURA = 640;
const ALTURA = 360;
// Tempo de espera entre os processamentos.
const PAUSA_ENTRE_IMAGENS = 250;


// ============================================================
// CONTROLE DO SISTEMA
// ============================================================

// Informa se a análise está funcionando.
let analisando = false;

// Guarda a conexão com a câmera.
let streamCamera = null;

// Evita enviar várias imagens simultaneamente.
let enviando = false;

// Guarda o próximo processamento agendado.
let proximoEnvio = null;


// ============================================================
// INICIAR CÂMERA
// ============================================================

async function iniciarCamera() {

    try {

        if (
            !navigator.mediaDevices ||
            !navigator.mediaDevices.getUserMedia
        ) {
            throw new Error(
                "A câmera exige localhost ou uma conexão HTTPS."
            );
        }

        // Solicita permissão para acessar a câmera.
        streamCamera = await navigator.mediaDevices.getUserMedia({

            video: {
                width: { ideal: LARGURA },
                height: { ideal: ALTURA },
                frameRate: { ideal: 30, max: 30 }
            },

            audio: false

        });

        // Conecta a câmera ao elemento de vídeo.
        video.srcObject = streamCamera;

        await video.play();

        // Mantém a câmera ao vivo visível durante a análise.
        video.style.display = "block";

        // Atualiza os botões.
        botaoCamera.disabled = true;
        botaoParar.disabled = false;

        // Atualiza o indicador de conexão.
        conexaoTexto.textContent = "● Câmera ativa";
        conexaoTexto.className = "online";

        // Começa a análise da imagem.
        iniciarAnalise();

    }

    catch (erro) {

        console.error("Erro ao acessar câmera:", erro);

        if (streamCamera) {
            streamCamera.getTracks().forEach(track => track.stop());
            streamCamera = null;
        }

        const mensagens = {
            NotAllowedError: "Permita o acesso à câmera nas configurações do navegador.",
            NotFoundError: "Nenhuma câmera foi encontrada neste dispositivo.",
            NotReadableError: "A câmera está em uso por outro aplicativo.",
            SecurityError: "A câmera só funciona em localhost ou em uma conexão HTTPS."
        };

        alert(mensagens[erro.name] || erro.message);

    }

}


// ============================================================
// INICIAR ANÁLISE
// ============================================================

function iniciarAnalise() {

    // Impede iniciar duas análises simultaneamente.
    if (analisando) {
        return;
    }

    analisando = true;

    statusTexto.textContent = "Analisando câmera...";

    // Começa imediatamente.
    enviarImagem();

}


// ============================================================
// CAPTURAR E ENVIAR IMAGEM
// ============================================================

async function enviarImagem() {

    // Verifica se a câmera está funcionando.
    if (!analisando) {
        return;
    }

    // Evita sobreposição de requisições.
    if (enviando) {
        return;
    }

    // Aguarda o vídeo estar pronto.
    if (video.videoWidth === 0 || video.videoHeight === 0) {

        agendarProximoEnvio();

        return;
    }

    enviando = true;

    try {

        // Mantém a proporção original da câmera ao reduzir a imagem enviada.
        const alturaImagem = Math.round(
            LARGURA * video.videoHeight / video.videoWidth
        );

        if (
            canvas.width !== LARGURA ||
            canvas.height !== alturaImagem
        ) {
            canvas.width = LARGURA;
            canvas.height = alturaImagem;
            sobreposicao.width = LARGURA;
            sobreposicao.height = alturaImagem;
        }

        const contextoCaptura = canvas.getContext("2d");

        // Desenha o quadro da câmera dentro do canvas.
        contextoCaptura.drawImage(
            video,
            0,
            0,
            canvas.width,
            canvas.height
        );

        // Converte a imagem para JPEG.
        const blob = await new Promise(resolve => {

            canvas.toBlob(
                resolve,
                "image/jpeg",
                0.65
            );

        });

        if (!blob) {
            throw new Error("Não foi possível capturar a imagem.");
        }

        // Prepara os dados para enviar ao Flask.
        const formulario = new FormData();

        formulario.append(
            "imagem",
            blob,
            "camera.jpg"
        );

        // Envia a imagem para o Python.
        const resposta = await fetch(
            API_URL + "/detectar",
            {
                method: "POST",
                body: formulario
            }
        );

        if (!resposta.ok) {
            throw new Error("Erro HTTP: " + resposta.status);
        }

        // Converte a resposta do Flask para JSON.
        const dados = await resposta.json();

        if (dados.erro) {
            throw new Error(dados.erro);
        }

        desenharSobreposicao(dados);

        // Atualiza a quantidade de pessoas.
        pessoasTexto.textContent = dados.pessoas ?? 0;

        // O backend atual não envia dados de rostos.
        rostosTexto.textContent = dados.rostos ?? "—";

        // Atualiza a quantidade de riscos.
        riscosTexto.textContent = dados.riscos ?? 0;

        // Atualiza o status do sistema.
        statusTexto.textContent =
            dados.status ?? "Sistema funcionando";

        // Informa que o servidor está conectado.
        conexaoTexto.textContent = "● Servidor conectado";

        conexaoTexto.className = "online";

    }

    catch (erro) {

        console.error("Erro na análise:", erro);

        statusTexto.textContent = "Erro na análise";

        conexaoTexto.textContent = "● Erro de conexão";

        conexaoTexto.className = "offline";

    }

    finally {

        // Libera o envio de uma nova imagem.
        enviando = false;

        // Agenda outro processamento.
        agendarProximoEnvio();

    }

}


function desenharSobreposicao(dados) {

    contextoSobreposicao.clearRect(
        0,
        0,
        sobreposicao.width,
        sobreposicao.height
    );

    if (dados.area) {

        contextoSobreposicao.strokeStyle = "#ff334f";
        contextoSobreposicao.lineWidth = 3;
        contextoSobreposicao.strokeRect(
            dados.area.x,
            dados.area.y,
            dados.area.largura,
            dados.area.altura
        );

        contextoSobreposicao.fillStyle = "#ff334f";
        contextoSobreposicao.font = "bold 16px Segoe UI, sans-serif";
        contextoSobreposicao.fillText(
            "AREA DE RISCO",
            dados.area.x + 8,
            Math.max(20, dados.area.y + 22)
        );

    }

    for (const deteccao of dados.deteccoes || []) {

        contextoSobreposicao.strokeStyle =
            deteccao.risco ? "#ff334f" : "#31d59b";
        contextoSobreposicao.lineWidth = 3;
        contextoSobreposicao.strokeRect(
            deteccao.x1,
            deteccao.y1,
            deteccao.x2 - deteccao.x1,
            deteccao.y2 - deteccao.y1
        );

        if (deteccao.risco) {

            contextoSobreposicao.fillStyle = "#ff334f";
            contextoSobreposicao.font = "bold 16px Segoe UI, sans-serif";
            contextoSobreposicao.fillText(
                "RISCO!",
                deteccao.x1,
                Math.max(18, deteccao.y1 - 6)
            );

        }

    }

}


// ============================================================
// AGENDAR PRÓXIMO PROCESSAMENTO
// ============================================================

function agendarProximoEnvio() {

    // Não agenda se a câmera estiver desligada.
    if (!analisando) {
        return;
    }

    // Aguarda antes de enviar outra imagem.
    proximoEnvio = setTimeout(
        enviarImagem,
        PAUSA_ENTRE_IMAGENS
    );

}


// ============================================================
// PARAR CÂMERA
// ============================================================

function pararCamera() {

    // Interrompe a análise.
    analisando = false;

    // Cancela o próximo envio agendado.
    clearTimeout(proximoEnvio);

    proximoEnvio = null;

    // Desliga todas as faixas da câmera.
    if (streamCamera) {

        streamCamera.getTracks().forEach(track => {
            track.stop();
        });

    }

    // Limpa a conexão da câmera.
    video.srcObject = null;

    streamCamera = null;

    // Mantém o elemento do vídeo preparado para a próxima captura.
    video.style.display = "block";

    contextoSobreposicao.clearRect(
        0,
        0,
        sobreposicao.width,
        sobreposicao.height
    );

    // Atualiza os botões.
    botaoCamera.disabled = false;
    botaoParar.disabled = true;

    // Atualiza o status.
    statusTexto.textContent = "Câmera desligada";

    conexaoTexto.textContent = "● Câmera offline";

    conexaoTexto.className = "offline";

    // Zera os indicadores.
    pessoasTexto.textContent = "0";

    rostosTexto.textContent = "—";

    riscosTexto.textContent = "0";

}


// ============================================================
// EVENTOS DOS BOTÕES
// ============================================================

// Quando clicar em iniciar, chama a função da câmera.
botaoCamera.addEventListener("click", iniciarCamera);

// Quando clicar em parar, desliga a câmera.
botaoParar.addEventListener("click", pararCamera);


// ============================================================
// DESLIGAR CÂMERA AO SAIR DA PÁGINA
// ============================================================

// Desliga a câmera quando a página for fechada.
window.addEventListener("pagehide", pararCamera);

// Desliga a câmera quando o usuário esconder a página.
document.addEventListener("visibilitychange", () => {

    if (document.hidden) {
        pararCamera();
    }

});
