const botaoOcorrencias = document.getElementById("botaoOcorrencias");
const contadorOcorrencias = document.getElementById("contadorOcorrencias");
const galeriaOcorrencias = document.getElementById("galeriaOcorrencias");

async function carregarOcorrencias() {

    contadorOcorrencias.textContent = "Carregando...";
    galeriaOcorrencias.replaceChildren();

    try {

        const resposta = await fetch("/api/ocorrencias", {
            headers: {
                Accept: "application/json"
            }
        });

        if (resposta.status === 401) {
            throw new Error("Faça login novamente para ver as ocorrências.");
        }

        if (!resposta.ok) {
            throw new Error(`Erro ao carregar ocorrências (${resposta.status}).`);
        }

        const dados = await resposta.json();
        const ocorrencias = dados.ocorrencias || [];

        contadorOcorrencias.textContent =
            `${ocorrencias.length} ocorrência(s)`;

        if (ocorrencias.length === 0) {
            const mensagem = document.createElement("div");
            mensagem.className = "galeria-vazia";
            mensagem.textContent = "Nenhuma ocorrência com foto foi encontrada.";
            galeriaOcorrencias.appendChild(mensagem);
            return;
        }

        for (const ocorrencia of ocorrencias) {

            const card = document.createElement("article");
            card.className = "ocorrencia-card";

            const linkImagem = document.createElement("a");
            linkImagem.href = ocorrencia.imagem_url;
            linkImagem.target = "_blank";
            linkImagem.rel = "noopener noreferrer";

            const imagem = document.createElement("img");
            imagem.src = ocorrencia.imagem_url;
            imagem.alt = `Foto da ocorrência ${ocorrencia.id}`;
            imagem.loading = "lazy";
            linkImagem.appendChild(imagem);
            card.appendChild(linkImagem);

            const informacoes = document.createElement("div");
            informacoes.className = "ocorrencia-info";

            const tipo = document.createElement("h3");
            tipo.textContent = ocorrencia.tipo;

            const data = document.createElement("p");
            data.textContent = `Data: ${ocorrencia.data_hora}`;

            const identificador = document.createElement("p");
            identificador.textContent = `Ocorrência #${ocorrencia.id}`;

            informacoes.append(tipo, data, identificador);
            card.appendChild(informacoes);
            galeriaOcorrencias.appendChild(card);

        }

    } catch (erro) {

        console.error("Erro na galeria:", erro);
        contadorOcorrencias.textContent = "Falha ao carregar";

        const mensagem = document.createElement("div");
        mensagem.className = "galeria-vazia galeria-erro";
        mensagem.textContent = erro.message;
        galeriaOcorrencias.replaceChildren(mensagem);

    }

}

botaoOcorrencias.addEventListener("click", carregarOcorrencias);
