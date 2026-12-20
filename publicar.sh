#!/bin/sh
# Publica o site em https://nqa.binbashlary.com (Cloudflare Workers, só arquivos estáticos).
# Uso: ./publicar.sh        (precisa de `npx wrangler login` feito uma vez)
set -e
cd "$(dirname "$0")"
rm -rf public && mkdir public
cp index.html data.json map.png public/
WRANGLER_HIDE_BANNER=true npx wrangler deploy
