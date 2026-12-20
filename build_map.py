#!/usr/bin/env python3
"""Gera map.png e data.json da Neo Química Arena (Itaquera, SP) a partir do OpenStreetMap.

Uso:
    python build_map.py            # usa osm_cache.json se existir, senão baixa da Overpass
    python build_map.py --refresh  # força novo download

Saída (na pasta do script):
    map.png    diorama em pixel art (320 px de largura, fundo transparente)
    data.json  largura, altura, cor da arquibancada, labels, trilhos, avenidas, estádio e telões

Dados © OpenStreetMap contributors (ODbL).
"""

import json
import math
import random
import re
import sys
import time
import unicodedata
from pathlib import Path

import requests
from PIL import Image, ImageDraw

AQUI = Path(__file__).resolve().parent
CACHE = AQUI / "osm_cache.json"

# ------------------------------------------------------------------ área
S, W, N, E = -23.5520, -46.4840, -23.5380, -46.4640
LARGURA = 320
LAT_MEDIA = (S + N) / 2
ALTURA = round(LARGURA * (N - S) / ((E - W) * math.cos(math.radians(LAT_MEDIA))))
BASE = 7  # espessura da "base" do diorama, em pixels, abaixo do mapa

# Posição aproximada do estádio, usada só se o OSM não tiver o estádio marcado.
ESTADIO_FALLBACK = (-23.54530, -46.47420)  # lat, lon
ESTADIO_NOME_PADRAO = "Neo Química Arena"

OVERPASS = "https://overpass-api.de/api/interpreter"

# ------------------------------------------------------------------ paleta (escura e fechada)
C = {
    "fundo": (24, 26, 25),
    "residencial": (33, 31, 30),
    "comercial": (36, 33, 38),
    "industrial": (32, 34, 38),
    "institucional": (34, 32, 36),
    "grama": (30, 48, 33),
    "parque": (28, 52, 34),
    "mata": (22, 44, 29),
    "agua": (20, 40, 58),
    "praca": (44, 42, 40),
    "via_servico": (42, 42, 46),
    "via_local": (56, 56, 60),
    "via_media": (74, 74, 80),
    "via_grande": (96, 96, 102),
    "trilho": (122, 104, 84),
    "metro": (150, 46, 40),
    "trilho_patio": (64, 56, 48),
    "metro_patio": (66, 34, 32),
    "predio": (62, 62, 70),
    "predio_luz": (78, 78, 88),
    "estacao": (150, 150, 158),
    "arquibancada": (52, 40, 62),  # cor exclusiva: o JS acha a torcida por ela
    "gramado": (44, 112, 52),
    "gramado_esc": (38, 98, 46),
    "linha_campo": (196, 220, 196),
    "trave": (250, 250, 250),
    "telao": (12, 12, 12),
    "base_topo": (46, 40, 34),
    "base_meio": (34, 29, 25),
    "base_fundo": (22, 19, 17),
}


# ------------------------------------------------------------------ download
def consulta_overpass():
    bbox = f"{S},{W},{N},{E}"
    return f"""
[out:json][timeout:120];
(
  way["landuse"]({bbox});
  relation["landuse"]({bbox});
  way["leisure"]({bbox});
  relation["leisure"]({bbox});
  way["natural"]({bbox});
  relation["natural"]({bbox});
  way["building"]({bbox});
  relation["building"]({bbox});
  way["highway"]({bbox});
  way["railway"~"^(rail|subway)$"]({bbox});
  node["railway"="station"]({bbox});
  node["public_transport"="station"]({bbox});
  way["name"~"Arena|Itaquer|Neo Qu",i]({bbox});
);
out geom;
"""


def baixar(refresh=False):
    if CACHE.exists() and not refresh:
        print(f"usando cache {CACHE.name}")
        return json.loads(CACHE.read_text())
    q = consulta_overpass()
    headers = {"User-Agent": "pixel-diorama-builder/1.0"}
    for tentativa in range(1, 5):
        try:
            print(f"baixando da Overpass (tentativa {tentativa})...")
            r = requests.post(OVERPASS, data={"data": q}, headers=headers, timeout=180)
            if r.status_code == 200:
                dados = r.json()
                CACHE.write_text(json.dumps(dados))
                return dados
            print(f"  HTTP {r.status_code}: {r.text[:200]}")
        except requests.RequestException as e:
            print(f"  erro: {e}")
        time.sleep(10 * tentativa)
    sys.exit("Não consegui baixar da Overpass. Tente de novo em alguns minutos.")


