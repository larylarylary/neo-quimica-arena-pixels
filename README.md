# Neo Química Arena em pixel art

Um diorama animado da Neo Química Arena (Itaquera, São Paulo), feito com dados reais do OpenStreetMap.

**Ao vivo:** https://nqa.binbashlary.com

![Diorama da Neo Química Arena](preview.png)

## O que se mexe

- trens da CPTM e do metrô nos trilhos
- carros nas avenidas em volta do estádio (farol na frente, lanterna atrás)
- a torcida piscando em preto e branco, com ola dando a volta na arquibancada
- telões piscando (e comemorando quando sai gol)
- um 5 contra 5 de jogadores de 1 pixel no gramado, com o Timão de preto
- nuvens passando com sombra no chão

Passe o mouse no mapa para ver o nome de ruas, estações e lugares.

## Como funciona

- `build_map.py` baixa ruas, trilhos, prédios e áreas verdes da [Overpass API](https://overpass-api.de/)
  e desenha o mapa em 320×244 pixels (`map.png`), junto com os caminhos dos trens e carros e os nomes
  dos lugares (`data.json`).
- `index.html` desenha tudo num `<canvas>` com JavaScript puro, sem framework e sem build.

## Rodando localmente

```sh
python3 -m http.server 8000     # abra http://localhost:8000
```

Para gerar o mapa de novo:

```sh
python3 -m venv .venv && .venv/bin/pip install requests pillow
.venv/bin/python build_map.py --refresh
```

## Publicando

O site é estático e fica no Cloudflare Workers, só com arquivos estáticos. Configure o `wrangler.jsonc`
com o seu domínio, faça login uma vez com `npx wrangler login` e rode `./publicar.sh`.

## Licença

Código sob [MIT](LICENSE). Dados do mapa © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright),
sob licença ODbL.

Projeto de fã, sem relação oficial com o Sport Club Corinthians Paulista nem com a arena.