# ------------------------------------------------------------------ geometria
def px(lat, lon):
    x = (lon - W) / (E - W) * LARGURA
    y = (N - lat) / (N - S) * ALTURA
    return (x, y)


def pts(geom):
    return [px(g["lat"], g["lon"]) for g in geom if g]


def juntar_aneis(segmentos):
    """Junta trechos de way (de uma relation) em anéis fechados."""
    segs = [list(s) for s in segmentos if len(s) >= 2]
    aneis = []
    while segs:
        anel = segs.pop(0)
        mudou = True
        while anel[0] != anel[-1] and mudou:
            mudou = False
            for i, s in enumerate(segs):
                if s[0] == anel[-1]:
                    anel += s[1:]
                elif s[-1] == anel[-1]:
                    anel += s[::-1][1:]
                elif s[-1] == anel[0]:
                    anel = s[:-1] + anel
                elif s[0] == anel[0]:
                    anel = s[::-1][:-1] + anel
                else:
                    continue
                segs.pop(i)
                mudou = True
                break
        if len(anel) >= 3:
            aneis.append(anel)
    return aneis


def poligonos(el):
    """Devolve lista de (externo, [internos]) em pixels; vazio se o elemento não é área."""
    if el["type"] == "way":
        g = el.get("geometry") or []
        if len(g) >= 4 and g[0] == g[-1]:
            return [(pts(g), [])]
        return []
    if el["type"] == "relation":
        ext, inn = [], []
        for m in el.get("members", []):
            if m.get("type") != "way" or not m.get("geometry"):
                continue
            seg = [(g["lat"], g["lon"]) for g in m["geometry"] if g]
            (inn if m.get("role") == "inner" else ext).append(seg)
        conv = lambda anel: [px(a, b) for a, b in anel]
        internos = [conv(a) for a in juntar_aneis(inn)]
        return [(conv(a), internos) for a in juntar_aneis(ext)]
    return []


def preencher(img, polys, cor):
    """Preenche polígonos com buracos via máscara (sem antialias)."""
    if not polys:
        return
    mask = Image.new("1", img.size, 0)
    d = ImageDraw.Draw(mask)
    for ext, internos in polys:
        if len(ext) >= 3:
            d.polygon(ext, fill=1)
    for ext, internos in polys:
        for i in internos:
            if len(i) >= 3:
                d.polygon(i, fill=0)
    img.paste(cor, (0, 0), mask)


def centro(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)


def bbox(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def dentro(pt, poly):
    x, y = pt
    ok = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi:
            ok = not ok
        j = i
    return ok


def comprimento(linha):
    return sum(math.dist(linha[i], linha[i + 1]) for i in range(len(linha) - 1))


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()


# ------------------------------------------------------------------ classificação
LANDUSE = {
    "residential": "residencial",
    "commercial": "comercial",
    "retail": "comercial",
    "industrial": "industrial",
    "railway": "industrial",
    "institutional": "institucional",
    "education": "institucional",
    "religious": "institucional",
    "grass": "grama",
    "recreation_ground": "grama",
    "village_green": "grama",
    "meadow": "grama",
    "cemetery": "grama",
    "forest": "mata",
    "basin": "agua",
    "reservoir": "agua",
}
LEISURE = {"park": "parque", "garden": "parque", "playground": "parque", "pitch": "grama",
           "sports_centre": "grama", "track": "praca", "common": "grama"}
NATURAL = {"wood": "mata", "scrub": "mata", "tree_row": None, "grassland": "grama",
           "water": "agua", "wetland": "grama", "bare_rock": "praca"}
VIAS = {
    "motorway": ("via_grande", 3), "trunk": ("via_grande", 3), "primary": ("via_grande", 3),
    "motorway_link": ("via_media", 2), "trunk_link": ("via_media", 2), "primary_link": ("via_media", 2),
    "secondary": ("via_media", 2), "secondary_link": ("via_media", 1),
    "tertiary": ("via_media", 2), "tertiary_link": ("via_local", 1),
    "residential": ("via_local", 1), "unclassified": ("via_local", 1), "living_street": ("via_local", 1),
    "service": ("via_servico", 1), "pedestrian": ("via_servico", 1),
}
VIAS_GRANDES = {"motorway", "trunk", "primary", "secondary", "tertiary"}
AVENIDAS_CARROS = ["radial leste", "jose pinheiro borges", "miguel ignacio curi", "miguel inacio curi"]


def eh_estadio(t):
    return t.get("leisure") == "stadium" or t.get("building") == "stadium"


# ------------------------------------------------------------------ construção
def main():
    random.seed(7)
    dados = baixar("--refresh" in sys.argv)
    els = dados.get("elements", [])
    print(f"{len(els)} elementos | mapa {LARGURA}x{ALTURA}")

    cam = {k: [] for k in ["landuse", "verde", "vias", "trilhos", "predios", "estadio", "campos", "estacoes"]}
    labels = []

    for el in els:
        t = el.get("tags", {})
        if el["type"] == "node":
            if t.get("railway") == "station" or t.get("public_transport") == "station":
                cam["estacoes"].append(el)
            continue
        if eh_estadio(t):
            cam["estadio"].append(el)
        elif t.get("leisure") == "pitch":
            cam["campos"].append(el)
        if t.get("railway") in ("rail", "subway"):
            cam["trilhos"].append(el)
        elif "highway" in t:
            cam["vias"].append(el)
        elif "building" in t and not eh_estadio(t):
            cam["predios"].append(el)
        elif t.get("leisure") in LEISURE or t.get("natural") in NATURAL:
            cam["verde"].append(el)
        elif t.get("landuse") in LANDUSE:
            cam["landuse"].append(el)

    img = Image.new("RGB", (LARGURA, ALTURA), C["fundo"])
    d = ImageDraw.Draw(img)

    # 1. landuse
    for el in cam["landuse"]:
        preencher(img, poligonos(el), C[LANDUSE[el["tags"]["landuse"]]])

    # 2. parques / água / mata (água por último)
    def cor_verde(t):
        return LEISURE.get(t.get("leisure")) or NATURAL.get(t.get("natural"))
    verdes = sorted(cam["verde"], key=lambda e: cor_verde(e["tags"]) == "agua")
    for el in verdes:
        cor = cor_verde(el["tags"])
        if cor:
            preencher(img, poligonos(el), C[cor])

    # 3. ruas (finas primeiro, largas por cima)
    ordem = list(VIAS)[::-1]
    vias = [e for e in cam["vias"] if e["tags"].get("highway") in VIAS]
    vias.sort(key=lambda e: ordem.index(e["tags"]["highway"]))
    avenidas = []
    for el in vias:
        t = el["tags"]
        cor, larg = VIAS[t["highway"]]
        linha = pts(el.get("geometry") or [])
        if len(linha) < 2:
            continue
        if t.get("area") == "yes":
            preencher(img, poligonos(el), C["praca"])
            continue
        d.line(linha, fill=C[cor], width=larg, joint="curve" if larg > 1 else None)
        nome = t.get("name", "")
        # carros em todas as vias grandes (menos túneis), não só nas avenidas principais
        if t["highway"] in VIAS_GRANDES and t.get("tunnel") not in ("yes", "building_passage") \
                and t.get("covered") != "yes":
            ow = t.get("oneway")
            avenidas.append({"nome": nome, "mao_unica": ow in ("yes", "1", "true", "-1"),
                             "pontos": linha[::-1] if ow == "-1" else linha})

    # fallback para carros: se os nomes não baterem, usa as vias trunk/primary
    if not avenidas:
        for el in vias:
            t = el["tags"]
            if t["highway"] in ("trunk", "primary"):
                avenidas.append({"nome": t.get("name", ""), "mao_unica": t.get("oneway") == "yes",
                                 "pontos": pts(el["geometry"])})

    # 4. trilhos
    trilhos_brutos = []
    for el in cam["trilhos"]:
        t = el["tags"]
        if t.get("service") in ("yard", "siding", "spur", "crossover"):
            cor = C["trilho_patio"] if t["railway"] == "rail" else C["metro_patio"]
            d.line(pts(el["geometry"]), fill=cor, width=1)
            continue
        linha = pts(el.get("geometry") or [])
        if len(linha) < 2:
            continue
        d.line(linha, fill=C["trilho"] if t["railway"] == "rail" else C["metro"], width=1)
        trilhos_brutos.append((t["railway"], linha))

    # 5. prédios (com "luz" no canto superior, pra dar volume)
    for el in cam["predios"]:
        polys = poligonos(el)
        preencher(img, polys, C["predio"])
        for ext, _ in polys:
            x0, y0, x1, y1 = bbox(ext)
            if (x1 - x0) >= 3 and (y1 - y0) >= 3:
                p = (int(x0 + 1), int(y0 + 1))
                if 0 <= p[0] < LARGURA and 0 <= p[1] < ALTURA and img.getpixel(p) == C["predio"]:
                    img.putpixel(p, C["predio_luz"])

    # estações (marcador 3x3)
    for el in cam["estacoes"]:
        x, y = px(el["lat"], el["lon"])
        d.rectangle([int(x) - 1, int(y) - 1, int(x) + 1, int(y) + 1], fill=C["estacao"])

    # 6. estádio (arquibancada) — com fallback
    # prioridade: building=stadium (contorno real da arquibancada, com o gramado como buraco);
    # depois o MENOR leisure=stadium (o maior costuma ser o terreno todo, com estacionamento)
    estadio_polys = []
    predios_est = [e for e in cam["estadio"] if e.get("tags", {}).get("building") == "stadium"]
    for el in predios_est:
        estadio_polys += poligonos(el)
    if not estadio_polys:
        lazer = []
        for el in cam["estadio"]:
            lazer += poligonos(el)
        area = lambda p: (bbox(p[0])[2] - bbox(p[0])[0]) * (bbox(p[0])[3] - bbox(p[0])[1])
        lazer = [p for p in lazer if area(p) >= 100]
        estadio_polys = sorted(lazer, key=area)[:1]
    nome_estadio = None
    for el in cam["estadio"]:
        nome_estadio = nome_estadio or el.get("tags", {}).get("name")
    if not estadio_polys:
        # tenta algo com nome de arena/Itaquerão
        for el in els:
            nome = el.get("tags", {}).get("name", "")
            if el["type"] != "node" and re.search(r"arena|itaquer|neo qu", nome, re.I):
                p = poligonos(el)
                if p:
                    estadio_polys += p
                    nome_estadio = nome
                    print(f"estádio não marcado como stadium; usando '{nome}'")
                    break
    if not estadio_polys:
        print("estádio não encontrado no OSM; desenhando a arquibancada na posição conhecida")
        cx, cy = px(*ESTADIO_FALLBACK)
        rx, ry = 115 / 6.4 / 1.0, 130 / 6.4  # ~230 m x 260 m em pixels (~6,4 m/px)
        anel = [(cx + rx * math.cos(a), cy + ry * math.sin(a))
                for a in [i * 2 * math.pi / 40 for i in range(40)]]
        estadio_polys = [(anel, [])]
    nome_estadio = nome_estadio or ESTADIO_NOME_PADRAO

    # só a maior área conta como estádio (evita quadras pequenas marcadas como stadium)
    estadio_polys.sort(key=lambda p: (bbox(p[0])[2] - bbox(p[0])[0]) * (bbox(p[0])[3] - bbox(p[0])[1]),
                       reverse=True)
    principal = estadio_polys[0][0]
    preencher(img, estadio_polys[:1], C["arquibancada"])
    ex0, ey0, ex1, ey1 = bbox(principal)

    # 7. gramado: leisure=pitch dentro do estádio; senão, um retângulo central
    gram = None
    for el in cam["campos"]:
        for ext, _ in poligonos(el):
            if dentro(centro(ext), principal):
                bx = bbox(ext)
                area = (bx[2] - bx[0]) * (bx[3] - bx[1])
                if gram is None or area > gram[1]:
                    gram = (ext, area)
    if gram:
        campo = gram[0]
    else:
        cx, cy = centro(principal)
        w, h = (ex1 - ex0), (ey1 - ey0)
        # campo de 105 x 68 m na escala, alinhado ao maior eixo do estádio
        cl, cc = 105 / 6.4 / 2, 68 / 6.4 / 2
        hw, hh = (cl, cc) if w > h else (cc, cl)
        campo = [(cx - hw, cy - hh), (cx + hw, cy - hh), (cx + hw, cy + hh), (cx - hw, cy + hh)]

    mask = Image.new("1", img.size, 0)
    ImageDraw.Draw(mask).polygon(campo, fill=1)
    gx0, gy0, gx1, gy1 = [int(round(v)) for v in bbox(campo)]
    vertical = (gy1 - gy0) >= (gx1 - gx0)
    for y in range(max(0, gy0), min(ALTURA, gy1 + 1)):
        for x in range(max(0, gx0), min(LARGURA, gx1 + 1)):
            if not mask.getpixel((x, y)):
                continue
            borda = any(not (0 <= x + dx < LARGURA and 0 <= y + dy < ALTURA and mask.getpixel((x + dx, y + dy)))
                        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
            meio = (y == (gy0 + gy1) // 2) if vertical else (x == (gx0 + gx1) // 2)
            if borda or meio:
                cor = C["linha_campo"]
            else:
                faixa = ((y if vertical else x) // 2) % 2
                cor = C["gramado_esc"] if faixa else C["gramado"]
            img.putpixel((x, y), cor)

    # traves: 3 px de largura, logo atrás de cada linha de fundo (exagerado pra aparecer)
    mx, my = (gx0 + gx1) // 2, (gy0 + gy1) // 2
    for k in (-1, 0, 1):
        if vertical:
            img.putpixel((mx + k, gy0 - 1), C["trave"]); img.putpixel((mx + k, gy1 + 1), C["trave"])
        else:
            img.putpixel((gx0 - 1, my + k), C["trave"]); img.putpixel((gx1 + 1, my + k), C["trave"])

    # telões: atrás dos gols, nas pontas do maior eixo do gramado, sobre a arquibancada
    mx, my = (gx0 + gx1) // 2, (gy0 + gy1) // 2
    if vertical:
        teloes = [{"x": mx - 2, "y": gy0 - 4, "w": 5, "h": 2}, {"x": mx - 2, "y": gy1 + 3, "w": 5, "h": 2}]
    else:
        teloes = [{"x": gx0 - 4, "y": my - 2, "w": 2, "h": 5}, {"x": gx1 + 3, "y": my - 2, "w": 2, "h": 5}]
    for tl in teloes:
        d.rectangle([tl["x"], tl["y"], tl["x"] + tl["w"] - 1, tl["y"] + tl["h"] - 1], fill=C["telao"])

    # ------------------------------------------------------------ máscara do diorama
    # Retângulo de cantos bem arredondados (superelipse) com borda serrilhada em pixel.
    rgba = Image.new("RGBA", (LARGURA, ALTURA + BASE), (0, 0, 0, 0))
    dentro_mask = [[False] * LARGURA for _ in range(ALTURA)]
    cxm, cym = (LARGURA - 1) / 2, (ALTURA - 1) / 2
    for y in range(ALTURA):
        for x in range(LARGURA):
            u, v = (x - cxm) / (cxm + 0.5), (y - cym) / (cym + 0.5)
            r = abs(u) ** 5 + abs(v) ** 5
            ruido = (random.random() - 0.5) * 0.06
            if r + ruido < 0.92:
                dentro_mask[y][x] = True
                rgba.putpixel((x, y), img.getpixel((x, y)) + (255,))
    # base: faixas de terra abaixo da borda inferior
    for x in range(LARGURA):
        for y in range(ALTURA - 1, -1, -1):
            if dentro_mask[y][x]:
                for k in range(1, BASE + 1):
                    yy = y + k
                    if yy < ALTURA and dentro_mask[yy][x]:
                        break
                    cor = C["base_topo"] if k <= 1 else C["base_meio"] if k <= 4 else C["base_fundo"]
                    if rgba.getpixel((x, yy))[3] == 0:
                        rgba.putpixel((x, yy), cor + (255,))

    def visivel(x, y):
        xi, yi = int(x), int(y)
        return 0 <= xi < LARGURA and 0 <= yi < ALTURA and dentro_mask[yi][xi]

    # ------------------------------------------------------------ labels (sem duplicatas)
    vistos = set()

    def add_label(nome, x, y, tipo):
        chave = norm(nome)
        if not nome or chave in vistos or not visivel(x, y):
            return
        vistos.add(chave)
        labels.append({"nome": nome, "x": round(x, 1), "y": round(y, 1), "tipo": tipo})

    add_label(nome_estadio, *centro(principal), "estadio")
    for el in cam["estacoes"]:
        add_label(el.get("tags", {}).get("name", ""), *px(el["lat"], el["lon"]), "estacao")
    for grupo, tipo in ((cam["verde"], "parque"), (cam["predios"], "predio"), (cam["landuse"], "area"),
                        (cam["campos"], "parque")):
        for el in grupo:
            nome = el.get("tags", {}).get("name")
            p = poligonos(el)
            if nome and p:
                add_label(nome, *centro(p[0][0]), tipo)
    # vias: ponto do meio do maior trecho de cada nome
    maiores = {}
    for el in vias:
        t = el["tags"]
        nome = t.get("name")
        if not nome or t["highway"] not in VIAS_GRANDES:
            continue
        linha = pts(el["geometry"])
        if len(linha) < 2:
            continue
        L = comprimento(linha)
        if L > maiores.get(nome, (0, None))[0]:
            maiores[nome] = (L, linha)
    for nome, (L, linha) in sorted(maiores.items(), key=lambda kv: -kv[1][0]):
        mx_, my_ = linha[len(linha) // 2]
        add_label(nome, mx_, my_, "via")
    for tipo, linha in trilhos_brutos:
        pass  # trilhos não ganham label próprio: as estações cobrem
    for el in cam["trilhos"]:
        nome = el.get("tags", {}).get("name")
        linha = pts(el.get("geometry") or [])
        if nome and len(linha) >= 2:
            add_label(nome, *linha[len(linha) // 2], "trilho")

    # ------------------------------------------------------------ trilhos: junta trechos contínuos
    def juntar_linhas(lista):
        lista = [list(l) for l in lista]
        out = []
        chave = lambda p: (round(p[0], 2), round(p[1], 2))
        while lista:
            cur = lista.pop(0)
            mudou = True
            while mudou:
                mudou = False
                for i, s in enumerate(lista):
                    if chave(s[0]) == chave(cur[-1]):
                        cur += s[1:]
                    elif chave(s[-1]) == chave(cur[-1]):
                        cur += s[::-1][1:]
                    elif chave(s[-1]) == chave(cur[0]):
                        cur = s[:-1] + cur
                    elif chave(s[0]) == chave(cur[0]):
                        cur = s[::-1][:-1] + cur
                    else:
                        continue
                    lista.pop(i)
                    mudou = True
                    break
            out.append(cur)
        return out

    trilhos = []
    for tipo in ("rail", "subway"):
        for linha in juntar_linhas([l for t, l in trilhos_brutos if t == tipo]):
            if comprimento(linha) >= 20:
                trilhos.append({"tipo": tipo, "pontos": [[round(x, 1), round(y, 1)] for x, y in linha]})

    avenidas_out = [{"nome": a["nome"], "mao_unica": a["mao_unica"],
                     "pontos": [[round(x, 1), round(y, 1)] for x, y in a["pontos"]]}
                    for a in avenidas if comprimento(a["pontos"]) >= 6]

    saida = {
        "largura": LARGURA,
        "altura": ALTURA,
        "altura_total": ALTURA + BASE,
        "cor_arquibancada": "#%02x%02x%02x" % C["arquibancada"],
        "estadio": {"nome": nome_estadio, "x": round(ex0), "y": round(ey0),
                    "w": round(ex1 - ex0), "h": round(ey1 - ey0)},
        "teloes": teloes,
        "campo": {"x0": gx0, "y0": gy0, "x1": gx1, "y1": gy1, "vertical": vertical},
        "labels": labels,
        "trilhos": trilhos,
        "avenidas": avenidas_out,
    }
    rgba.save(AQUI / "map.png", optimize=True)
    (AQUI / "data.json").write_text(json.dumps(saida, ensure_ascii=False, separators=(",", ":")))

    print(f"map.png {LARGURA}x{ALTURA + BASE} | labels {len(labels)} | trilhos {len(trilhos)} "
          f"({sum(len(t['pontos']) for t in trilhos)} pts) | avenidas {len(avenidas_out)} | "
          f"estádio OSM: {'sim' if cam['estadio'] else 'não (fallback)'} | gramado OSM: {'sim' if gram else 'não'}")


if __name__ == "__main__":
    main()
